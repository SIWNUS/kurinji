import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Row, useGet, useRun } from "./api";
import { useApp } from "./app";
import { ago, sentence } from "./format";
import { type Field, Form } from "./form";
import { useMeta } from "./records";
import { Panel } from "./shell";
import { Button, Loading, Markdown } from "./ui";

/** A request the assistant prepared. The person checks it, changes it and sends it. Nothing is sent before that. */
function Draft({ d }: { d: Row }) {
  const meta = useMeta(d.resource), [done, setDone] = useState(""), [open, setOpen] = useState(false), nav = useNavigate();
  if (done) return <div className="note good-n">{done}</div>;
  if (!meta.data) return <Loading rows={2} />;
  const fields = meta.data.fields.filter((f: Field) => !f.readonly && !f.computed && !f.staff && f.name !== meta.data!.emp_field && f.name !== "id" && f.name !== "status" && (f.required || f.name in d.values || open));
  return <div className="card stack"><strong>{d.title ?? `New ${meta.data.label.toLowerCase()}`}</strong><p className="small soft">Check this and change anything that is wrong. It is sent only when you press the button.</p><Form fields={fields} initial={d.values} submit={meta.data.workflow ? "Send for approval" : "Send"} onSubmit={async (v) => { const r = await api(`r/${d.resource}/`, v); setDone(`Sent. ${r._label ?? ""}`); return { detail: "Sent." }; }} />{!open && <Button size="sm" kind="plain" onClick={() => setOpen(true)}>Show all fields</Button>}<Button size="sm" kind="plain" onClick={() => nav(`/r/${d.resource}`)}>Open the full screen</Button></div>;
}
export function Assistant({ close, screen }: { close: () => void; screen: string }) {
  const { me } = useApp(), [id, setId] = useState<number | null>(null), [list, setList] = useState<Row[]>([]), [text, setText] = useState(""), [older, setOlder] = useState(false), { run, busy } = useRun(), end = useRef<HTMLDivElement>(null);
  const past = useGet<Row[]>(older ? "ai/chat/" : null), quick = ({ ta: ["என் விடுப்பு இருப்பு எவ்வளவு?", "அடுத்த விடுமுறை எப்போது?"], hi: ["मेरी कितनी छुट्टी बची है?", "अगली छुट्टी कब है?"] } as Row)[me.language] ?? ["How much leave do I have?", "When is the next holiday?", "What is the notice period?"];
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [list, busy]);
  const ask = (q: string) => { if (!q.trim() || busy) return; setList((l) => [...l, { role: "user", text: q }]); setText(""); void run(() => api("ai/chat/", { text: q, conversation: id ?? undefined, screen }), { ok: null, quiet: true, onError: (e) => setList((l) => [...l, { role: "assistant", text: e.message }]) }).then((r) => { if (r) { setId(r.conversation); setList((l) => [...l, r.message]); } }); };
  return <Panel title="Ask" onClose={close} footer={<form className="row" onSubmit={(e: FormEvent) => { e.preventDefault(); ask(text); }}><label className="vh" htmlFor="ask">Your question</label><input id="ask" className="in grow" value={text} maxLength={4000} placeholder="Ask in English, தமிழ் or हिन्दी" onChange={(e) => setText(e.target.value)} /><Button type="submit" kind="main" busy={busy}>Ask</Button></form>}>
    {!list.length && <><p>Ask about your leave, attendance, pay or company policies. You can also say “apply for leave tomorrow”, and check the request before it is sent.</p><div className="chips">{quick.map((q: string) => <button className="chip" key={q} onClick={() => ask(q)}>{q}</button>)}</div><div><Button size="sm" kind="plain" onClick={() => setOlder(!older)}>Earlier conversations</Button></div>{older && <ul className="list">{(past.data ?? []).map((c) => <li key={c.id}><button className="btn plain sm" onClick={() => void run(() => api(`ai/chat/${c.id}/`), { ok: null, quiet: true }).then((r) => { if (r) { setId(r.id); setList(r.messages); } })}>{c.title}</button><span className="soft small">{ago(c.at)}</span></li>)}{past.data?.length === 0 && <li className="soft">None yet.</li>}</ul>}</>}
    {list.map((m, i) => <div key={i} className={`msg stack s ${m.role === "user" ? "me" : ""}`}>{m.role === "user" ? m.text : <Markdown text={m.text} />}{m.filters?.length > 0 && <div className="small soft">Filters used: {m.filters.map((f: any) => typeof f === "string" ? f : `${f.label ?? sentence(f.field ?? "")}`).join("; ")}</div>}{m.cites?.length > 0 && <div className="small">From: {m.cites.map((c: Row, k: number) => <span key={k}>{k > 0 && ", "}<Link to={c.url} onClick={close}>{c.title}{c.section ? `, ${c.section}` : ""}</Link></span>)}</div>}{m.drafts?.map((d: Row, k: number) => <Draft key={k} d={d} />)}{m.note && <div className="small soft">{m.note}</div>}</div>)}
    {busy && <div className="msg soft" role="status">Looking…</div>}{list.length > 1 && <div className="row"><Button size="sm" kind="plain" onClick={() => { setList([]); setId(null); }}>New conversation</Button>{me.employee && <Button size="sm" kind="plain" busy={busy} onClick={() => { const q = list.filter((m) => m.role === "user").map((m) => m.text); setList((l) => [...l, { role: "assistant", text: "Here is a request to HR with your questions. Check it and send it.", drafts: [{ resource: "tickets", title: "Ask HR", values: { subject: q[0].slice(0, 120), description: q.join("\n") } }] }]); }}>Hand over to HR</Button>}</div>}<div ref={end} /></Panel>;
}
