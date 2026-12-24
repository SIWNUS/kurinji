import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { api, type Row, useGet, useRun } from "./api";
import { Icon } from "./icons";
import { Avatar, Button, IconButton } from "./ui";

const AT = "demo-step";
const keep = (n: number | null) => n === null ? sessionStorage.removeItem(AT) : sessionStorage.setItem(AT, String(n));

/** Signs in as someone else and opens an address. The page is loaded again, so nothing of the last person stays. */
let leaving = false; // while the person changes, a late request can show the start screen for a moment
async function become(p: Row, url = "/") {
  leaving = true;
  await api("auth/demo/", { who: p.who }).catch((e) => { leaving = false; throw e; });
  sessionStorage.setItem("role", p.role);
  location.assign(url);
}

/** The first screen of a demo: choose a person, or follow the story. */
export function DemoStart({ typed }: { typed: () => void }) {
  const q = useGet("auth/demo/"), { run, busy } = useRun(), [late, setLate] = useState(false);
  useEffect(() => { if (!leaving) keep(null); const t = setTimeout(() => setLate(true), 1500); return () => clearTimeout(t); }, []);
  const go = (p: Row, step?: Row) => void run(() => { if (step) keep(0); return become(p, step?.url); }, { ok: null, quiet: true });
  const d = q.data, first = d?.steps[0];
  return <div className="box demo-start"><div className="stack s"><h1>See Kurinji at work</h1><p className="soft">Veldra Group, an invented company with three businesses and a year of records. Try anything: nobody here is real.</p></div>
    {q.error ? <div className="note bad-n" role="alert">{q.error.message}</div> : !d ? late && <p className="soft" role="status">Loading the demo.</p> : !d.people.length ? <div className="note warn-n">The demo data is not there yet. Wait two minutes and load this page again.</div> : <>
      {first && <Button kind="main" size="big" icon="play" busy={busy} onClick={() => go(d.people.find((p: Row) => p.who === first.who), first)}>Start the guided demo</Button>}
      <h2>Or look around as</h2><ul className="demo-people">{d.people.map((p: Row) => <li key={p.who}><button disabled={busy} onClick={() => go(p)}><Avatar name={p.name} /><span><strong>{p.title}</strong><small>{p.about}</small></span></button></li>)}</ul></>}
    <div className="row between small"><a href="/careers">See the careers site</a><button className="btn plain sm" onClick={typed}>Sign in with a password</button></div></div>;
}

/** The strip above every screen in a demo, and the card that tells the story. */
export function DemoBar() {
  const q = useGet("auth/demo/"), at = useLocation(), nav = useNavigate(), { run, busy } = useRun();
  const [step, setStep] = useState<number | null>(() => { const s = sessionStorage.getItem(AT); return s === null ? null : Number(s); }), [small, setSmall] = useState(false);
  const d = q.data, now: Row | undefined = step === null ? undefined : d?.steps[step], person = (who: string) => d?.people.find((p: Row) => p.who === who);
  const here = now && d?.me === now.who && at.pathname === now.url;
  // Marks the control the story talks about. It keeps looking, because a screen may load slowly or be drawn again.
  useEffect(() => {
    if (!here || !now?.control) return;
    let el: Element | null = null, moved = false;
    const look = () => {
      const e = document.querySelector(`#main [data-help="${CSS.escape(now.control)}"]`);
      if (e !== el) { el?.removeAttribute("data-demo"); el = e; el?.setAttribute("data-demo", ""); }
      if (el && !moved) { moved = true; const r = el.getBoundingClientRect(); if (r.top > innerHeight * 0.7) scrollTo({ top: r.top + scrollY - 140 }); }
    };
    look();
    const t = setInterval(look, 250);
    return () => { clearInterval(t); el?.removeAttribute("data-demo"); };
  }, [here, now]);
  if (!d) return <div className="demo-bar"><strong>Demo</strong></div>;
  const go = (n: number) => { const s = d.steps[n]; keep(n); setSmall(false); if (s.who === d.me) { setStep(n); nav(s.url); } else void run(() => become(person(s.who), s.url), { ok: null, quiet: true }); };
  const stop = () => { keep(null); setStep(null); };
  return <><div className="demo-bar"><strong>Demo</strong><span className="not-phone">Everyone here is invented.</span><span className="grow" /><label><span className="not-phone">You are </span><select className="in sm" aria-label="Demo person" value={d.me} disabled={busy} onChange={(e) => { const p = person(e.target.value); if (p) { stop(); void run(() => become(p), { ok: null, quiet: true }); } }}>{!d.me && <option value="">Someone else</option>}{d.people.map((p: Row) => <option key={p.who} value={p.who}>{p.title}, {p.name}</option>)}</select></label>{!now && <Button size="sm" icon="play" busy={busy} onClick={() => go(0)}>Guided demo</Button>}</div>
    {now && <aside className={`demo-card ${small ? "small" : ""}`} aria-label="Guided demo"><header><span className="soft small">{step! + 1} of {d.steps.length}, as {person(now.who)?.title}</span><span className="grow" /><Button size="sm" kind="plain" onClick={() => setSmall(!small)} aria-expanded={!small}>{small ? "Show" : "Hide"}</Button><IconButton icon="close" label="End the guided demo" onClick={stop} /></header>
      <h2>{now.title}</h2>{!small && <><p>{now.say}</p><p className="demo-do"><Icon name="right" size={18} /><span>{now.do}</span></p>{!here && <Button size="sm" busy={busy} onClick={() => go(step!)}>Go back to this screen</Button>}</>}
      <div className="row between"><Button size="sm" disabled={!step || busy} onClick={() => go(step! - 1)}>Back</Button>{step! + 1 < d.steps.length ? <Button size="sm" kind="main" busy={busy} onClick={() => go(step! + 1)}>Next</Button> : <Button size="sm" kind="main" onClick={stop}>Finish</Button>}</div></aside>}</>;
}
