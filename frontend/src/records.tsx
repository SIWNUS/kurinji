import { type ReactNode, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api, download, type Row, useGet, useRun } from "./api";
import { useApp } from "./app";
import { low, day, money, num, sentence, time, when } from "./format";
import { type Field, FILLS, Form, KINDS, options, Picker } from "./form";
import { Icon } from "./icons";
import { Avatar, Button, Card, Confirm, Dialog, Empty, Head, IconButton, Loading, Markdown, Menu, Problem, Show, Status, Tabs, Tag } from "./ui";

export type Action = { name: string; label: string; fields: Field[]; danger?: boolean; help?: string; primary?: boolean };
export type Meta = { key: string; module: string; label: string; label_plural: string; help: string; can: Record<string, boolean>; fields: Field[]; list: string[]; filters: string[]; search: boolean; workflow: string | null; date_field: string; own_only: boolean; emp_field: string; actions: Action[]; row_actions: Action[]; children: { key: string; field: string; label: string }[] };
export const useMeta = (key: string | null) => useGet<Meta>(key && `r/${key}/meta/`);

/** Records with a screen of their own open there. */
export const recordUrl = (key: string, id: number | string) => ({ employees: `/people/${id}`, "payroll-runs": `/payroll/${id}`, payslips: `/payslip/${id}`, tickets: `/helpdesk/${id}`, cases: `/cases/${id}`, policies: `/policies/${id}`, letters: `/letter/${id}`, enrolments: `/learning/${id}`, "salary-structures": `/salary-structures/${id}`, workflows: `/workflows/${id}`, articles: `/help/${id}` })[key] ?? `/r/${key}/${id}`;

function plain(v: any): ReactNode {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (Array.isArray(v)) return !v.length ? "–" : v.every((x) => typeof x !== "object" || x === null) ? v.map((x) => x ?? "no limit").join(", ") : <Nested rows={v} />;
  if (typeof v === "object") return <dl className="facts">{Object.entries(v).map(([k, x]) => <div key={k} className={typeof x === "object" && x ? "full" : ""}><dt>{sentence(k)}</dt><dd>{plain(x)}</dd></div>)}</dl>;
  return String(v);
}
function Nested({ rows }: { rows: any[] }) {
  const grid = Array.isArray(rows[0]), cols: any[] = grid ? rows[0].map((_: any, i: number) => i) : [...new Set(rows.flatMap((r) => Object.keys(r ?? {})))].filter((c) => c !== "ref" && c !== "key");
  return <div className="tablebox"><table>{!grid && <thead><tr>{cols.map((c) => <th key={c}>{sentence(String(c))}</th>)}</tr></thead>}<tbody>{rows.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c}>{r[c] === null ? (grid ? "no limit" : "–") : /^\d+\.\d\d$/.test(String(r[c])) ? <span className="num">{money(r[c], 2)}</span> : plain(r[c])}</td>)}</tr>)}</tbody></table></div>;
}
function Questions({ rows }: { rows: Row[] }) {
  return <ol className="list">{rows.map((q, i) => <li key={i}><div className="grow">{q.type === "note" ? <strong>{q.label}</strong> : q.label}{q.required && q.type !== "note" && <span className="req"> *</span>}<div className="small soft">{[KINDS.find(([k]) => k === q.type)?.[1], q.options?.length && q.options.join(", "), q.fill && `filled in: ${FILLS.find(([k]) => k === q.fill)?.[1] ?? q.fill}`].filter(Boolean).join(". ")}</div></div></li>)}</ol>;
}
export function Value({ f, row, link = true }: { f: Field; row: Row; link?: boolean }) {
  const v = row[f.name], label = row[`${f.name}__label`];
  if (f.multiple) return <>{Array.isArray(label) && label.length ? label.join(", ") : "All"}</>;
  if (v === null || v === undefined || v === "") return <span className="soft">–</span>;
  switch (f.type) {
    case "money": if (String(row.calc).startsWith("percent") && f.name === "amount") return <>{num(v)}%</>; if (row.calc === "balance" && f.name === "amount") return <span className="soft">–</span>; return <>{money(v, Number(v) % 1 ? 2 : 0)}</>;
    case "number": case "int": return <>{num(v)}</>;
    case "date": return <span className="nowrap">{day(v)}</span>;
    case "datetime": return <span className="nowrap">{when(v)}</span>;
    case "time": return <>{time(`2000-01-01T${v}+05:30`)}</>;
    case "bool": return v ? <Tag tone="info">Yes</Tag> : <span className="soft">No</span>;
    case "choice": return <Status value={String(v)} label={label || options(f).find(([k]) => k === String(v))?.[1]} />;
    case "link": return link && f.target ? <Link to={recordUrl(f.target, v)}>{label || `#${v}`}</Link> : <>{label || `#${v}`}</>;
    case "file": return <a href={`/api/files/${v}/`} target="_blank" rel="noreferrer">{label || "Open"}</a>;
    case "json": return f.name === "fields" && Array.isArray(v) && v[0]?.label ? <Questions rows={v} /> : <>{plain(v)}</>;
    case "longtext": return <span className="pre">{v}</span>;
    default: return f.name === "colour" ? <span className="row"><i style={{ width: 18, height: 18, borderRadius: 5, background: v }} />{v}</span> : f.name === "status" ? <Status value={String(v)} label={label} /> : typeof v === "object" ? <>{plain(v)}</> : <>{label || String(v)}</>;
  }
}

/** Runs one of a record's or list's actions, asking for its fields first. */
export function ActionButton({ resource, id, action, kind, onDone, size = "", criteria }: { resource: string; id?: number; action: Action; kind?: "main" | "" | "danger" | "plain"; onDone?: (r: Row) => void; size?: "" | "sm"; criteria?: string[] }) {
  const [open, set] = useState(false), [result, setResult] = useState<Row | null>(null), { run, busy } = useRun();
  const go = async (values: Row) => { const r = await api(`r/${resource}/${id ? `${id}/` : ""}do/${action.name}/`, values); return r; };
  const after = (r: Row | undefined) => { if (!r) return; set(false); if (r.rows || r.password || r.secret || r.accounts) setResult(r); onDone?.(r); };
  const ask = action.fields.length > 0 || action.danger || action.help;
  return <><Button size={size} kind={kind ?? (action.danger ? "danger" : action.primary ? "main" : "")} busy={busy} data-help={`do-${action.name}`} onClick={() => ask ? set(true) : void run(() => go({})).then(after)}>{action.label}</Button>
    {open && (action.fields.length ? <Dialog title={action.label} onClose={() => set(false)}>{action.help && <p className="soft">{action.help}</p>}<Form fields={action.fields} criteria={criteria} submit={action.label} onCancel={() => set(false)} onSubmit={async (v) => { const r = await go(v); after(r); return r; }} /></Dialog>
      : <Confirm title={`${action.label}?`} yes={action.label} danger={action.danger} busy={busy} onClose={() => set(false)} onYes={() => void run(() => go({})).then(after)}><p>{action.help || "This cannot be undone from this screen."}</p></Confirm>)}
    {result && <Dialog wide title={action.label} onClose={() => setResult(null)}><p className="strong">{result.detail}</p>{result.password && <p>Temporary password: <strong>{result.password}</strong>. It is shown only once.</p>}{result.secret && <p>Secret: <strong className="pre">{result.secret}</strong>. It is shown only once.</p>}{(result.rows ?? result.accounts)?.length > 0 && <Nested rows={result.rows ?? result.accounts} />}</Dialog>}</>;
}

const editable = (m: Meta, isNew: boolean, staff: boolean) => m.fields.filter((f) => !f.readonly && !f.computed && f.name !== "id" && !(f.staff && !staff) && !(isNew && f.name === "status" && m.workflow));
export function RecordForm({ meta, record, preset, start, onDone, onCancel }: { meta: Meta; record?: Row; preset?: Row; start?: Row; onDone: (r: Row) => void; onCancel: () => void }) {
  const staff = !meta.own_only, fields = editable(meta, !record, staff).filter((f) => record || !(preset && f.name in preset)).filter((f) => !(record?._hidden ?? []).includes(f.name) && (staff || f.name !== meta.emp_field));
  const send = async (v: Row, draft = false) => { const r = await api(record ? `r/${meta.key}/${record.id}/` : `r/${meta.key}/`, record ? v : { ...preset, ...v, ...(draft ? { _draft: true } : {}) }, record ? "PATCH" : "POST"); onDone(r); return { ...r, detail: record ? "Saved." : draft ? "Saved as a draft." : meta.workflow ? "Sent for approval." : `${meta.label} added.` }; };
  return <Form fields={fields} initial={record ?? start} changedOnly={!!record} resource={meta.key} submit={record ? "Save changes" : meta.workflow ? "Send for approval" : `Add ${low(meta.label)}`} extra={!record && meta.workflow ? { label: "Save as draft", run: (v) => send(v, true) } : undefined} onSubmit={(v) => send(v)} onCancel={onCancel} />;
}

const COLUMN: Record<string, (r: Row) => ReactNode> = { image: () => null };
/** A list for any kind of record: search, filters, sorting, pages, export and new. The address holds the state, so it can be shared. */
export function RecordList({ resource, fixed, embedded, title, about, children, tools }: { resource: string; fixed?: Record<string, string | number>; embedded?: boolean; title?: string; about?: string; children?: ReactNode; tools?: ReactNode }) {
  const [url, setUrl] = useSearchParams(), [local, setLocal] = useState(() => new URLSearchParams()), params = embedded ? local : url, setParams = embedded ? setLocal : setUrl;
  const meta = useMeta(resource), nav = useNavigate(), { can } = useApp(), { run, busy } = useRun();
  const [text, setText] = useState(params.get("q") ?? ""), [creating, setCreating] = useState(params.get("new") === "1" || params.has("new")), [filtering, setFiltering] = useState(false);
  const own = Object.fromEntries([...params].filter(([k]) => !["new", "as", "tour"].includes(k)));
  const query = new URLSearchParams({ page_size: embedded ? "10" : "25", ...own, ...Object.fromEntries(Object.entries(fixed ?? {}).map(([k, v]) => [k, String(v)])) }).toString();
  const rows = useGet(`r/${resource}/?${query}`, { keep: true });
  const patch = (d: Record<string, string | null>) => { const n = new URLSearchParams(params); for (const [k, v] of Object.entries(d)) { if (v) n.set(k, v); else n.delete(k); } if (!("page" in d)) n.delete("page"); n.delete("new"); (setParams as any)(n, { replace: true }); };
  useEffect(() => { if ((params.get("q") ?? "") === text) return; const t = setTimeout(() => patch({ q: text || null }), 300); return () => clearTimeout(t); });  
  const m = meta.data;
  if (!m) return meta.error ? <Problem error={meta.error} retry={() => meta.refetch()} /> : <Loading />;
  const fields = Object.fromEntries(m.fields.map((f) => [f.name, f])), people = resource === "employees", cols = m.list.filter((c) => !(people && ["code", "last_name"].includes(c))).filter((c) => !(c in COLUMN) && !(fixed && c in fixed) && fields[c]).slice(0, embedded ? 6 : 9), page = Number(own.page ?? 1), count = rows.data?.count ?? 0, size = rows.data?.page_size ?? 25, sort = own.sort ?? "";
  const filters = m.filters.filter((f) => !(fixed && f in fixed)), active = filters.filter((f) => own[f]), sortable = (n: string) => !fields[n]?.computed && fields[n]?.type !== "json" && !fields[n]?.multiple;
  const filterName = (n: string) => { const f = fields[n]; const v = own[n]; const o = f && options(f).find(([k]) => k === v)?.[1]; return `${f?.label ?? sentence(n.replace("__", " "))}: ${o ?? (v === "true" ? "Yes" : v === "false" ? "No" : f?.type === "link" ? rows.data?.results?.[0]?.[`${n}__label`] ?? "chosen" : v)}`; };
  const isNew = m.can.create && !["letters"].includes(resource), H = embedded ? "h3" : "h1";
  const bar = <>{tools}{m.actions.map((a) => <ActionButton key={a.name} resource={resource} action={a} />)}{!embedded && m.can.import && <Link className="btn" to={`/import?kind=${resource}`} data-help="import"><Icon name="upload" size={18} />Import</Link>}{m.can.export && !embedded && <Menu label="Export" button={(p) => <Button {...p} icon="download" busy={busy} data-help="export">Export</Button>}>{[["xlsx", "Excel"], ["csv", "CSV"], ["pdf", "PDF"]].map(([k, l]) => <button key={k} onClick={() => void run(() => download(`r/${resource}/export/?${query}&format_=${k}`), { ok: "Your file is downloaded.", quiet: true })}>{l}</button>)}</Menu>}{isNew && <Button size={embedded ? "sm" : ""} kind={embedded ? "" : "main"} icon="plus" data-help="new" onClick={() => setCreating(true)}>{m.workflow && !embedded ? `New ${low(m.label)}` : `Add${embedded ? "" : ` ${low(m.label)}`}`}</Button>}</>;
  return <section className="stack">{embedded ? <div className="row between"><H>{title ?? m.label_plural}{rows.data ? <span className="soft small"> {num(count)}</span> : null}</H><div className="row">{bar}</div></div> : <Head title={title ?? m.label_plural} about={about ?? m.help}>{bar}</Head>}{children}
    {(!embedded || count > 10 || text) && <div className="row">{m.search && <input className="in" style={{ maxWidth: 320 }} type="search" data-help="search" aria-label={`Search ${low(m.label_plural)}`} placeholder="Search" value={text} onChange={(e) => setText(e.target.value)} />}{filters.length > 0 && <Button icon="filter" aria-expanded={filtering} onClick={() => setFiltering(!filtering)}>Filter</Button>}{active.map((f) => <span className="chip on" key={f}>{filterName(f)}<button aria-label={`Remove filter ${fields[f]?.label ?? f}`} onClick={() => patch({ [f]: null })}><Icon name="close" size={14} /></button></span>)}<span className="soft small" role="status">{rows.data ? `${num(count)} ${count === 1 ? low(m.label) : low(m.label_plural)}` : ""}</span></div>}
    {filtering && <div className="card form">{filters.map((n) => { const f = fields[n], label = f?.label ?? sentence(n.split("__").pop()!), target = f?.target ?? ({ company: "companies", site: "sites", department: "departments", category: "employee-categories", grade: "grades" } as Row)[n.split("__").pop()!]; return <div className="field" key={n}><label htmlFor={`f-${n}`}>{label}</label>{target ? <Picker id={`f-${n}`} target={target} value={Number(own[n]) || null} onChange={(v) => patch({ [n]: v ? String(v) : null })} /> : f?.options?.length || f?.type === "bool" ? <select id={`f-${n}`} className="in" value={own[n] ?? ""} onChange={(e) => patch({ [n]: e.target.value })}><option value="">Any</option>{(f.type === "bool" ? [["true", "Yes"], ["false", "No"]] : options(f)).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select> : <input id={`f-${n}`} className="in" type={f?.type === "date" ? "date" : "text"} defaultValue={own[n] ?? ""} onBlur={(e) => patch({ [n]: e.target.value })} />}</div>; })}{m.date_field && ["after", "before"].map((k) => <div className="field" key={k}><label htmlFor={`f-${k}`}>{k === "after" ? "From" : "Up to"}</label><input id={`f-${k}`} className="in" type="date" value={own[k] ?? ""} onChange={(e) => patch({ [k]: e.target.value })} /></div>)}</div>}
    {rows.error && !rows.data ? <Problem error={rows.error} retry={() => rows.refetch()} /> : !rows.data ? <Loading /> : !rows.data.results.length ? (embedded ? <p className="soft">Nothing here yet.</p> : <div className="card"><Empty title={active.length || own.q ? "Nothing matches" : `No ${low(m.label_plural)} yet`} action={active.length || own.q ? <Button onClick={() => { setText(""); setParams(new URLSearchParams()); }}>Clear search and filters</Button> : isNew ? <Button kind="main" icon="plus" onClick={() => setCreating(true)}>Add {low(m.label)}</Button> : undefined}>{active.length || own.q ? "Remove a filter or use fewer letters." : m.help || (isNew ? "Add the first one, or import a list from Excel." : "They will appear here when there are some.")}</Empty></div>)
      : <div className="tablebox"><table className="cards-phone"><thead><tr>{cols.map((c) => <th key={c} className={["money", "number"].includes(fields[c].type) ? "num" : ""} aria-sort={sort === c ? "ascending" : sort === `-${c}` ? "descending" : undefined}>{sortable(c) ? <button onClick={() => patch({ sort: sort === c ? `-${c}` : c })}>{people && c === "first_name" ? "Name" : fields[c].label}{sort.replace("-", "") === c && <Icon name={sort.startsWith("-") ? "down" : "up"} size={13} />}</button> : fields[c].label}</th>)}</tr></thead>
        <tbody>{rows.data.results.map((r: Row) => { const to = recordUrl(resource, r.id); return <tr key={r.id} className="go" onClick={(e) => { if (!(e.target as HTMLElement).closest("a,button,input")) nav(to); }}>{cols.map((c, i) => <td key={c} data-l={fields[c].label} className={`${["money", "number"].includes(fields[c].type) ? "num" : ""} ${r[c] === null || r[c] === "" ? "blank" : ""}`}>{people && c === "first_name" ? <Link className="who" to={to}><Avatar name={`${r.first_name} ${r.last_name}`} /><span><strong>{r.first_name} {r.last_name}</strong><small>{r.code}</small></span></Link> : i === 0 ? <Link className="cell" to={to}>{r[`${c}__label`] || (["date", "datetime", "money", "bool"].includes(fields[c].type) ? <Value f={fields[c]} row={r} link={false} /> : r[c] ? String(r[c]) : r._label)}</Link> : <Value f={fields[c]} row={r} link={false} />}</td>)}</tr>; })}</tbody></table></div>}
    {count > size && <nav className="row between" aria-label="Pages"><Button icon="left" disabled={page <= 1} onClick={() => patch({ page: String(page - 1) })}>Previous</Button><span className="soft">Page {page} of {num(Math.ceil(count / size))}</span><Button disabled={page * size >= count} onClick={() => patch({ page: String(page + 1) })}>Next<Icon name="right" size={18} /></Button></nav>}
    {creating && isNew && <Dialog wide title={m.workflow ? `New ${low(m.label)}` : `Add ${low(m.label)}`} onClose={() => { setCreating(false); if (params.has("new")) patch({}); }}>{!can(resource, "create") ? null : <RecordForm meta={m} preset={fixed} start={params.has("new") ? Object.fromEntries(Object.entries(own).filter(([k]) => fields[k])) : undefined} onCancel={() => setCreating(false)} onDone={() => { setCreating(false); if (params.has("new")) patch({}); }} />}</Dialog>}</section>;
}
export function ListPage() { const { key } = useParams(); return <RecordList key={key} resource={key!} />; }

export function Flow({ workflow }: { workflow: Row }) {
  return <Card title="Approval"><ol className="flowline">{(workflow.steps ?? []).map((s: Row, i: number) => <li key={i} className={s.status === "approved" ? "done" : s.status === "open" ? "now" : ""}><div>{s.name}</div><div className="soft small">{s.by ? `${sentence(s.status)} by ${s.by}${s.on_behalf_of ? ` for ${s.on_behalf_of}` : ""}, ${when(s.at)}` : s.status === "open" ? `Waiting for ${s.people?.join(", ") || "an approver"}` : sentence(s.status ?? "")}</div>{s.comment && <div className="small">“{s.comment}”</div>}{s.note && <div className="small soft">{s.note}</div>}</li>)}</ol></Card>;
}
export function History({ resource, id }: { resource: string; id: number }) {
  const q = useGet<Row[]>(`r/${resource}/${id}/history/`);
  const show = (v: any) => v === null || v === "" ? "empty" : typeof v === "object" ? JSON.stringify(v) : String(v);
  return <Show q={q}>{(d) => !d.length ? <Empty title="No changes recorded">Changes appear here from now on.</Empty> : <ul className="list">{d.map((h, i) => <li key={i}><div className="grow"><strong>{sentence(h.action)}</strong> <span className="soft">by {h.by}, {when(h.at)}{h.source && h.source !== "web" ? `, ${h.source}` : ""}</span>{h.changes.length > 0 && <ul className="small">{h.changes.slice(0, 20).map((c: Row) => <li key={c.field}>{sentence(c.field)}: <span className="soft">{show(c.old)}</span> to {show(c.new)}</li>)}</ul>}</div></li>)}</ul>}</Show>;
}
export function Actions({ resource, record, skip = [], criteria }: { resource: string; record: Row; skip?: string[]; criteria?: string[] }) {
  return <>{(record._actions ?? []).filter((a: Action) => !skip.includes(a.name)).map((a: Action) => <ActionButton key={a.name} resource={resource} id={record.id} action={a} criteria={criteria} />)}</>;
}
export function EditDelete({ meta, record, onGone }: { meta: Meta; record: Row; onGone?: () => void }) {
  const [edit, setEdit] = useState(false), [del, setDel] = useState(false), { run, busy } = useRun();
  return <>{record._can?.update && <Button icon="edit" data-help="edit" onClick={() => setEdit(true)}>Edit</Button>}{record._can?.delete && <IconButton icon="trash" label={`Delete ${low(meta.label)}`} onClick={() => setDel(true)} />}
    {edit && <Dialog wide title={`Edit ${low(meta.label)}`} onClose={() => setEdit(false)}><RecordForm meta={meta} record={record} onCancel={() => setEdit(false)} onDone={() => setEdit(false)} /></Dialog>}
    {del && <Confirm danger title={`Delete this ${low(meta.label)}?`} yes="Delete" busy={busy} onClose={() => setDel(false)} onYes={() => void run(() => api(`r/${meta.key}/${record.id}/`, undefined, "DELETE"), { ok: "Deleted.", quiet: true }).then(() => { setDel(false); onGone?.(); })}><p>{record._label} will be removed. The audit log keeps a note of it.</p></Confirm>}</>;
}
export function Details({ meta, record, skip = [] }: { meta: Meta; record: Row; skip?: string[] }) {
  const fs = meta.fields.filter((f) => !["id", ...skip].includes(f.name) && !(record._hidden ?? []).includes(f.name) && f.name in record && !(["created_at"].includes(f.name)));
  const [all, setAll] = useState(false), filled = fs.filter((f) => { const v = record[f.name]; return v !== null && v !== "" && !(Array.isArray(v) && !v.length) && !(typeof v === "object" && !Object.keys(v ?? {}).length); });
  const html = fs.find((f) => f.name === "html");
  return <Card><dl className="facts">{(all ? fs : filled).filter((f) => f !== html).map((f) => <div key={f.name} className={["longtext", "json"].includes(f.type) ? "full" : ""}><dt>{f.label}</dt><dd>{f.name === "body" ? <Markdown text={record.body} /> : <Value f={f} row={record} />}</dd></div>)}</dl>{fs.length > filled.length && <div><Button size="sm" kind="plain" onClick={() => setAll(!all)}>{all ? "Hide empty fields" : `Show ${fs.length - filled.length} empty fields`}</Button></div>}</Card>;
}
export const SUMMARY: Record<string, string> = { candidates: "resume", applications: "feedback", appraisals: "appraisal", surveys: "survey", tickets: "ticket", policies: "policy" };
/** Any record: what it says, what can be done, where its approval stands, what belongs to it and what changed. */
export function RecordPage({ resource, id, top, children, skipActions, skipDetails }: { skipDetails?: string[];  resource: string; id: number; top?: (r: Row) => ReactNode; children?: (r: Row) => ReactNode; skipActions?: string[] }) {
  const meta = useMeta(resource), rec = useGet(`r/${resource}/${id}/`), nav = useNavigate(), [tab, setTab] = useState("");
  const m = meta.data;
  if (rec.error && !rec.data) return <Problem error={rec.error} retry={() => rec.refetch()} />;
  if (!m || !rec.data) return meta.error ? <Problem error={meta.error} /> : <Loading />;
  const r = rec.data, tabs: [string, string][] = [...m.children.map((c) => [c.key, c.label] as [string, string]), ["history", "History"]], at = tab || tabs[0][0], kid = m.children.find((c) => c.key === at);
  const criteria = resource === "award-nominations" ? r.criteria?.map((c: Row) => c.criterion) : undefined;
  return <div className="stack l"><Head title={r._label} back={[`/r/${resource}`, m.label_plural]} about={<span className="row">{r.status && <Status value={r.status} label={r.status__label ?? options(m.fields.find((f) => f.name === "status") ?? { name: "", label: "", type: "" }).find(([k]) => k === r.status)?.[1]} />}<span>Added {day(r.created_at)}</span></span>}><Actions resource={resource} record={r} skip={skipActions} criteria={criteria} /><EditDelete meta={m} record={r} onGone={() => nav(`/r/${resource}`)} /></Head>
    {top?.(r)}{r._workflow?.steps?.length > 0 && <Flow workflow={r._workflow} />}<Details meta={m} record={r} skip={skipDetails} />{SUMMARY[resource] && <Summary resource={resource} id={id} />}{children?.(r)}
    <Tabs label="More about this record" items={tabs} value={at} onChange={setTab} />{kid ? <RecordList key={kid.key} embedded resource={kid.key} title={kid.label} fixed={{ [kid.field]: id }} /> : <History resource={resource} id={id} />}</div>;
}
export function DetailPage() { const { key, id } = useParams(); return <RecordPage key={`${key}${id}`} resource={key!} id={Number(id)} />; }

/** A short summary of something long, always with its source. Nothing here decides anything. */
export function Summary({ resource, id }: { resource: string; id: number }) {
  const [s, set] = useState<Row | null>(null), [no, setNo] = useState(""), { run, busy } = useRun();
  const ask = (again: boolean) => void run(() => api("ai/summary/", { resource, id, again }), { quiet: true, ok: null, onError: (e) => setNo(e.message) }).then((r) => r && set(r));
  return <Card title="Summary" more={<Button size="sm" icon="spark" busy={busy} onClick={() => ask(!!s)}>{s ? "Write again" : "Summarise"}</Button>}>{s ? <><Markdown text={s.text} /><p className="soft small">Written by AI from this record on {when(s.at)}. Check it against the details above before you act.</p></> : <p className="soft">{no || "Get the main points of this record in a few lines."}</p>}</Card>;
}
