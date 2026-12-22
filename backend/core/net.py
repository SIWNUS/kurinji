"""Outgoing HTTP. Addresses typed by an administrator must not reach the internal network unless the server allows it."""
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx
from django.conf import settings

from .errors import Problem


def check_url(url, allow_private=False):
    p = urlsplit(url or "")
    if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
        raise Problem("Enter a full web address that starts with https://.", "base_url")
    if allow_private:
        return p
    if p.scheme != "https":
        raise Problem("The address must start with https://.", "base_url")
    try:
        found = {a[4][0] for a in socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM)}
    except socket.gaierror:
        raise Problem(f"{p.hostname} could not be found. Check the address.", "base_url")
    for ip in found:
        a = ipaddress.ip_address(ip.split("%")[0])
        if getattr(a, "ipv4_mapped", None):
            a = a.ipv4_mapped
        if not a.is_global or a.is_multicast:
            raise Problem("This address is on the internal network. The server administrator must allow it in the server settings first.", "base_url")
    return p


def request(method, url, allow_private=None, timeout=30, **kw):
    """Checks the address on every call, and never follows a redirect, which could lead back inside."""
    if allow_private is None:
        allow_private = settings.INTEGRATIONS_ALLOW_PRIVATE
    check_url(url, allow_private)
    with httpx.Client(timeout=timeout, follow_redirects=False) as c:
        return c.request(method, url, **kw)
