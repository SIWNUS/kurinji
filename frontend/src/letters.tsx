import { type ReactNode, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api, type Row, useGet, useRun } from "./api";
import { field, FileInput, Form, Picker } from "./form";
import { day, sentence } from "./format";
import { Actions, RecordList, RecordPage } from "./records";
import { useApp } from "./app";
import { Button, Card, Dialog, Empty, Head, LinkButton, Show, Tag } from "./ui";

const FONTS: [string, string, string][] = [["noto", "Noto Sans", "'Noto Sans',sans-serif"], ["serif", "Noto Serif", "'Noto Serif',Georgia,serif"], ["liberation", "Like Arial", "Arial,'Liberation Sans',sans-serif"], ["times", "Like Times New Roman", "'Times New Roman','Liberation Serif',serif"], ["mono", "Typewriter", "'Courier New','Liberation Mono',monospace"]];
const START = { font: "noto", size: 10, colour: "#1d1b2e", heading: "#17382d", letterhead: true };
const css = (l: Row) => `body{font:${Number(l.size) * 1.45}px/1.5 ${FONTS.find((f) => f[0] === l.font)?.[2] ?? "sans-serif"};color:${l.colour};padding:28px;max-width:720px;margin:auto}h1,h2,h3{color:${l.heading}}h1{font-size:1.5em}h2{font-size:1.25em}h3{font-size:1.08em}.center{text-align:center}.right{text-align:right}.justify{text-align:justify}.indent{margin-left:24px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #c9cdc8;padding:5px 8px;text-align:left}`;
const marked = (html: string) => html.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, k: string) => `<span style="background:#fff0c2;border-radius:3px;padding:0 3px">${sentence(k)}</span>`);

/** The words of a letter, edited as they will be printed. */
function Words({ start, onChange, look, places }: { start: string; onChange: (html: string) => void; look: Row; places: [string, string][] }) {
  const box = useRef<HTMLDivElement>(null), at = useRef<Range | null>(null);
  useEffect(() => { if (box.current) box.current.innerHTML = start; }, [start]);
  const keep = () => { const s = getSelection(); if (s?.rangeCount && box.current?.contains(s.anchorNode)) at.current = s.getRangeAt(0); };
  const back = () => { box.current?.focus(); if (at.current) { const s = getSelection(); s?.removeAllRanges(); s?.addRange(at.current); } };
  const cmd = (c: string, v?: string) => { back(); document.execCommand(c, false, v); keep(); onChange(box.current?.innerHTML ?? ""); };
  const side = (c: string) => { back(); let n = getSelection()?.anchorNode as HTMLElement | null; while (n && n.parentElement !== box.current) n = n.parentElement; if (n instanceof HTMLElement) { n.className = n.className === c ? "" : c; onChange(box.current?.innerHTML ?? ""); } };
  const b = (label: string, run: () => void, show: ReactNode) => <button type="button" className="chip" title={label} aria-label={label} onMouseDown={(e) => e.preventDefault()} onClick={run}>{show}</button>;
  return <div className="stack s"><div className="chips" role="toolbar" aria-label="Format">{b("Bold", () => cmd("bold"), <strong>B</strong>)}{b("Italic", () => cmd("italic"), <em>I</em>)}{b("Underline", () => cmd("underline"), <u>U</u>)}{b("Heading", () => cmd("formatBlock", "h3"), "Heading")}{b("Normal text", () => cmd("formatBlock", "p"), "Text")}{b("List", () => cmd("insertUnorderedList"), "List")}{b("Centre", () => side("center"), "Centre")}{b("To the right", () => side("right"), "Right")}{b("Undo", () => cmd("undo"), "Undo")}
    <select className="in sm" style={{ width: "auto" }} aria-label="Insert a detail of the person" value="" onChange={(e) => cmd("insertText", `{{ ${e.target.value} }}`)}><option value="">Insert a detail…</option>{places.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></div>
    <style>{css(look).replaceAll(/(^|\})([^{}]+)\{/g, (_, a: string, s: string) => `${a}${s.split(",").map((x) => x === "body" ? ".words" : `.words ${x}`).join(",")}{`)}</style>
    <div ref={box} className="words" role="textbox" aria-multiline="true" aria-label="Text of the letter" contentEditable suppressContentEditableWarning onInput={() => onChange(box.current?.innerHTML ?? "")} onKeyUp={keep} onMouseUp={keep} onBlur={keep} onPaste={(e) => { e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain")); }} /></div>;
}
function Look({ look, set }: { look: Row; set: (d: Row) => void }) {
  return <div className="form"><div className="field"><label htmlFor="lf">Font</label><select id="lf" className="in" value={look.font} onChange={(e) => set({ font: e.target.value })}>{FONTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></div>
    <div className="field"><label htmlFor="ls">Size in points</label><input id="ls" className="in" type="number" min={8} max={14} step={0.5} value={look.size} onChange={(e) => set({ size: e.target.value })} /></div>
    <div className="field"><label htmlFor="lc">Colour of the text</label><input id="lc" className="in" type="color" value={look.colour} onChange={(e) => set({ colour: e.target.value })} /></div>
    <div className="field"><label htmlFor="lh">Colour of the headings</label><input id="lh" className="in" type="color" value={look.heading} onChange={(e) => set({ heading: e.target.value })} /></div>
    <label className="tick"><input type="checkbox" checked={look.letterhead !== false} onChange={(e) => set({ letterhead: e.target.checked })} />Print the company name and address at the top</label></div>;
}
const usePlaces = () => (useGet<{ places: [string, string][] }>("letter-import/").data?.places ?? []);

export function Templates() {
  const { can } = useApp();
  return <div className="stack l">{can("letter-templates", "create") && <section className="note row between"><span className="grow">Do you have your own letters on paper, as a PDF or in Word? Feed one in, with a name in it. The system copies it and marks what changes from person to person.</span><LinkButton to="/letters/import" kind="main" icon="upload">Read an existing letter</LinkButton></section>}<RecordList resource="letter-templates" /></div>;
}
export function Template() {
  const { id } = useParams(), q = useGet(`r/letter-templates/${id}/`);
  return <Show q={q}>{(t) => <TemplateBody key={`${t.id}${t.updated_at ?? ""}`} t={t} />}</Show>;
}
function TemplateBody({ t }: { t: Row }) {
  const { run, busy } = useRun(), nav = useNavigate(), places = usePlaces(), [look, setLook] = useState<Row>({ ...START, ...t.look }), [edit, setEdit] = useState(false), body = useRef<string>(t.body), [subject, setSubject] = useState<string>(t.subject);
  const same = JSON.stringify({ ...START, ...t.look, size: String(t.look?.size ?? START.size) }) === JSON.stringify({ ...look, size: String(look.size) }), may = t._can.update;
  return <div className="stack l"><Head title={t.name} back={["/r/letter-templates", "Letter templates"]} about={<span className="row"><Tag tone={t.active ? "good" : ""}>{t.active ? "In use" : "Not in use"}</Tag><span>Version {t.version}{t.company ? `, only for ${t.company__label}` : ", for every company"}. Changed {day(t.updated_at ?? t.created_at)}</span></span>}>
    {may && !edit && <Button kind="main" icon="edit" onClick={() => setEdit(true)}>Edit content</Button>}<a className="btn" href={`/api/letter-templates/${t.id}/`} target="_blank" rel="noreferrer">See an example</a><a className="btn" href={`/api/letter-templates/${t.id}/?blank=1`} target="_blank" rel="noreferrer">Print with blanks</a><Actions resource="letter-templates" record={t} skip={["new-version"]} /></Head>
    <div className="split"><Card title={edit ? "Content" : undefined}>{edit ? <div className="stack"><div className="field"><label htmlFor="subj">Subject</label><input id="subj" className="in" value={subject} onChange={(e) => setSubject(e.target.value)} /></div><Words start={t.body} look={look} places={places} onChange={(h) => { body.current = h; }} /><p className="small soft">The words in double brackets are filled in for each person. Letters that were already issued do not change.</p><div className="row"><Button kind="main" busy={busy} onClick={() => void run(() => api(`letter-templates/${t.id}/`, { subject, body: body.current })).then((r) => { if (r) { setEdit(false); if (r.id !== t.id) nav(`/r/letter-templates/${r.id}`); } })}>Save the content</Button><Button onClick={() => { body.current = t.body; setSubject(t.subject); setEdit(false); }}>Cancel</Button></div></div>
      : <iframe className="docview" sandbox="" title={t.name} srcDoc={`<style>${css(look)}</style>${look.letterhead !== false ? `<h1>${t.company__label ?? "Name of the company"}</h1>` : ""}<h2>${marked(t.subject)}</h2>${marked(t.body)}`} />}</Card>
      <div className="stack l"><Card title="Font and colour"><Look look={look} set={(d) => may && setLook({ ...look, ...d })} />{may && <div><Button kind={same ? "" : "main"} disabled={same} busy={busy} onClick={() => void run(() => api(`r/letter-templates/${t.id}/`, { look }, "PATCH"), { ok: "Saved. New letters look like this." })}>Save the look</Button></div>}</Card>
        <Card title="Other ways to change the words"><p className="soft">Print it with blanks, correct it on paper or type it again, then feed it back in.</p><div><LinkButton to={`/letters/import?key=${t.key}`} icon="upload">Read a new copy</LinkButton></div></Card></div></div></div>;
}

export function ImportLetter() {
  const { can } = useApp(), nav = useNavigate(), { run, busy } = useRun(), asked = new URLSearchParams(location.search).get("key") ?? "", all = useGet<{ kinds: [string, string][] }>("letter-import/"), [file, setFile] = useState<number | null>(null), [r, setR] = useState<Row | null>(null), [swaps, setSwaps] = useState<Row[]>([]), [look, setLook] = useState<Row>(START), [key, setKey] = useState(asked), [name, setName] = useState(""), [subject, setSubject] = useState(""), [company, setCompany] = useState<number | null>(null), html = useRef(""), places = usePlaces();
  const kinds = all.data?.kinds ?? [];
  if (!can("letter-templates", "create")) return <Empty title="You cannot add letter templates">Ask HR to do it, or ask your administrator for the permission.</Empty>;
  const read = (f: number) => void run(() => api("letter-import/", { file: f }), { ok: null, quiet: true }).then((x) => { if (x) { html.current = x.html; setSwaps(x.found); setLook({ ...START, letterhead: !x.found.some((s: Row) => s.place === "company" && x.html.indexOf(s.words) < 200) }); setR(x); } });
  const set = (i: number, d: Row) => setSwaps(swaps.map((s, k) => k === i ? { ...s, ...d } : s));
  return <><Head title="Add a letter" back={["/r/letter-templates", "Letter templates"]} about="Feed in a scan, a photo, a PDF or a Word file. A letter with somebody's name in it is fine: it is deleted once the copy is saved." />
    {!r ? <Card title="The letter"><FileInput value={file} accept="image/*,.pdf,.docx" onChange={(f) => { setFile(f); if (f) read(f); }} />{busy && <p role="status">Reading the letter. A scan takes up to a minute.</p>}{file && !busy && <div><Button onClick={() => read(file)}>Read it again</Button></div>}{!busy && <p className="soft">No letter to feed in? <Button size="sm" kind="plain" onClick={() => { html.current = ""; setR({ html: "<p></p>", found: [], note: "", places }); }}>Type it here</Button></p>}</Card>
      : <div className="stack l">{file && <div className="note">{r.note} <a href={`/api/files/${file}/`} target="_blank" rel="noreferrer">Open the original beside it</a></div>}
        <div className="split"><Card title={file ? "The copy" : "The letter"}><Words start={r.html} look={look} places={r.places} onChange={(h) => { html.current = h; }} /></Card>
          <div className="stack l"><Card title="Words that change for each person"><p className="soft small">Each of these becomes a blank that is filled in by itself. Remove what should stay as it is.</p><ul className="list">{swaps.map((s, i) => <li key={i} style={{ display: "grid", gap: 6 }}><input className="in" aria-label="Words in the letter" value={s.words} onChange={(e) => set(i, { words: e.target.value })} /><div className="row" style={{ flexWrap: "nowrap" }}><select className="in" aria-label={`What ${s.words || "it"} stands for`} value={s.place} onChange={(e) => set(i, { place: e.target.value })}><option value="">Choose what it stands for</option>{r.places.map(([k, l]: [string, string]) => <option key={k} value={k}>{l}</option>)}</select><Button size="sm" kind="plain" icon="trash" aria-label={`Leave ${s.words} as it is`} onClick={() => setSwaps(swaps.filter((_, k) => k !== i))} /></div></li>)}</ul><div><Button size="sm" icon="plus" onClick={() => setSwaps([...swaps, { words: "", place: "" }])}>Mark other words</Button></div></Card>
            <Card title="Font and colour"><Look look={look} set={(d) => setLook({ ...look, ...d })} /></Card>
            <Card title="Use it as"><div className="field"><label htmlFor="ik">Letter</label><select id="ik" className="in" value={key} onChange={(e) => setKey(e.target.value)}><option value="">A new kind of letter</option>{kinds.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>{key && <small>It replaces the present text. The earlier version is kept.</small>}</div>{!key && <div className="field"><label htmlFor="in">Name</label><input id="in" className="in" value={name} onChange={(e) => setName(e.target.value)} /></div>}<div className="field"><label htmlFor="is">Subject</label><input id="is" className="in" value={subject} placeholder={key ? "As before" : name} onChange={(e) => setSubject(e.target.value)} /></div>
              <div className="field"><label htmlFor="ic">Company</label><Picker id="ic" target="companies" value={company} placeholder="Every company" onChange={(v) => setCompany(v)} /></div><div className="row"><Button kind="main" busy={busy} onClick={() => void run(() => api("letter-import/", { file, html: html.current, swaps: swaps.filter((s) => s.words.trim()), key, name, subject, company, look }, "PUT")).then((x) => x && nav(`/r/letter-templates/${x.id}`))}>Save the template</Button></div></Card></div></div></div>}</>;
}

/** What a candidate with an accepted offer gives once, so that nobody types it again. */
export function Joining() {
  const q = useGet("joining/"), nav = useNavigate(), [done, setDone] = useState<Row | null>(null);
  return <><Head title="Your details for joining" back={["/", "Home"]} about="We need these to prepare your staff record, your salary and your letter. They are encrypted, and you give them only once." /><Show q={q}>{(d) => { const groups = [...new Set<string>(d.fields.map((f: Row) => f.group))]; return <Card><Form fields={d.fields.map((f: Row) => ({ ...field(f.name, f.label, f.type, { required: f.required, options: f.options, help: f.help }), group: f.group }))} groups={groups} initial={d.values} submit="Save my details" onSubmit={async (v) => { const x = await api("joining/", v); setDone(x); return x; }} /></Card>; }}</Show>
    {done && <Dialog title={done.code ? `Your staff code is ${done.code}` : "Your details are saved"} onClose={() => nav("/")}><p>{done.code ? "Everything is complete. We sent you an email that says how to sign in as an employee, and your letter is ready." : "Next, upload the documents we asked for, if you have not done it yet."}</p><div className="dlg-foot"><Button kind="main" onClick={() => done.code ? location.assign("/") : nav("/")}>Go home</Button></div></Dialog>}</>;
}
export function Offer() {
  const { id } = useParams();
  return <RecordPage resource="offers" id={Number(id)}>{(o) => <Missing offer={o} />}</RecordPage>;
}
function Missing({ offer }: { offer: Row }) {
  const q = useGet(offer.response === "accepted" ? `offers/${offer.id}/missing/` : null), d = q.data;
  if (!d?.waiting) return null;
  return <Card title="Before the staff record is made" more={<Tag tone={d.missing.length ? "warn" : "good"}>{d.missing.length ? `${d.missing.length} missing` : "Complete"}</Tag>}>{d.missing.length ? <ul className="list">{d.missing.map((m: Row, i: number) => <li key={i}><span className="grow">{m.what}</span><span className="soft small">{m.who === "us" ? "We do this" : "The candidate does this"}</span></li>)}</ul> : <p>Nothing is missing.</p>}<p className="soft small">{d.by_itself ? "When the last point is done, the staff code, account, salary and probation letter are made by themselves." : "Making staff records by itself is turned off in the settings. Use the button above."}</p></Card>;
}
