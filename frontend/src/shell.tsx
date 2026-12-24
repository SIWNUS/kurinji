import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { api, type Row, useGet, useRun } from "./api";
import { entriesFor } from "./menu";
import { type MenuItem, signOut, useApp } from "./app";
import { Assistant } from "./assistant";
import { DemoBar } from "./demo";
import { ago } from "./format";
import { Icon, Mark } from "./icons";
import { flush, waiting } from "./offline";
import { Avatar, Button, Empty, IconButton, Loading, Menu, Show, Toasts } from "./ui";

export const setTheme = (t: string) => { if (t === "light" || t === "dark") { localStorage.setItem("theme", t); document.documentElement.dataset.theme = t; } else { localStorage.removeItem("theme"); delete document.documentElement.dataset.theme; } };

/** Which help belongs to an address. */
export function screenOf(path: string, role: string) {
  const [a, b] = path.split("/").filter(Boolean);
  if (!a) return `home/${role}`;
  return a === "r" ? `r/${b}` : a;
}
const SHORT = 7; // a main group with no more screens than this shows them all at once
function Side({ open, close }: { open: boolean; close: () => void }) {
  const { role } = useApp(), at = useLocation(), counts = useGet("me/counts/", { every: 60_000 }), [first, ...rest] = role.menu, plain = role.key === "employee" || role.key === "candidate";
  // One main group and one subgroup are open at a time, so the menu never grows past a screen. The first group stays open.
  const [main, setMain] = useState(""), [sub, setSub] = useState<string | null>(null), fits = entriesFor(role.menu, at.pathname, at.search), now = fits.find((f) => f.section === main) ?? fits[0];
  useEffect(() => { if (now) { if (now.section !== first?.section) setMain(now.section); setSub(now.group); } }, [at.pathname, at.search]); // eslint-disable-line react-hooks/exhaustive-deps
  const link = (i: MenuItem, icon: boolean) => { const n = i.url === "/approvals" ? counts.data?.approvals : i.url === "/tasks" ? counts.data?.tasks : 0, on = now?.item === i; return <li key={i.label}><Link to={i.url} className={on ? "on" : ""} aria-current={on ? "page" : undefined} onClick={close}>{icon && <Icon name={i.icon} size={19} />}{i.label}{n > 0 && <span className="n">{n}</span>}</Link></li>; };
  return <nav className={`side ${open ? "open" : ""}`} aria-label="Main" data-help="menu"><Link className="brand" to="/" onClick={close}><Mark />Kurinji</Link><div className="nav">
    {first && <ul className="nav-first">{first.groups.flatMap((g) => g.items).map((i) => link(i, true))}</ul>}
    {rest.map((s) => { const shown = main === s.section, few = s.groups.length === 1 || s.groups.reduce((n, g) => n + g.items.length, 0) <= SHORT, current = s.groups.some((g) => g.name === sub) ? sub : sub === "" ? "" : s.groups[0].name;
      return <section key={s.section} className={shown ? "open" : ""}><h2><button aria-expanded={shown} onClick={() => { setMain(shown ? "" : s.section); setSub(now?.section === s.section ? now.group : null); }}><Icon name={s.icon} size={19} /><span>{s.section}</span><Icon name="right" size={14} /></button></h2>
        {shown && <div className="nav-in">{s.groups.map((g) => few ? <div key={g.name}>{s.groups.length > 1 && <h3 className="flat">{g.name}</h3>}<ul>{g.items.map((i) => link(i, plain))}</ul></div>
          : <div key={g.name}><h3><button aria-expanded={current === g.name} onClick={() => setSub(current === g.name ? "" : g.name)}><span>{g.name}</span><Icon name="right" size={12} /></button></h3>{current === g.name && <ul>{g.items.map((i) => link(i, plain))}</ul>}</div>)}</div>}</section>; })}</div></nav>;
}
function SearchBox() {
  const [q, setQ] = useState(""), [late, setLate] = useState(""), [open, setOpen] = useState(false), nav = useNavigate(), box = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => setLate(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => { const out = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); }; const key = (e: KeyboardEvent) => { if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName)) { e.preventDefault(); box.current?.querySelector("input")?.focus(); } }; document.addEventListener("pointerdown", out); document.addEventListener("keydown", key); return () => { document.removeEventListener("pointerdown", out); document.removeEventListener("keydown", key); }; }, []);
  const found = useGet(late.length > 1 ? `search/?q=${encodeURIComponent(late)}` : null, { keep: true });
  return <div className="rel grow" style={{ maxWidth: 430 }} ref={box} data-help="find"><input className="in" type="search" aria-label="Search everything" placeholder="Search people, records and help" value={q} onFocus={() => setOpen(true)} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); if (e.key === "ArrowDown") { e.preventDefault(); box.current?.querySelector<HTMLElement>(".pop a")?.focus(); } }} />
    {open && late.length > 1 && q && <div className="pop" style={{ left: 0 }}>{!found.data ? <Loading rows={2} /> : !found.data.results.length ? <p className="soft" style={{ padding: 10 }}>Nothing found for “{late}”. Try a name, a code or one word.</p> : found.data.results.map((r: Row) => <a key={r.url + r.label} href={r.url} onClick={(e) => { e.preventDefault(); setOpen(false); setQ(""); nav(r.url); }}><span className="grow">{r.label}<br /><span className="soft small">{r.kind}</span></span></a>)}</div>}</div>;
}
export function Panel({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => { const back = document.activeElement as HTMLElement | null; ref.current?.querySelector<HTMLElement>("button,input,textarea")?.focus(); return () => back?.focus?.(); }, []);
  return <aside ref={ref} className="panel" role="dialog" aria-label={title} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}><header><h2>{title}</h2><IconButton icon="close" label="Close" onClick={onClose} /></header><div className="body">{children}</div>{footer && <footer>{footer}</footer>}</aside>;
}
function Notes({ close }: { close: () => void }) {
  const q = useGet("notifications/"), nav = useNavigate(), { run } = useRun();
  return <Panel title="Notifications" onClose={close}><Show q={q}>{(d) => !d.results.length ? <Empty title="You are up to date">Approvals, letters and reminders appear here.</Empty> : <><div><Button size="sm" disabled={!d.unread} onClick={() => void run(() => api("notifications/", {}), { ok: null })}>Mark all as read</Button></div><ul className="list">{d.results.map((n: Row) => <li key={n.id}><a className="over" href={n.url || "/"} onClick={(e) => { e.preventDefault(); void run(() => api("notifications/", { ids: [n.id] }), { ok: null }); close(); nav(n.url || "/"); }}><strong style={{ fontWeight: n.read ? 400 : 600 }}>{n.title}</strong>{n.body && <div className="small soft">{n.body}</div>}<div className="small soft">{ago(n.at)}</div></a>{!n.read && <span className="n" aria-label="New" style={{ minWidth: 10, height: 10, padding: 0 }} />}</li>)}</ul></>}</Show></Panel>;
}
function HelpPanel({ close, show }: { close: () => void; show: (h: Row[]) => void }) {
  const { role, state, me, can } = useApp(), at = useLocation(), screen = screenOf(at.pathname, role.key), [q, setQ] = useState(""), { run, busy } = useRun();
  const g = useGet(`guide/?screen=${encodeURIComponent(screen)}&role=${role.key}`), found = useGet<Row[]>(q.trim().length > 2 ? `help/?q=${encodeURIComponent(q.trim())}` : null, { keep: true });
  return <Panel title="Help" onClose={close}><Show q={g}>{(d) => <div className="stack"><h3>{d.title}</h3><p>{d.purpose}</p>{d.steps.length > 0 && <ol className="steps">{d.steps.map((s: string) => <li key={s}>{s}</li>)}</ol>}{d.mistakes.length > 0 && <div className="note warn-n stack s"><strong>Common mistakes</strong>{d.mistakes.map((s: string) => <span key={s}>{s}</span>)}</div>}<div className="row">{d.highlights.length > 0 && <Button kind="main" icon="play" onClick={() => { close(); show(d.highlights); }}>Show me</Button>}{d.id && <Link className="btn" to={`/r/guides/${d.id}`} onClick={close}>Edit this guide</Link>}</div></div>}</Show>
    <div className="field"><label htmlFor="help-q">Search help and policies</label><input id="help-q" className="in" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="For example: carry forward" /></div>{found.data && q.trim().length > 2 && (!found.data.length ? <p className="soft">No article mentions this. Ask HR through the helpdesk.</p> : <ul className="list">{found.data.map((h, i) => <li key={i}><Link className="over" to={h.url} onClick={close}><strong>{h.title}</strong>{h.section && <span className="soft"> – {h.section}</span>}<div className="small soft">{h.text.slice(0, 140)}…</div></Link></li>)}</ul>)}
    <div className="stack s">{can("tickets", "create") && me.employee && <Link className="btn" to="/helpdesk?new=1" onClick={close}>Ask HR a question</Link>}{role.key !== "candidate" && <Button busy={busy} icon="play" onClick={() => void run(() => api("auth/practice/", { on: !state.practice, role: role.key }), { ok: null, quiet: true }).then((r) => { if (r) location.href = "/"; })}>{state.practice ? "Leave practice mode" : "Practise with made-up data"}</Button>}{!state.practice && role.key !== "candidate" && <p className="small soft">Practice mode opens a separate copy with invented people. Nothing you do there touches real records.</p>}</div></Panel>;
}
/** Points at the real controls, one after another. */
function Spotlight({ items, done }: { items: Row[]; done: () => void }) {
  const [i, setI] = useState(0), [box, setBox] = useState<DOMRect | null>(null), next = useRef<HTMLButtonElement>(null);
  const live = items.filter((h) => { const e = document.querySelector(`[data-help="${CSS.escape(h.control)}"]`); return e && e.getClientRects().length && getComputedStyle(e).visibility !== "hidden"; }), now = live[i];
  const place = useCallback(() => { const e = now && document.querySelector(`[data-help="${CSS.escape(now.control)}"]`); if (e) setBox(e.getBoundingClientRect()); }, [now]);
  useEffect(() => { if (!now) return; const e = document.querySelector(`[data-help="${CSS.escape(now.control)}"]`), r = e?.getBoundingClientRect(); if (r && r.height > innerHeight * 0.5) scrollTo(0, r.top + scrollY - 90); else e?.scrollIntoView({ block: "center" }); const t = setTimeout(place, 60); window.addEventListener("resize", place); window.addEventListener("scroll", place, true); next.current?.focus(); return () => { clearTimeout(t); window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); }; }, [now, place]);
  // The page may still be loading. Look again for two seconds before saying that nothing was found.
  const [looks, setLooks] = useState(0), none = !live.length;
  useEffect(() => { if (!none || looks > 8) return; const t = setTimeout(() => setLooks(looks + 1), 250); return () => clearTimeout(t); }, [none, looks]);
  if (none && looks <= 8) return null;
  if (none) return <div className="spot-text" role="dialog" aria-label="Show me" style={{ left: "50%", top: "40%", transform: "translate(-50%,0)" }}><p>The controls for this are not on the screen right now. Open a record first, then try again.</p><Button kind="main" onClick={done}>Close</Button></div>;
  if (!box) return null;
  const h = Math.min(box.height, innerHeight * 0.5), below = box.top + h + 190 < innerHeight;
  return <div onKeyDown={(e) => { if (e.key === "Escape") done(); }}><div className="spot" style={{ left: box.left - 5, top: box.top - 5, width: box.width + 10, height: h + 10 }} /><div className="spot-text" role="dialog" aria-label={`Step ${i + 1} of ${live.length}`} style={{ left: Math.max(12, Math.min(box.left, innerWidth - 345)), top: below ? box.top + h + 16 : Math.max(12, box.top - 170) }}><p>{now.text}</p><div className="row between"><span className="soft small">{i + 1} of {live.length}</span><div className="row"><Button size="sm" onClick={done}>Stop</Button><button ref={next} className="btn sm main-btn" onClick={() => i + 1 < live.length ? setI(i + 1) : done()}>{i + 1 < live.length ? "Next" : "Finish"}</button></div></div></div></div>;
}
const TOUR = [{ control: "home", text: "This is your home. What needs you today comes first." }, { control: "menu", text: "The menu has everything your role can use. Open a main group, then a part of it. Your own leave, pay and records are always there too." }, { control: "find", text: "Search finds people, records, policies and help. Press / to jump here." }, { control: "bell", text: "Approvals, letters and reminders arrive here." }, { control: "ask", text: "Ask a question in English, Tamil or Hindi. The assistant sees only what you may see." }, { control: "help", text: "Every screen has its own help: what it is for, the steps, and “Show me”, which points at the controls." }];
export function Shell() {
  const { me, role, setRole, state } = useApp(), at = useLocation(), nav = useNavigate(), counts = useGet("me/counts/", { every: 60_000 }), { run } = useRun();
  const [side, setSide] = useState(false), [panel, setPanel] = useState<"" | "help" | "bell" | "ask">(""), [spot, setSpot] = useState<Row[] | null>(null), [online, setOnline] = useState(navigator.onLine), [pending, setPending] = useState(waiting().length), main = useRef<HTMLElement>(null);
  useEffect(() => { setSide(false); if (!at.hash) scrollTo(0, 0); }, [at.pathname, at.hash]);
  useEffect(() => { const on = () => { setOnline(navigator.onLine); void flush().then(() => setPending(waiting().length)); }; on(); window.addEventListener("online", on); window.addEventListener("offline", on); window.addEventListener("punch-saved", on); return () => { window.removeEventListener("online", on); window.removeEventListener("offline", on); window.removeEventListener("punch-saved", on); }; }, []);
  const tour = useCallback(() => { setSpot(TOUR); }, []);
  useEffect(() => { const want = new URLSearchParams(at.search).get("tour") === "1"; if (want || (!state.demo && !me.preferences.tour && at.pathname === "/")) { const t = setTimeout(tour, 500); if (want) nav("/", { replace: true }); return () => clearTimeout(t); } }, [at.search]); // eslint-disable-line react-hooks/exhaustive-deps
  const finish = () => { if (spot === TOUR) void run(() => api("me/", { preferences: { tour: true } }, "PATCH"), { ok: null }); setSpot(null); };
  const short = (l: string) => l.length > 14 ? l.split(" ").slice(0, 2).join(" ").replace(/ (and|for|or|of)$/, "") : l;
  return <><a className="skip" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>Skip to content</a>
    {state.demo && !state.practice && <DemoBar />}{state.practice && <div className="practice">Practice mode. Everyone here is invented.<Button size="sm" onClick={() => void run(() => api("auth/practice/", { on: false }), { ok: null, quiet: true }).then((r) => { if (r) location.href = "/"; })}>Leave practice</Button></div>}{!online && <div className="offline" role="status">No connection. You can still punch; it will be sent when the connection is back.</div>}{online && pending > 0 && <div className="practice" role="status">{pending} saved {pending === 1 ? "punch is" : "punches are"} waiting to be sent.</div>}
    <div className="shell">{side && <div className="scrim" style={{ zIndex: 48 }} onClick={() => setSide(false)} />}<Side key={role.key} open={side} close={() => setSide(false)} />
      <div style={{ minWidth: 0 }}><header className="topbar"><span className="only-phone"><IconButton icon="menu" label="Menu" onClick={() => setSide(true)} /></span><SearchBox /><span className="grow not-phone" />{me.roles.length > 1 && <select className="in sm not-phone" aria-label="Role" data-help="role" value={role.key} onChange={(e) => { setRole(e.target.value); nav("/"); }}>{me.roles.map((r) => <option key={r.key} value={r.key}>{r.name}</option>)}</select>}
        <span data-help="ask"><IconButton icon="spark" label="Ask the assistant" onClick={() => setPanel(panel === "ask" ? "" : "ask")} /></span><span data-help="bell"><IconButton icon="bell" label="Notifications" count={counts.data?.notifications} onClick={() => setPanel(panel === "bell" ? "" : "bell")} /></span><span data-help="help"><IconButton icon="help" label="Help for this screen" onClick={() => setPanel(panel === "help" ? "" : "help")} /></span>
        <Menu label="Your account" button={(p) => <button {...p} className="btn icon" aria-label="Your account"><Avatar name={me.name} photo={me.employee?.photo} /></button>}><div style={{ padding: "8px 10px" }}><strong>{me.name}</strong><div className="soft small">{role.name}{me.employee ? `, ${me.employee.code}` : ""}</div></div>{me.roles.length > 1 && me.roles.filter((r) => r.key !== role.key).map((r) => <button key={r.key} onClick={() => { setRole(r.key); nav("/"); }}><Icon name="refresh" size={18} />Switch to {r.name}</button>)}{me.employee && <Link to={`/profile`}><Icon name="user" size={18} />My profile</Link>}<Link to="/account"><Icon name="gear" size={18} />Account and security</Link><button onClick={tour}><Icon name="play" size={18} />Take the tour</button><button onClick={() => void signOut()}><Icon name="exit" size={18} />Sign out</button></Menu></header>
        <main className="main" id="main" ref={main} tabIndex={-1}><Outlet /></main></div></div>
    <nav className="bar" aria-label="Quick">{role.quick.map((i) => <Link key={i.label} to={i.url} className={at.pathname === i.url.split("?")[0] ? "on" : ""}><Icon name={i.icon} size={22} />{short(i.label)}{i.url === "/approvals" && counts.data?.approvals > 0 && <span className="n">{counts.data.approvals}</span>}</Link>)}<button onClick={() => setSide(true)}><Icon name="menu" size={22} />Menu</button></nav>
    {panel === "help" && <HelpPanel close={() => setPanel("")} show={setSpot} />}{panel === "bell" && <Notes close={() => setPanel("")} />}{panel === "ask" && <Assistant close={() => setPanel("")} screen={screenOf(at.pathname, role.key)} />}{spot && <Spotlight items={spot} done={finish} />}<Toasts /></>;
}
