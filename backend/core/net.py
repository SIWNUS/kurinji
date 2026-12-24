"""Outgoing HTTP. Addresses typed by an administrator must not reach the internal network unless the server allows it."""
import ipaddress
import socket
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import getproxies

import httpx
from django.conf import settings

from .errors import Problem


class NoSuchSite(Problem):
    pass


def addresses(p):
    try:
        return {a[4][0].split("%")[0] for a in socket.getaddrinfo(p.hostname, p.port or (80 if p.scheme == "http" else 443), type=socket.SOCK_STREAM)}
    except (socket.gaierror, UnicodeError):
        raise NoSuchSite(f"{p.hostname} could not be found. Check the address.", "base_url") from None


def public(ip):
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    if not a.is_global or a.is_multicast:
        raise Problem("This address is on the internal network. The server administrator must allow it in the server settings first.", "base_url")


def check_url(url, allow_private=False, plain=False):
    p = urlsplit(url or "")
    if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
        raise Problem("Enter a full web address that starts with https://.", "base_url")
    if allow_private:
        return p
    if p.scheme != "https" and not plain:
        raise Problem("The address must start with https://.", "base_url")
    for ip in addresses(p):
        public(ip)
    return p


def fetch(url, headers=None, most=300_000, hops=5, seconds=20):
    """Opens an address that a stranger typed. Every step must be public, and the connection goes to the very address that was checked.

    Returns (status, final address, text, headers). Raises Problem for an address that may not be opened, and httpx.HTTPError if nobody answers.
    """
    end, start = time.monotonic() + seconds, urlsplit(url).hostname
    for _ in range(hops):
        p = urlsplit(url)
        if p.port not in (None, 80, 443):
            raise Problem("Only ordinary web addresses are opened.")
        check_url(url, plain=True)
        send = {"User-Agent": "Mozilla/5.0 (compatible; link check)", **((headers or {}) if p.hostname == start else {})}
        to, more = url, {}
        if not getproxies().get(p.scheme):  # a proxy looks the name up itself
            ip = sorted(addresses(p), key=lambda a: ":" in a)[0]
            public(ip)
            to, more = urlunsplit((p.scheme, f"[{ip}]" if ":" in ip else ip, p.path or "/", p.query, "")), {"sni_hostname": p.hostname}
            send["Host"] = p.hostname
        with httpx.Client(timeout=10, follow_redirects=False) as c, c.stream("GET", to, headers=send, extensions=more) as r:
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            body = b""
            for part in r.iter_bytes():
                body += part
                if len(body) > most or time.monotonic() > end:
                    break
            return r.status_code, url, body[:most].decode("utf-8", "replace").replace("\x00", ""), dict(r.headers)
    raise Problem("The address keeps sending visitors on to other addresses.")


def request(method, url, allow_private=None, timeout=30, **kw):
    """Checks the address on every call, and never follows a redirect, which could lead back inside."""
    if allow_private is None:
        allow_private = settings.INTEGRATIONS_ALLOW_PRIVATE
    check_url(url, allow_private)
    with httpx.Client(timeout=timeout, follow_redirects=False) as c:
        return c.request(method, url, **kw)
