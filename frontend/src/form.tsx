import { type FormEvent, type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import { api, ApiError, type Row, useGet, useRun } from "./api";
import { money, sentence } from "./format";
import { Icon } from "./icons";
import { Button } from "./ui";

export type Field = { name: string; label: string; type: string; help?: string; readonly?: boolean; required?: boolean; default?: any; sensitive?: string | null; staff?: boolean; options?: any[] | null; colleagues?: boolean; target?: string | null; multiple?: boolean; shape?: string | null; computed?: boolean; group?: string };
export const field = (name: string, label: string, type = "text", o: Partial<Field> = {}): Field => ({ name, label, type, ...o });
type Opt = { id: number; label: string };
export const options = (f: Field): [string, string][] => (f.options ?? []).map((o) => Array.isArray(o) ? [String(o[0]), o[1]] : [String(o), sentence(String(o))]);

const useLater = <T,>(v: T, ms = 220) => { const [x, set] = useState(v); useEffect(() => { const t = setTimeout(() => set(v), ms); return () => clearTimeout(t); }, [v, ms]); return x; };

/** Type-ahead for records. Works with the arrow keys, Enter and Escape. */
export function Picker({ target, value, label, onChange, id, invalid, placeholder = "Type to search", describe, query = "" }: { target: string; value: number | null; label?: string; onChange: (id: number | null, label: string) => void; id?: string; invalid?: boolean; placeholder?: string; describe?: string; query?: string }) {
  const own = useId(), key = id ?? own, [text, setText] = useState<string | null>(null), [open, setOpen] = useState(false), [at, setAt] = useState(0), box = useRef<HTMLDivElement>(null);
  const q = useLater(text ?? "");
  const found = useGet<Opt[]>(open ? `r/${target}/options/?q=${encodeURIComponent(q)}${query}` : null, { keep: true });
  const named = useGet<Opt[]>(value && !label && text === null ? `r/${target}/options/?id=${value}${query}` : null);
  const shown = text ?? (value ? label || named.data?.[0]?.label || "" : "");
  const list = found.data ?? [];
  const choose = (o: Opt) => { onChange(o.id, o.label); setText(null); setOpen(false); };
  useEffect(() => { const out = (e: Event) => { if (!box.current?.contains(e.target as Node)) { setOpen(false); setText(null); } }; document.addEventListener("pointerdown", out); return () => document.removeEventListener("pointerdown", out); }, []);
  return <div className="pick" ref={box}><input className="in" id={key} role="combobox" aria-expanded={open} aria-controls={`${key}-list`} aria-autocomplete="list" aria-activedescendant={open && list[at] ? `${key}-${at}` : undefined} aria-invalid={invalid || undefined} aria-describedby={describe} autoComplete="off" placeholder={placeholder} value={shown}
    onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onChange={(e) => { setText(e.target.value); setAt(0); setOpen(true); if (!e.target.value) onChange(null, ""); }}
    onBlur={(e) => { if (!box.current?.contains(e.relatedTarget)) setTimeout(() => { if (!box.current?.contains(document.activeElement)) { setOpen(false); setText(null); } }, 150); }}
    onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setAt(Math.min(at + 1, list.length - 1)); } else if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(0, at - 1)); } else if (e.key === "Enter" && open && list[at]) { e.preventDefault(); choose(list[at]); } else if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); setOpen(false); setText(null); } }} />
    {open && <ul role="listbox" id={`${key}-list`}>{list.map((o, i) => <li key={o.id} id={`${key}-${i}`} role="option" aria-selected={i === at} onPointerDown={(e) => { e.preventDefault(); choose(o); }} onPointerEnter={() => setAt(i)}>{o.label}</li>)}{found.data && !list.length && <li aria-disabled="true" className="soft">Nothing matches. Try fewer letters.</li>}{found.error && <li className="bad">{found.error.message}</li>}</ul>}</div>;
}
export function MultiPicker({ target, value, labels, onChange, id }: { target: string; value: number[]; labels?: string[]; onChange: (v: number[]) => void; id?: string }) {
  const [names, setNames] = useState<Record<number, string>>(() => Object.fromEntries((labels ?? []).map((l, i) => [value[i], l])));
  const need = value.filter((v) => !names[v]), extra = useGet<Opt[]>(need.length ? `r/${target}/options/?id=${need.join(",")}` : null);
  const name = (v: number) => names[v] ?? extra.data?.find((o) => o.id === v)?.label ?? `#${v}`;
  return <div className="stack s">{value.length > 0 && <div className="chips">{value.map((v) => <span className="chip on" key={v}>{name(v)}<button type="button" aria-label={`Remove ${name(v)}`} onClick={() => onChange(value.filter((x) => x !== v))}><Icon name="close" size={14} /></button></span>)}</div>}
    <Picker id={id} target={target} value={null} placeholder="Type to add" onChange={(v, l) => { if (v && !value.includes(v)) { setNames({ ...names, [v]: l }); onChange([...value, v]); } }} /></div>;
}
export function FileInput({ value, name, onChange, id, accept, capture }: { value: number | null; name?: string; onChange: (id: number | null, name?: string) => void; id?: string; accept?: string; capture?: boolean }) {
  const { run, busy } = useRun(), [label, setLabel] = useState(name);
  const send = (f?: File) => { if (f) void run(async () => { const d = new FormData(); d.append("file", f); const r = await api("files/", d); setLabel(r.name); onChange(r.id, r.name); }, { ok: null, quiet: true }); };
  return <div className="stack s"><input id={id} className="in" type="file" accept={accept} capture={capture ? "environment" : undefined} disabled={busy} onChange={(e) => send(e.target.files?.[0])} />{busy ? <small role="status">Uploading…</small> : value ? <div className="row"><a href={`/api/files/${value}/`} target="_blank" rel="noreferrer">{label || "Open the file"}</a><Button size="sm" kind="plain" onClick={() => onChange(null)}>Remove</Button></div> : null}</div>;
}

const localIn = (v?: string | null) => v ? new Date(new Date(v).getTime() + 5.5 * 3600e3).toISOString().slice(0, 16) : "";
const Lines = ({ value, onChange, id, hint }: { value: string[]; onChange: (v: string[]) => void; id?: string; hint?: string }) => {
  const [t, set] = useState(value.join("\n"));
  return <textarea id={id} className="in" value={t} placeholder={hint ?? "One on each line"} onChange={(e) => { set(e.target.value); onChange(e.target.value.split("\n").map((x) => x.trim()).filter(Boolean)); }} />;
};
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const EMPLOYEE_FIELDS: CondField[] = [["company", "companies"], ["site", "sites"], ["department", "departments"], ["designation", "designations"], ["grade", "grades"], ["category", "employee-categories"], ["gender", ""], ["status", ""]].map(([name, target]) => ({ name, label: sentence(name), type: target ? "link" : "text", target }));
export type CondField = { name: string; label: string; type: string; options?: any[] | null; target?: string | null };
const OPS: [string, string][] = [["eq", "is"], ["ne", "is not"], ["gt", "is more than"], ["gte", "is at least"], ["lt", "is less than"], ["lte", "is at most"], ["in", "is one of"], ["contains", "contains"], ["blank", "is empty"], ["filled", "is filled in"]];
export function Conditions({ value, onChange, fields = EMPLOYEE_FIELDS, ops = OPS, none = "No conditions, so it always applies." }: { value: Row[]; onChange: (v: Row[]) => void; fields?: CondField[]; ops?: [string, string][]; none?: string }) {
  const set = (i: number, d: Row) => onChange(value.map((x, k) => k === i ? { ...x, ...d } : x));
  return <div className="stack s">{!value.length && <p className="soft small">{none}</p>}{value.map((c, i) => { const f = fields.find((x) => x.name === c.field), bare = ["blank", "filled", "this_month", "last_month"].includes(c.op); return <div className="row" key={i}>
    <select className="in sm" aria-label="Field" value={c.field ?? ""} onChange={(e) => set(i, { field: e.target.value, value: "" })}><option value="">Choose a field</option>{fields.map((x) => <option key={x.name} value={x.name}>{x.label}</option>)}{c.field && !f && <option value={c.field}>{sentence(c.field)}</option>}</select>
    <select className="in sm" aria-label="Comparison" value={c.op ?? "eq"} onChange={(e) => set(i, { op: e.target.value })}>{ops.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
    {!bare && <div style={{ minWidth: 160, flex: 1 }}>{f?.type === "link" && f.target && c.op !== "in" && c.op !== "contains" ? <Picker target={f.target} value={Number(c.value) || null} onChange={(v) => set(i, { value: v })} /> : f?.options && c.op !== "in" ? <select className="in" aria-label="Value" value={c.value ?? ""} onChange={(e) => set(i, { value: e.target.value })}><option value="">Choose</option>{options(f as Field).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select> : f?.type === "bool" ? <select className="in" aria-label="Value" value={String(c.value)} onChange={(e) => set(i, { value: e.target.value === "true" })}><option value="">Choose</option><option value="true">Yes</option><option value="false">No</option></select>
      : <input className="in" aria-label="Value" type={["money", "number", "int"].includes(f?.type ?? "") || c.op?.endsWith("_days") ? "number" : f?.type === "date" && c.op !== "in" ? "date" : "text"} value={Array.isArray(c.value) ? c.value.join(", ") : c.value ?? ""} placeholder={c.op === "in" ? "Separate with commas" : ""} onChange={(e) => set(i, { value: c.op === "in" ? e.target.value.split(",").map((x) => x.trim()) : e.target.value })} />}</div>}
    <Button size="sm" kind="plain" icon="trash" aria-label="Remove this condition" onClick={() => onChange(value.filter((_, k) => k !== i))} /></div>; })}<div><Button size="sm" icon="plus" onClick={() => onChange([...value, { field: fields[0]?.name ?? "", op: "eq", value: "" }])}>Add a condition</Button></div></div>;
}
export const KINDS: [string, string][] = [["text", "Short answer"], ["longtext", "Long answer"], ["number", "Number"], ["date", "Date"], ["choice", "One choice"], ["bool", "Yes or no"], ["file", "A file or photo"], ["note", "Text to read, no answer"]];
export const FILLS: [string, string][] = [["employee_name", "name"], ["employee_code", "staff code"], ["designation", "job title"], ["department", "department"], ["site", "workplace"], ["company", "company"], ["joined_on", "joining date"], ["birth_date", "date of birth"], ["parent_name", "father's or mother's name"], ["gender", "gender"], ["marital_status", "marital status"], ["address", "permanent address"], ["phone", "phone"], ["email", "email"], ["aadhaar", "Aadhaar, last four digits"], ["date", "today's date"]];
function Questions({ value, onChange, survey }: { value: Row[]; onChange: (v: Row[]) => void; survey: boolean }) {
  const l = survey ? "text" : "label", types: [string, string][] = survey ? [["scale", "Scale of 1 to 5"], ["choice", "One choice"], ["text", "Own words"]] : KINDS;
  const set = (i: number, d: Row) => onChange(value.map((x, k) => k === i ? { ...x, ...d } : x));
  const move = (i: number) => { const v = [...value]; [v[i - 1], v[i]] = [v[i], v[i - 1]]; onChange(v); };
  return <div className="stack">{value.map((q, i) => <div className="card stack s" key={q.key}><div className="row"><input className="in grow" aria-label={`Question ${i + 1}`} placeholder={`Question ${i + 1}`} value={q[l] ?? ""} onChange={(e) => set(i, { [l]: e.target.value })} /><select className="in sm" aria-label="Kind of answer" value={q.type} onChange={(e) => set(i, { type: e.target.value })}>{types.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></div>
    {q.type === "choice" && <Lines value={q.options ?? []} hint="One choice on each line" onChange={(o) => set(i, { options: o })} />}<div className="row between"><label className="tick"><input type="checkbox" disabled={q.type === "note"} checked={survey ? q.required !== false : !!q.required && q.type !== "note"} onChange={(e) => set(i, { required: e.target.checked })} />An answer is needed</label>{!survey && !["note", "file", "choice", "bool"].includes(q.type) && <select className="in sm" style={{ width: "auto" }} aria-label="Fill in by itself" value={q.fill ?? ""} onChange={(e) => set(i, { fill: e.target.value || undefined })}><option value="">The person types it</option>{FILLS.map(([k, t]) => <option key={k} value={k}>Filled in: {t}</option>)}</select>}<div className="row">{i > 0 && <Button size="sm" kind="plain" icon="up" onClick={() => move(i)}>Move up</Button>}<Button size="sm" kind="plain" icon="trash" onClick={() => onChange(value.filter((_, k) => k !== i))}>Remove</Button></div></div></div>)}
    <div><Button size="sm" icon="plus" onClick={() => onChange([...value, { key: `q${Date.now().toString(36)}`, [l]: "", type: types[0][0], required: true }])}>Add a question</Button></div></div>;
}
/** Edits any structured value a rule may hold: names with values, lists, and tables such as tax slabs. */
/** What the values of a payroll rule are called on the screen. */
export const WORDS: Record<string, string> = { employee: "Employee's part", employer: "Employer's part", eps: "Pension part of the employer", edli: "Deposit-linked insurance", admin: "Administration", eps_max_age: "Age at which the pension part ends", edli_ceiling: "Highest wage for deposit-linked insurance", ceiling: "Upper limit in rupees", ceiling_disability: "Upper limit with a disability", percent: "Percent", amount: "Rupees", slabs: "Slabs", cess_percent: "Cess %", cess: "Cess %", no_pan_percent: "Without a PAN, %", divisor: "Days in a month for this", min_days: "Days of work needed", min_years: "Years of service needed", fixed_term_min_years: "Years needed on a fixed term", eligibility: "Wages up to", min_percent: "Lowest %", max_percent: "Highest %", calculation_ceiling: "Wage counted up to", collect_months: "Months in which it is collected", rebate_max: "Highest rebate", rebate_income: "Rebate up to an income of", standard_deduction: "Standard deduction" };
export function Structure({ value, onChange, label = "Value", fixed }: { value: any; onChange: (v: any) => void; label?: string; fixed?: boolean }) {
  const [add, setAdd] = useState(""), name = (k: string) => (fixed && WORDS[k]) || sentence(k);
  if (Array.isArray(value) && value.some((x) => typeof x === "object" && x !== null)) {
    const rows = value as any[], grid = Array.isArray(rows[0]), cols: any[] = grid ? rows[0].map((_: any, i: number) => i) : [...new Set(rows.flatMap((r) => Object.keys(r)))];
    const head = (c: any) => grid ? (cols.length === 2 ? ["Up to (empty means no limit)", "Rate or amount"][c] : `Column ${c + 1}`) : name(String(c));
    return <div className="stack s"><div className="tablebox"><table><thead><tr>{cols.map((c) => <th key={c}>{head(c)}</th>)}<th /></tr></thead><tbody>{rows.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c}><Structure fixed={fixed} label={`${label} row ${i + 1} ${head(c)}`} value={r[c] ?? null} onChange={(v) => onChange(rows.map((x, k) => k !== i ? x : grid ? x.map((y: any, j: number) => j === c ? v : y) : { ...x, [c]: v }))} /></td>)}<td><Button size="sm" kind="plain" icon="trash" aria-label={`Remove row ${i + 1}`} onClick={() => onChange(rows.filter((_, k) => k !== i))} /></td></tr>)}</tbody></table></div><div><Button size="sm" icon="plus" onClick={() => onChange([...rows, grid ? cols.map(() => null) : Object.fromEntries(cols.map((c) => [c, null]))])}>Add a row</Button></div></div>;
  }
  if (Array.isArray(value)) return <Items label={label} value={value} onChange={onChange} />;
  if (value && typeof value === "object") return <div className="stack">{Object.entries(value).map(([k, v]) => <div key={k} className="field"><span className="lab">{name(k)}</span><div className="row top"><div className="grow"><Structure fixed={fixed} label={name(k)} value={v} onChange={(n) => onChange({ ...value, [k]: n })} /></div>{!fixed && <Button size="sm" kind="plain" icon="trash" aria-label={`Remove ${sentence(k)}`} onClick={() => { const n = { ...value }; delete n[k]; onChange(n); }} />}</div></div>)}
    {!fixed && <div className="row"><input className="in sm" aria-label="Name of a new value" placeholder="Name of a new value" value={add} onChange={(e) => setAdd(e.target.value)} /><Button size="sm" disabled={!add.trim() || add.trim() in value} onClick={() => { onChange({ ...value, [add.trim()]: "" }); setAdd(""); }}>Add</Button></div>}</div>;
  if (typeof value === "boolean") return <label className="tick"><input type="checkbox" checked={value} aria-label={label} onChange={(e) => onChange(e.target.checked)} />Yes</label>;
  return <input className="in" aria-label={label} value={value ?? ""} onChange={(e) => { const t = e.target.value; onChange(t === "" ? null : typeof value !== "string" && /^-?\d+(\.\d+)?$/.test(t) && !(t.startsWith("0") && t.length > 1 && t[1] !== ".") ? (t.includes(".") ? t : Number(t)) : t); }} />;
}
function Items({ value, onChange, label }: { value: any[]; onChange: (v: any[]) => void; label: string }) {
  const [t, set] = useState(value.join(", "));
  return <input className="in" aria-label={label} placeholder="Separate with commas" value={t} onChange={(e) => { set(e.target.value); onChange(e.target.value.split(",").map((x) => x.trim()).filter(Boolean).map((x) => /^-?\d+$/.test(x) ? Number(x) : x)); }} />;
}
function Pairs({ value, onChange, a, b }: { value: Row[]; onChange: (v: Row[]) => void; a: [string, string]; b: [string, string, boolean?] }) {
  const set = (i: number, d: Row) => onChange(value.map((x, k) => k === i ? { ...x, ...d } : x));
  return <div className="stack s">{value.map((r, i) => <div className="row" key={i}><input className="in grow" aria-label={a[1]} placeholder={a[1]} value={r[a[0]] ?? ""} onChange={(e) => set(i, { [a[0]]: e.target.value })} /><input className="in" style={{ flex: b[2] ? "0 0 110px" : 1 }} type={b[2] ? "number" : "text"} aria-label={b[1]} placeholder={b[1]} value={r[b[0]] ?? ""} onChange={(e) => set(i, { [b[0]]: b[2] ? Number(e.target.value) : e.target.value })} /><Button size="sm" kind="plain" icon="trash" aria-label="Remove" onClick={() => onChange(value.filter((_, k) => k !== i))} /></div>)}<div><Button size="sm" icon="plus" onClick={() => onChange([...value, { [a[0]]: "", [b[0]]: b[2] ? 0 : "" }])}>Add</Button></div></div>;
}
function Json({ f, value, onChange, id, values, resource }: { f: Field; value: any; onChange: (v: any) => void; id: string; values: Row; resource?: string }) {
  const list = value ?? [];
  if (["conditions", "applies_to", "eligibility"].includes(f.name)) return <Conditions value={list} onChange={onChange} />;
  if (f.name === "questions") return <Questions survey value={list} onChange={onChange} />;
  if (f.name === "fields") return <Questions survey={false} value={list} onChange={onChange} />;
  if (f.name === "criteria") return <Pairs value={list} onChange={onChange} a={["criterion", "What is judged"]} b={["weight", "Weight %", true]} />;
  if (f.name === "highlights") return <Pairs value={list} onChange={onChange} a={["control", "Name of the control"]} b={["text", "What to say about it"]} />;
  if (f.name === "week_offs") return <div className="chips">{DAYS.map((d, i) => <button type="button" className="chip" key={d} aria-pressed={list.includes(i)} onClick={() => onChange(list.includes(i) ? list.filter((x: number) => x !== i) : [...list, i].sort())}>{d}</button>)}</div>;
  if (f.name === "pattern") return <Items label={f.label} value={list} onChange={(v) => onChange(v.map(String))} />;
  if (f.name === "workflow_keys") return <Items label={f.label} value={list} onChange={onChange} />;
  if (f.name === "scores" && resource === "scorecards") return <Scores value={value ?? {}} onChange={onChange} names={["Knowledge", "Communication", "Problem solving", "Safety", "Teamwork"]} max={5} />;
  if (f.shape === "object") return <Structure value={value ?? {}} onChange={onChange} />;
  return <Lines id={id} value={list.map(String)} onChange={onChange} key={values.id ?? "new"} />;
}
export const Scores = ({ value, onChange, names, max }: { value: Row; onChange: (v: Row) => void; names: string[]; max: number }) => <div className="stack s">{[...new Set([...names, ...Object.keys(value)])].map((n) => <div className="row between" key={n}><span>{n}</span>{max <= 5 ? <div className="seg" role="group" aria-label={n}>{Array.from({ length: max }, (_, i) => i + 1).map((i) => <button key={i} type="button" aria-pressed={value[n] === i} onClick={() => onChange({ ...value, [n]: i })}>{i}</button>)}</div> : <input className="in sm" type="number" min={0} max={max} step="0.5" aria-label={`${n}, 0 to ${max}`} value={value[n] ?? ""} onChange={(e) => onChange({ ...value, [n]: Number(e.target.value) })} />}</div>)}</div>;

export function Input({ f, value, onChange, values, error, resource, criteria }: { f: Field; value: any; onChange: (v: any) => void; values: Row; error?: string; resource?: string; criteria?: string[] }) {
  const id = useId(), describe = [f.help ? `${id}-h` : "", error ? `${id}-e` : ""].filter(Boolean).join(" ") || undefined;
  const base = { id, className: "in", "aria-invalid": error ? true : undefined, "aria-describedby": describe, "aria-required": f.required || undefined, name: f.name } as const;
  const text = (e: { target: { value: string } }) => onChange(e.target.value);
  let el: ReactNode;
  if (f.type === "note") return <p className="field full strong" style={{ margin: "8px 0 0" }}>{f.label}</p>;
  if (f.multiple && f.target) el = <MultiPicker id={id} target={f.target} value={value ?? []} labels={values[`${f.name}__label`]} onChange={onChange} />;
  else switch (f.type) {
    case "bool": return <div className="field"><label className="tick"><input id={id} name={f.name} type="checkbox" checked={!!value} aria-describedby={describe} onChange={(e) => onChange(e.target.checked)} /><span>{f.label}</span></label>{f.help && <small id={`${id}-h`}>{f.help}</small>}{error && <span className="err" id={`${id}-e`}>{error}</span>}</div>;
    case "link": el = <Picker id={id} target={f.target!} query={f.colleagues ? "&colleagues=1" : ""} value={value || null} label={values[`${f.name}__label`] && value === values[`${f.name}__was`] ? values[`${f.name}__label`] : undefined} invalid={!!error} describe={describe} onChange={(v) => onChange(v)} />; break;
    case "file": el = <FileInput id={id} value={value || null} name={values[`${f.name}__label`]} onChange={onChange} />; break;
    case "choice": { const o = options(f); el = <select {...base} value={value ?? ""} onChange={text}>{!f.required || !value ? <option value="">{f.required ? "Choose" : "Not set"}</option> : null}{o.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>; break; }
    case "longtext": el = <textarea {...base} rows={["body", "terms"].includes(f.name) ? 10 : 3} value={value ?? ""} onChange={text} />; break;
    case "date": el = <input {...base} type="date" value={value ?? ""} onChange={text} />; break;
    case "time": el = <input {...base} type="time" value={(value ?? "").slice(0, 5)} onChange={text} />; break;
    case "datetime": el = <input {...base} type="datetime-local" value={localIn(value)} onChange={(e) => onChange(e.target.value ? `${e.target.value}:00+05:30` : null)} />; break;
    case "money": case "number": case "int": el = <><input {...base} inputMode={f.type === "int" ? "numeric" : "decimal"} value={value ?? ""} onChange={text} />{f.type === "money" && Number(value) >= 1000 && <small>{money(value)}</small>}</>; break;
    case "secret": el = <input {...base} type="password" autoComplete="new-password" value={value ?? ""} onChange={text} />; break;
    case "scores": el = <Scores value={value ?? {}} onChange={onChange} names={criteria ?? []} max={10} />; break;
    case "json": el = <Json f={f} value={value} onChange={onChange} id={id} values={values} resource={resource} />; break;
    default: el = <input {...base} type={f.name === "email" || f.name.endsWith("_email") ? "email" : f.name === "colour" ? "color" : "text"} value={value ?? ""} onChange={text} />;
  }
  const wide = f.type === "longtext" || f.type === "json" || f.type === "scores", own = f.type === "json" || f.type === "scores";
  return <div className={`field ${wide ? "full" : ""}`} role={own ? "group" : undefined} aria-label={own ? f.label : undefined}>{own ? <span className="lab">{f.label}{f.required && <span className="req"> *</span>}</span> : <label htmlFor={id}>{f.label}{f.required && <span className="req" aria-hidden="true"> *</span>}</label>}{el}{f.help && <small id={`${id}-h`}>{f.help}</small>}{error && <span className="err" id={`${id}-e`}>{error}</span>}</div>;
}

/** A form made from field descriptions. Errors from the server appear next to their field. */
export function Form({ fields, initial, submit, onSubmit, onCancel, extra, resource, children, criteria, changedOnly, groups }: { groups?: string[];  fields: Field[]; initial?: Row; submit: string; onSubmit: (v: Row) => Promise<unknown>; onCancel?: () => void; extra?: { label: string; run: (v: Row) => Promise<unknown> }; resource?: string; children?: (v: Row, set: (d: Row) => void) => ReactNode; criteria?: string[]; changedOnly?: boolean }) {
  const start = useMemo(() => { const v: Row = { ...initial }; for (const f of fields) { if (!(f.name in v) && f.default !== undefined && f.default !== null) v[f.name] = f.default; if (f.type === "link") v[`${f.name}__was`] = v[f.name]; } return v; }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [v, setV] = useState<Row>(start), [errors, setErrors] = useState<Record<string, string>>({}), [general, setGeneral] = useState(""), { run, busy } = useRun(), ref = useRef<HTMLFormElement>(null);
  const set = (d: Row) => { setV((o) => ({ ...o, ...d })); setErrors((o) => { const n = { ...o }; for (const k of Object.keys(d)) delete n[k]; return n; }); };
  const send = async (work: (v: Row) => Promise<unknown>) => {
    setGeneral("");
    const missing = Object.fromEntries(fields.filter((f) => f.required && f.type !== "bool" && (v[f.name] === undefined || v[f.name] === null || v[f.name] === "")).map((f) => [f.name, `${f.label} is needed.`]));
    if (Object.keys(missing).length) { setErrors(missing); requestAnimationFrame(() => ref.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus()); return; }
    const out: Row = {};
    for (const f of fields) { const x = v[f.name]; if (x === undefined || (changedOnly && JSON.stringify(x) === JSON.stringify(start[f.name]))) continue; if (x === "" && ["money", "number", "int", "date", "time", "datetime", "link", "file"].includes(f.type)) { if (changedOnly) out[f.name] = null; continue; } out[f.name] = x; }
    await run(() => work(out), { onError: (e: ApiError) => { const known = Object.entries(e.fields).filter(([k]) => fields.some((f) => f.name === k)); setErrors(Object.fromEntries(known.map(([k, m]) => [k, Array.isArray(m) ? m.join(" ") : String(m)]))); if (!known.length || known.every(([, m]) => !m)) setGeneral(e.message); requestAnimationFrame(() => (ref.current?.querySelector<HTMLElement>("[aria-invalid=true]") ?? ref.current?.querySelector<HTMLElement>("[role=alert]"))?.focus()); } });
  };
  return <form ref={ref} className="stack l" noValidate onSubmit={(e: FormEvent) => { e.preventDefault(); void send(onSubmit); }}>{general && <div className="note bad-n" role="alert" tabIndex={-1}>{general}</div>}
    {(groups ?? [""]).map((g) => <div key={g} className="stack">{g && <h2>{g}</h2>}<div className="form">{fields.filter((f) => !g || f.group === g).map((f) => <Input key={f.name} f={f} value={v[f.name]} values={v} resource={resource} criteria={criteria} error={errors[f.name]} onChange={(x) => set({ [f.name]: x })} />)}</div></div>)}{children?.(v, set)}
    <div className="dlg-foot">{onCancel && <Button onClick={onCancel}>Cancel</Button>}{extra && <Button busy={busy} onClick={() => void send(extra.run)}>{extra.label}</Button>}<Button type="submit" kind="main" busy={busy}>{submit}</Button></div></form>;
}
