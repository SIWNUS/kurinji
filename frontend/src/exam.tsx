import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { api, type ApiError, type Row, useGet, useRun } from "./api";
import { useApp } from "./app";
import { day, plural, when } from "./format";
import { useCamera } from "./kiosk";
import { RecordPage } from "./records";
import { toast } from "./toast";
import { Button, Card, Confirm, Dialog, Empty, Head, LinkButton, Meter, Show, Tag } from "./ui";

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.max(0, s % 60)).padStart(2, "0")}`;

/** The candidate's exam. The clock and the marking are the server's; this page only shows them. */
export function ExamPage() {
  const { id } = useParams(), q = useGet(`exam/${id}/`), [live, setLive] = useState<Row | null>(null), d = live ?? q.data;
  if (!d) return <Show q={q}>{() => null}</Show>;
  if (d.status === "started") return <Sitting d={d} id={id!} done={setLive} />;
  if (d.status === "invited") return <Before d={d} id={id!} begin={setLive} />;
  return <Empty title={d.status === "finished" ? "Your exam is handed in" : "This exam is closed"} action={<LinkButton to="/" kind="main">Back to my application</LinkButton>}>{d.status === "finished" ? "Thank you. The recruiter will tell you about the next step by email." : "The time to take it is over. Please contact the recruiter."}</Empty>;
}

function Before({ d, id, begin }: { d: Row; id: string; begin: (r: Row) => void }) {
  const [agreed, setAgreed] = useState(false), cam = useCamera(d.camera), { run, busy } = useRun();
  const go = () => { void document.documentElement.requestFullscreen?.().catch(() => undefined); void run(() => api(`exam/${id}/`, { do: "start", agreed, picture: d.camera ? cam.shot(0.8)?.split(",")[1] : undefined }), { quiet: true }).then((r) => { if (r) begin(r); else if (document.fullscreenElement) void document.exitFullscreen(); }); };
  return <><Head title={`Online exam: ${d.title}`} about={`${d.company}. Open until ${when(d.open_until)}.`} />
    <div className="split"><div className="stack l"><Card title="Before you start"><ol className="steps"><li>{plural(d.count, "question")}, {d.minutes} minutes. The clock keeps running, also if you close the page.</li><li>One answer is right. You can go back and change an answer until you hand in.</li><li>Sit alone, in good light, with nothing else open. Leaving the page or the full screen is noted.</li>{d.camera && <li>The camera takes a picture every 20 seconds. Software counts the people in it and compares the face with the first picture.</li>}</ol></Card>
      {d.camera && <div className="note stack s"><p>The pictures are used only to check this exam. Only the people who hire can see them, and they are deleted after about a month. Signs are always judged by a person, never by the software.</p><label className="tick"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} /><span>I agree to the camera during this exam</span></label><p className="small">If you cannot use a camera or need more time, do not start. Tell the recruiter first.</p></div>}
      <div><Button kind="main" size="big" busy={busy} disabled={d.camera && (!agreed || !!cam.error)} onClick={go}>Start the exam</Button></div></div>
      {d.camera && <div className="stack s"><video className="exam-cam" ref={cam.video} playsInline muted aria-label="Your camera" />{cam.error ? <div className="note bad-n" role="alert">{cam.error}</div> : <p className="small soft">You should see your whole face here.</p>}</div>}</div></>;
}

function Sitting({ d, id, done }: { d: Row; id: string; done: (r: Row) => void }) {
  const [at, setAt] = useState(0), [mine, setMine] = useState<Record<string, number>>(d.answers), [ask, setAsk] = useState(false), [note, setNote] = useState(""), end = useRef(Date.now() + d.left * 1000), [left, setLeft] = useState<number>(d.left), cam = useCamera(d.camera), { run, busy } = useRun(), over = useRef(false), shot = cam.shot;
  const post = useCallback((b: Row) => api(`exam/${id}/`, b), [id]);
  const closed = useCallback(async () => { if (over.current) return; over.current = true; const r = await api(`exam/${id}/`).catch(() => null); if (document.fullscreenElement) void document.exitFullscreen(); if (r && r.status !== "started") done(r); else over.current = false; }, [id, done]);
  const finish = useCallback(async () => { const r = await run(() => post({ do: "finish" })); if (r) { over.current = true; if (document.fullscreenElement) void document.exitFullscreen(); done(r); } }, [run, post, done]);
  const sign = useCallback((s: string, text: string) => { setNote(text); void post({ do: "watch", sign: s }).catch((e: ApiError) => { if (e.status === 409) void closed(); }); }, [post, closed]);
  useEffect(() => { const t = setInterval(() => { const s = Math.round((end.current - Date.now()) / 1000); setLeft(Math.max(0, s)); if (s <= 0 && !over.current) { clearInterval(t); void finish(); } }, 1000); return () => clearInterval(t); }, [finish]);
  useEffect(() => { if (!d.camera) return; const send = () => { const p = shot(0.7); if (p) void post({ do: "watch", picture: p.split(",")[1] }).catch((e: ApiError) => { if (e.status === 409) void closed(); }); }, t = setInterval(send, 20_000); return () => clearInterval(t); }, [d.camera, shot, post, closed]);
  useEffect(() => {
    const hide = () => { if (document.hidden) sign("left_page", "You left the exam. This was noted."); }, full = () => { if (!document.fullscreenElement && !over.current) sign("left_full", "You left the full screen. This was noted."); }, copy = (e: Event) => { e.preventDefault(); sign("copied", "Copying is switched off. This was noted."); };
    document.addEventListener("visibilitychange", hide); document.addEventListener("fullscreenchange", full); document.addEventListener("copy", copy); document.addEventListener("paste", copy);
    return () => { document.removeEventListener("visibilitychange", hide); document.removeEventListener("fullscreenchange", full); document.removeEventListener("copy", copy); document.removeEventListener("paste", copy); };
  }, [sign]);
  const pick = async (choice: number) => {
    const before = mine[at], number = at; setMine((m) => ({ ...m, [number]: choice }));
    try { await post({ do: "answer", number, choice }); } catch (e) { setMine((m) => { const n = { ...m }; if (before === undefined) delete n[number]; else n[number] = before; return n; }); if ((e as ApiError).status === 409) void closed(); else toast(`This answer was not saved. ${(e as ApiError).message}`, "bad"); }
  };
  const item = d.questions[at], total = d.questions.length, given = Object.keys(mine).length;
  return <div className="exam"><header className="exam-top"><div><strong>{d.title}</strong><div className="small soft">Question {at + 1} of {total}, {given} answered</div></div><b className={left < 60 ? "exam-clock late" : "exam-clock"} role="timer" aria-label="Time left">{mmss(left)}</b></header>
    {note && <div className="note warn-n row between" role="alert"><span>{note}</span>{document.fullscreenEnabled && !document.fullscreenElement && <Button size="sm" onClick={() => { void document.documentElement.requestFullscreen(); setNote(""); }}>Back to full screen</Button>}</div>}
    {cam.error && <div className="note bad-n" role="alert">{cam.error}</div>}
    <div className="exam-body"><fieldset className="exam-q"><legend>{item.text}</legend>{item.options.map((o: string, i: number) => <label key={o} className={mine[at] === i ? "exam-a on" : "exam-a"}><input type="radio" name={`q${at}`} checked={mine[at] === i} onChange={() => void pick(i)} /><span>{o}</span></label>)}</fieldset>
      <aside className="stack">{d.camera && <video className="exam-cam small-cam" ref={cam.video} playsInline muted aria-label="Your camera" />}<nav className="exam-nav" aria-label="Questions">{d.questions.map((_: Row, i: number) => <button key={i} type="button" className={mine[i] !== undefined ? "done" : ""} aria-current={i === at ? "step" : undefined} aria-label={`Question ${i + 1}${mine[i] !== undefined ? ", answered" : ""}`} onClick={() => setAt(i)}>{i + 1}</button>)}</nav></aside></div>
    <footer className="row between"><Button disabled={!at} onClick={() => setAt(at - 1)}>Back</Button>{at < total - 1 ? <div className="row"><Button kind="plain" onClick={() => setAsk(true)}>Hand in</Button><Button kind="main" onClick={() => setAt(at + 1)}>Next question</Button></div> : <Button kind="main" onClick={() => setAsk(true)}>Hand in</Button>}</footer>
    {ask && <Confirm title="Hand in the exam?" yes="Hand in" busy={busy} onClose={() => setAsk(false)} onYes={() => void finish()}><p>{given < total ? `${plural(total - given, "question")} without an answer. ` : "Every question is answered. "}You cannot change anything after this.</p></Confirm>}</div>;
}

const SAY: Record<string, [string, string]> = { passed: ["good", "Passed"], failed: ["bad", "Not passed"], planned: ["info", "Planned"], review: ["warn", "Look at the signs"], open: ["", "To arrange"], later: ["", "Later"] };

/** The four rounds of one application and the next thing to do. */
export function Rounds({ app }: { app: Row }) {
  const q = useGet(`applications/${app.id}/rounds/`), { can } = useApp(), [look, setLook] = useState<Row | null>(null), over = ["hired", "rejected", "withdrawn"].includes(app.stage), may = can("applications", "process") && !over;
  return <Show q={q}>{(d) => <Card title="Rounds before an offer">{d.paused_until && <div className="note warn-n">Cannot apply for any job until {day(d.paused_until)}. <Link to={`/r/paused-candidates?candidate=${app.candidate}`}>See why</Link></div>}
    <ol className="rounds">{d.rounds.map((r: Row) => { const i = r.interview, x = r.exam; return <li key={r.key} className={r.state}><div className="grow stack s"><div className="row"><strong>{r.label}</strong><Tag tone={SAY[r.state][0]}>{SAY[r.state][1]}</Tag></div>
      {x && <span className="small">{x.status === "finished" ? `${x.score}% (needs ${x.limit}%), ${plural(x.signs.filter((s: Row) => s.kind !== "start").length, "sign")} noted` : `${x.status_label}, open until ${when(x.open_until)}`}</span>}
      {i && <span className="small"><Link to={`/r/interviews/${i.id}`}>{when(i.at)}, {i.mode.toLowerCase()}</Link>{i.panel ? `, ${i.scored} of ${i.panel} scorecards` : ""}{i.note && `. ${i.note}`}</span>}
      {r.key === "exam" && r.state === "open" && !d.exam_ready && may && <span className="small soft">There is no approved exam for this job. <Link to="/r/exams">Write one</Link></span>}</div>
      {x?.status === "finished" && <Button size="sm" onClick={() => setLook(x)}>See the exam</Button>}{r.key !== "exam" && r.state === "open" && may && <LinkButton size="sm" kind="main" to={`/r/interviews?new=1&application=${app.id}&round=${r.key}&mode=${r.key === "onsite" ? "in_person" : "video"}`}>Arrange it</LinkButton>}</li>; })}</ol>
    {look && <Sheet x={look} onClose={() => setLook(null)} />}</Card>}</Show>;
}

function Sheet({ x, onClose }: { x: Row; onClose: () => void }) {
  const { run, busy } = useRun(), [note, setNote] = useState(""), decide = (what: string) => void run(() => api(`r/exam-sittings/${x.id}/do/${what}/`, { note })).then((r) => r && onClose());
  return <Dialog wide title={`${x.title}: ${x.score}%`} onClose={onClose}><div className="stack l"><div className="cols">{x.topics.map((t: Row) => <div key={t.name} className="stack s"><div className="row between"><span>{t.name}</span><span>{t.right} of {t.of}</span></div><Meter label={t.name} value={(100 * t.right) / t.of} /></div>)}</div>
    <div className="stack s"><h3>During the exam</h3>{!x.signs.length ? <p className="soft">{x.camera ? "Nothing was noted." : "Taken without the camera. Nothing was noted."}</p> : <ul className="exam-signs">{x.signs.map((s: Row) => <li key={s.at + s.kind}>{s.picture && <a href={`/api/files/${s.picture}/`} target="_blank" rel="noreferrer"><img src={`/api/files/${s.picture}/`} alt={s.label} loading="lazy" /></a>}<strong>{s.label}</strong><span className="small soft">{when(s.at)}{s.times > 1 && `, ${s.times} times`}</span></li>)}</ul>}<p className="small soft">A sign can have a harmless reason. Look at the pictures before you decide.</p></div>
    {x.review === "to_review" ? <div className="stack s"><div className="field"><label htmlFor="exn">Your reason</label><textarea id="exn" className="in" rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></div><div className="row"><Button kind="main" busy={busy} disabled={!note.trim()} onClick={() => decide("accept")}>Accept the exam</Button><Button kind="danger" busy={busy} disabled={!note.trim()} onClick={() => decide("not-accept")}>Do not accept it</Button></div></div> : x.review_note && <p>{x.review_label}: {x.review_note}</p>}</div></Dialog>;
}

export function ExamRecord() {
  const { id } = useParams(), { run, busy } = useRun(), [ask, setAsk] = useState(false), [count, setCount] = useState("20"), [notes, setNotes] = useState("");
  return <RecordPage resource="exams" id={Number(id)}>{(r) => r._can?.update && r.status === "draft" ? <Card title="Questions" more={<Button size="sm" onClick={() => setAsk(true)}>Draft with AI</Button>}><p className="soft">{plural(r.questions, "question")} so far, {r.asked} are asked. Add them in the list below, import them from Excel, or let AI draft them. Candidates can be invited after you approve.</p>
    {ask && <Dialog title="Draft questions with AI" onClose={() => setAsk(false)}><div className="stack"><p>AI writes them from the job description of this role. Read each one and check the marked answer before you approve.</p><div className="field"><label htmlFor="qc">How many</label><input id="qc" className="in" inputMode="numeric" value={count} onChange={(e) => setCount(e.target.value)} /></div><div className="field"><label htmlFor="qn">What must be covered (optional)</label><textarea id="qn" className="in" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></div><div className="dlg-foot"><Button kind="main" busy={busy} onClick={() => void run(() => api("ai/draft-exam/", { exam: r.id, count: Number(count) || 20, notes })).then((x) => x && setAsk(false))}>Draft them</Button></div></div></Dialog>}</Card> : null}</RecordPage>;
}
