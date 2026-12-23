import { type ButtonHTMLAttributes, type CSSProperties, type ReactNode, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router";
import type { ApiError } from "./api";
import { day, initials } from "./format";
import { Icon } from "./icons";
import { dismiss, toasts } from "./toast";

type B = ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "main" | "danger" | "plain" | "good" | ""; icon?: string; size?: "sm" | "big" | ""; busy?: boolean };
export function Button({ kind = "", icon, size = "", busy, children, className = "", ...rest }: B) {
  const k = { main: "main-btn", danger: "danger", plain: "plain", good: "good-btn", "": "" }[kind];
  return <button type="button" {...rest} disabled={rest.disabled || busy} aria-busy={busy || undefined} className={`btn ${k} ${size} ${className}`}>{icon && <Icon name={icon} size={18} />}{children}</button>;
}
export const IconButton = ({ icon, label, count, ...rest }: { icon: string; label: string; count?: number } & ButtonHTMLAttributes<HTMLButtonElement>) =>
  <button type="button" {...rest} className="btn icon" aria-label={count ? `${label}, ${count}` : label} title={label}><Icon name={icon} />{!!count && <span className="n">{count > 99 ? "99+" : count}</span>}</button>;
export const LinkButton = ({ to, kind = "", icon, size = "", children, ...rest }: { to: string; kind?: "main" | "plain" | ""; icon?: string; size?: string; children: ReactNode }) =>
  <Link to={to} {...rest} className={`btn ${kind === "main" ? "main-btn" : kind} ${size}`}>{icon && <Icon name={icon} size={18} />}{children}</Link>;

/** Today's page of a tear-off calendar. Sundays and holidays are red, as on the wall. */
function Leaf({ date, red }: { date: string; red?: boolean }) {
  const off = red || new Date(`${date}T00:00:00Z`).getUTCDay() === 0;
  return <time className={`leaf ${off ? "red" : ""}`} dateTime={date} aria-label={day(date, { weekday: "long", day: "numeric", month: "long" })}><span aria-hidden="true"><i>{day(date, { month: "long" })}</i><b>{day(date, { day: "numeric" })}</b>{day(date, { weekday: "long" })}</span></time>;
}
export function Head({ title, about, children, back, date, red }: { title: ReactNode; about?: ReactNode; children?: ReactNode; back?: [string, string]; date?: string; red?: boolean }) {
  useEffect(() => { if (typeof title === "string") document.title = `${title} – Kurinji`; }, [title]);
  return <header className="head">{date && <Leaf date={date} red={red} />}<div className="grow">{back && <Link className="crumb" to={back[0]}>‹ {back[1]}</Link>}<h1>{title}</h1>{about && <p>{about}</p>}</div>{children && <div className="row">{children}</div>}</header>;
}
export const Card = ({ title, more, children, className = "" }: { title?: ReactNode; more?: ReactNode; children: ReactNode; className?: string }) =>
  <section className={`card stack ${className}`}>{(title || more) && <div className="row between"><h2>{title}</h2>{more}</div>}{children}</section>;
export const Tag = ({ tone = "", children }: { tone?: string; children: ReactNode }) => <span className={`tag ${tone}`}>{children}</span>;
const TONES: Record<string, string> = {};
for (const [tone, words] of Object.entries({
  good: "approved active paid locked present filled hired accepted confirmed connected completed done open on_target signed issued published filed verified cleared resolved agreed closed_ok settled in",
  warn: "pending returned draft simulated on_notice half_day waiting expiring held retrying submitted sent in_progress scheduled behind late to_review screening",
  bad: "rejected separated absent failed overdue missing withdrawn_bad discrepancy given_up blocker error critical revoked expired no_show suspended missed",
  info: "leave week_off holiday on_duty wfh pre_joining info shortlisted interview offered allocated",
})) for (const w of words.split(" ")) TONES[w] = tone;
export const Status = ({ value, label }: { value?: string | null; label?: string }) => value ? <Tag tone={TONES[value] ?? ""}>{label ?? value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ")}</Tag> : null;

export const Empty = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) => <div className="empty"><strong>{title}</strong>{children && <p>{children}</p>}{action}</div>;
export const Loading = ({ rows = 4 }: { rows?: number }) => <div className="stack" role="status" aria-label="Loading">{Array.from({ length: rows }, (_, i) => <div key={i} className="load" style={{ width: `${95 - i * 13}%` }} />)}</div>;
export const Problem = ({ error, retry }: { error: ApiError; retry?: () => void }) => <div className="note bad-n stack s" role="alert"><strong>{error.status === 404 ? "This is not here, or you do not have access to it" : error.status === 403 ? "You do not have access to this" : "This could not be loaded"}</strong><span>{error.status === 404 ? "It may have been removed. Go back and choose it from the list." : error.message}</span>{retry && <div><Button size="sm" onClick={retry}>Try again</Button></div>}</div>;
/** Shows loading, the error, or the content. */
export function Show<T>({ q, children, rows }: { q: { data?: T; error: ApiError | null; refetch: () => unknown }; children: (d: T) => ReactNode; rows?: number }) {
  if (q.data !== undefined) return <>{children(q.data)}</>;
  return q.error ? <Problem error={q.error} retry={() => q.refetch()} /> : <Loading rows={rows} />;
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId();
  useEffect(() => { const d = ref.current!; if (!d.open) d.showModal(); return () => d.close(); }, []);
  return <dialog ref={ref} className={wide ? "wide" : ""} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === ref.current) onClose(); }}>
    <div className="dlg-head"><h2 id={id}>{title}</h2><IconButton icon="close" label="Close" onClick={onClose} /></div><div className="dlg">{children}</div></dialog>;
}
export function Confirm({ title, children, yes, danger, onYes, onClose, busy }: { title: string; children: ReactNode; yes: string; danger?: boolean; onYes: () => void; onClose: () => void; busy?: boolean }) {
  return <Dialog title={title} onClose={onClose}><div>{children}</div><div className="dlg-foot"><Button onClick={onClose}>Keep as it is</Button><Button kind={danger ? "danger" : "main"} busy={busy} onClick={onYes}>{yes}</Button></div></Dialog>;
}
export function Tabs({ items, value, onChange, label }: { items: [string, string][]; value: string; onChange: (v: string) => void; label: string }) {
  const move = (n: number) => { const i = items.findIndex((x) => x[0] === value), next = items[(i + n + items.length) % items.length]; onChange(next[0]); document.getElementById(`tab-${next[0]}`)?.focus(); };
  return <div className="tabs" role="tablist" aria-label={label} onKeyDown={(e) => { if (e.key === "ArrowRight") move(1); if (e.key === "ArrowLeft") move(-1); }}>{items.map(([k, l]) => <button key={k} id={`tab-${k}`} role="tab" aria-selected={k === value} tabIndex={k === value ? 0 : -1} onClick={() => onChange(k)}>{l}</button>)}</div>;
}
export const Segment = ({ items, value, onChange, label }: { items: [string, string][]; value: string; onChange: (v: string) => void; label: string }) => <div className="seg" role="group" aria-label={label}>{items.map(([k, l]) => <button key={k} type="button" aria-pressed={k === value} onClick={() => onChange(k)}>{l}</button>)}</div>;
export function Menu({ button, children, label }: { button: (p: { onClick: () => void; "aria-expanded": boolean }) => ReactNode; children: ReactNode; label: string }) {
  const [open, set] = useState(false), ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const out = (e: Event) => { if (!ref.current?.contains(e.target as Node)) set(false); }, key = (e: KeyboardEvent) => { if (e.key === "Escape") { set(false); ref.current?.querySelector("button")?.focus(); } };
    document.addEventListener("pointerdown", out); document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", out); document.removeEventListener("keydown", key); };
  }, [open]);
  return <div className="rel" ref={ref}>{button({ onClick: () => set(!open), "aria-expanded": open })}{open && <div className="pop" role="group" aria-label={label} onClick={() => set(false)}>{children}</div>}</div>;
}
/* Each person keeps one colour everywhere, so a list is easier to scan. All of them carry white text. */
const FACES = ["#3f58b5", "#1f7354", "#96580a", "#9c3a68", "#5f6a17", "#2b6a86", "#7a4a9a", "#8f4030"];
const face = (name: string) => FACES[[...name].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % FACES.length];
export const Avatar = ({ name, photo, big }: { name: string; photo?: number | null; big?: boolean }) => <span className={`avatar ${big ? "big" : ""}`} style={{ "--face": face(name) } as CSSProperties} aria-hidden="true">{photo ? <img src={`/api/files/${photo}/`} alt="" loading="lazy" /> : initials(name)}</span>;
export const Stat = ({ value, label, to, tone = "", hint }: { value: ReactNode; label: string; to?: string | null; tone?: string; hint?: string }) => to ? <Link className={`stat ${tone}`} to={to} title={hint}><b>{value}</b><span>{label}</span></Link> : <div className={`stat ${tone}`} title={hint}><b>{value}</b><span>{label}</span></div>;
export const Meter = ({ value, label }: { value: number; label: string }) => <div className="meter" role="progressbar" aria-label={label} aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${Math.min(100, Math.max(0, value))}%` }} /></div>;
export const Facts = ({ items }: { items: [string, ReactNode, boolean?][] }) => <dl className="facts">{items.map(([l, v, full]) => <div key={l} className={full ? "full" : ""}><dt>{l}</dt><dd>{v === null || v === undefined || v === "" ? "–" : v}</dd></div>)}</dl>;
export function Toasts() {
  const list = useSyncExternalStore(toasts.listen, toasts.get);
  return <div className="toasts" role="status" aria-live="polite">{list.map((t) => <div key={t.id} className={`toast ${t.tone}`}><span>{t.text}</span><button aria-label="Dismiss" onClick={() => dismiss(t.id)}><Icon name="close" size={18} /></button></div>)}</div>;
}
/** Small, safe Markdown: headings, lists, bold and links to this site. Everything else stays text. */
export function Markdown({ text }: { text: string }) {
  const line = (s: string): ReactNode[] => s.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)\s]+\))/).map((p, i) => {
    const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(p);
    if (link && (link[2].startsWith("/") || link[2].startsWith("https://"))) return <a key={i} href={link[2]} rel="noreferrer">{link[1]}</a>;
    return p.startsWith("**") && p.endsWith("**") && p.length > 4 ? <strong key={i}>{p.slice(2, -2)}</strong> : p;
  });
  const out: ReactNode[] = [];
  let items: string[] = [], ordered = false;
  const flush = () => { if (items.length) { const li = items.map((x, i) => <li key={i}>{line(x)}</li>); out.push(ordered ? <ol key={out.length}>{li}</ol> : <ul key={out.length}>{li}</ul>); items = []; } };
  for (const l of (text ?? "").split("\n")) {
    const b = /^\s*(?:[-*]|(\d+)\.)\s+(.*)/.exec(l), h = /^(#{1,3})\s+(.*)/.exec(l);
    if (b) { if (items.length && ordered !== !!b[1]) flush(); ordered = !!b[1]; items.push(b[2]); continue; }
    flush();
    if (h) { const T = (["h2", "h3", "h4"] as const)[h[1].length - 1]; out.push(<T key={out.length}>{line(h[2])}</T>); } else if (l.trim()) out.push(<p key={out.length}>{line(l)}</p>);
  }
  flush();
  return <div className="md">{out}</div>;
}
