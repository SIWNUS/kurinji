import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Row, useGet, useRun } from "./api";
import { useApp } from "./app";
import { Picker } from "./form";
import { clock } from "./format";
import { newId } from "./offline";
import { Button, Card, Empty, Head } from "./ui";

/* Punches wait in IndexedDB, because their photos do not fit in local storage. */
const open = () => new Promise<IDBDatabase>((ok, no) => { const r = indexedDB.open("shared-phone", 1); r.onupgradeneeded = () => r.result.createObjectStore("punches", { keyPath: "id" }); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
const store = async <T,>(mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<T>) => { const db = await open(); try { return await new Promise<T>((ok, no) => { const r = f(db.transaction("punches", mode).objectStore("punches")); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); }); } finally { db.close(); } };
const KEY = "shared-phone", saved = (): Row | null => { try { return JSON.parse(localStorage.getItem(KEY) ?? "null"); } catch { return null; } };
class Refused extends Error { constructor(m: string, public status: number) { super(m); } }
async function call(path: string, token: string, body?: Row) {
  let r: Response;
  try { r = await fetch(`/api/kiosk/${path}/`, { method: body ? "POST" : "GET", credentials: "omit", headers: { "X-Kiosk-Token": token, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body && JSON.stringify(body) }); } catch { throw new Refused("No connection", 0); }
  const d = await r.json().catch(() => ({ detail: "The server did not answer properly. Try again." }));
  if (!r.ok) throw new Refused(d.detail ?? "This did not work. Try again.", r.status);
  return d;
}

export function KioskSetup() {
  const { can, me } = useApp(), sites = useGet("r/sites/?page_size=2"), [site, setSite] = useState<number | null>(me.employee?.site_id ?? null), [name, setName] = useState(""), { run, busy } = useRun(), one = sites.data?.count === 1 ? sites.data.results[0] : null;
  useEffect(() => { if (one) setSite(one.id); }, [one]);
  if (!can("kiosk-devices", "update") && !can("kiosk-devices", "create")) return <Empty title="A site supervisor or HR sets up the shared phone" />;
  return <><Head title="Set up this phone for a site" about="After this, workers use it to punch in and out by face, or by code and photo. The phone can do nothing else." /><Card><div className="field"><label htmlFor="ks">Site</label>{one ? <strong id="ks">{one.name}</strong> : <Picker id="ks" target="sites" value={site} onChange={(v) => setSite(v)} />}</div><div className="field"><label htmlFor="kn">Name of the phone</label><input id="kn" className="in" placeholder="Gate 1 phone" value={name} onChange={(e) => setName(e.target.value)} /></div><div className="note">You will be signed out of your own account on this phone, so that workers cannot open it.</div><div><Button kind="main" icon="phone" disabled={!site} busy={busy} onClick={() => void run(async () => { const r = await api("kiosk-setup/", { site, name }); localStorage.setItem(KEY, JSON.stringify(r)); await api("auth/logout/", {}); sessionStorage.clear(); location.href = "/kiosk"; }, { ok: null, quiet: true })}>Start the shared phone</Button></div></Card></>;
}

export function useCamera(on: boolean) {
  const video = useRef<HTMLVideoElement>(null), [error, setError] = useState("");
  useEffect(() => {
    if (!on) return;
    let stream: MediaStream | undefined, live = true;
    if (!navigator.mediaDevices) { setError("The camera needs a secure address (https)."); return; }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } } }).then((s) => { if (!live) { s.getTracks().forEach((t) => t.stop()); return; } stream = s; if (video.current) { video.current.srcObject = s; void video.current.play().catch(() => undefined); } setError(""); }, () => setError("Allow the camera for this site in the browser settings, then open this page again."));
    return () => { live = false; stream?.getTracks().forEach((t) => t.stop()); };
  }, [on]);
  const shot = useCallback((quality = 0.85) => { const v = video.current; if (!v?.videoWidth) return null; const c = document.createElement("canvas"); c.width = 640; c.height = Math.round((640 * v.videoHeight) / v.videoWidth); c.getContext("2d")!.drawImage(v, 0, 0, c.width, c.height); return c.toDataURL("image/jpeg", quality); }, []);
  return { video, error, shot };
}

export function Kiosk() {
  const phone = saved()!, [state, setState] = useState<Row | null>(null), [mode, setMode] = useState<"punch" | "enrol">("punch"), [code, setCode] = useState(""), [byCode, setByCode] = useState(false), [said, setSaid] = useState<[string, string] | null>(null), [left, setLeft] = useState(0), [busy, setBusy] = useState(false), [lost, setLost] = useState(""), [now, setNow] = useState(new Date()), [agreed, setAgreed] = useState(false), [ask, setAsk] = useState<"left" | "right" | null>(null), cam = useCamera(!lost), timer = useRef(0), sending = useRef(false);
  const say = (tone: string, text: string) => { setSaid([tone, text]); clearTimeout(timer.current); timer.current = window.setTimeout(() => setSaid(null), 6000); };
  const count = useCallback(async () => setLeft(await store("readonly", (s) => s.count())), []);
  const refresh = useCallback(async () => { try { setState(await call("state", phone.token)); } catch (e) { if ((e as Refused).status === 401) setLost((e as Error).message); } }, [phone.token]);
  const sync = useCallback(async () => {
    if (sending.current) return; sending.current = true;
    try { for (;;) { const l = await store<Row[]>("readonly", (s) => s.getAll(null, 4)); if (!l.length) break; const r = await call("punch", phone.token, { punches: l }); for (const x of r.results) if (x.id) await store("readwrite", (s) => s.delete(x.id)); if (!r.results.some((x: Row) => x.id)) break; } } catch (e) { if ((e as Refused).status === 401) setLost((e as Error).message); } finally { sending.current = false; void count(); }
  }, [phone.token, count]);
  useEffect(() => { void refresh(); void count(); void sync(); const a = setInterval(() => { setNow(new Date()); }, 10_000), b = setInterval(() => { void refresh(); void sync(); }, 60_000), on = () => { void refresh(); void sync(); }; window.addEventListener("online", on); return () => { clearInterval(a); clearInterval(b); window.removeEventListener("online", on); }; }, [refresh, count, sync]);
  // The side is chosen at random, so a recording prepared beforehand is wrong half of the time.
  const turn = async () => {
    const side = crypto.getRandomValues(new Uint8Array(1))[0]! % 2 ? "left" as const : "right" as const, frames: string[] = [], wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
    setSaid(null); setAsk(side); await wait(600);
    for (let i = 0; i < 8; i++) { const x = cam.shot(0.75); if (x) frames.push(x); await wait(350); }
    setAsk(null); return { turn: side, frames };
  };
  const punch = async (direction: string) => {
    const image = cam.shot(); if (!image) return say("no", "The camera is not ready yet."); if (byCode && !code.trim()) return say("no", "Type your worker code.");
    setBusy(true); let item: Row = { id: newId(), at: new Date().toISOString(), direction, code: byCode ? code.trim() : "", image };
    if (!byCode && state?.turn !== false) item = { ...item, ...await turn() };
    try { let r = (await call("punch", phone.token, { punches: [{ ...item, can_retry: true }] })).results[0]; if (r.result === "again") { const next = cam.shot(); item = { ...item, image: next ?? image, ...await turn() }; r = (await call("punch", phone.token, { punches: [item] })).results[0]; } if (r.result === "recorded") say("ok", `${r.name}, ${direction === "in" ? "you are in" : "you are out"} at ${clock(r.at)}`); else if (r.result === "review") say("no", byCode || /turn|photograph/.test(r.reason) ? "Saved. Your supervisor will confirm it." : "We are not sure who you are. Your supervisor will confirm it. You can also use your code."); else say("no", r.reason); void refresh(); }
    catch (e) { const s = (e as Refused).status; if (s === 401) setLost((e as Error).message); else if (s === 0 || s >= 500 || s === 429) { try { await store("readwrite", (x) => x.put(item)); say("ok", `Saved on this phone at ${clock(item.at)}. It will be sent later.`); void count(); } catch { say("no", "This phone is full. Tell your supervisor."); } } else say("no", (e as Error).message); }
    setBusy(false); setCode("");
  };
  const enrol = async () => { setBusy(true); const images: string[] = []; for (let i = 0; i < 2; i++) { const x = cam.shot(); if (x) images.push(x); await new Promise((r) => setTimeout(r, 500)); } const turned = state?.turn !== false ? await turn() : {}; try { const r = await call("enrol", phone.token, { code, images, consent: agreed, ...turned }); say("ok", r.detail); setMode("punch"); setCode(""); setAgreed(false); void refresh(); } catch (e) { say("no", (e as Refused).status === 0 ? "Registering a face needs a connection." : (e as Error).message); } setBusy(false); };
  const leave = async () => { if (left && !confirm(`${left} punches are not sent yet and would be lost. Sign out anyway?`)) return; if (!confirm("Sign this phone out of the site? A supervisor must set it up again.")) return; await call("sign-out", phone.token, {}).catch(() => undefined); localStorage.removeItem(KEY); await store("readwrite", (s) => s.clear() as any); location.href = "/"; };
  if (lost) return <div className="kiosk"><div className="stage" style={{ alignContent: "center" }}><div className="said no">{lost}</div><Button onClick={() => { localStorage.removeItem(KEY); location.href = "/kiosk"; }}>Sign in as supervisor</Button>{left > 0 && <p>{left} punches are still on this phone. Set it up again for the same site to send them.</p>}</div></div>;
  return <div className="kiosk"><header><div><strong>{state?.site ?? phone.site}</strong><div className="small">{state ? `${state.seen_today} of ${state.workers} seen today` : "No connection. Punches are saved here."}</div></div><div style={{ textAlign: "right" }}><strong style={{ fontSize: "1.6rem" }}>{clock(now.toISOString())}</strong>{left > 0 && <div className="small">{left} to send</div>}</div></header>
    <main className="stage"><div className="face"><video ref={cam.video} playsInline muted aria-label="Camera" />{ask && <div className={`ask ${ask}`} role="alert"><b aria-hidden="true">{ask === "left" ? "←" : "→"}</b><span>Turn your head a little to your {ask}</span></div>}</div>{cam.error && <div className="said no" role="alert">{cam.error}</div>}<div aria-live="assertive">{said && <div className={`said ${said[0]}`}>{said[1]}</div>}</div>
      {mode === "punch" ? <>{byCode && <input className="in" aria-label="Worker code" placeholder="Worker code" autoCapitalize="characters" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} />}<div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}><Button kind="main" size="big" busy={busy} onClick={() => void punch("in")}>In</Button><Button size="big" busy={busy} onClick={() => void punch("out")}>Out</Button></div><Button onClick={() => { setByCode(!byCode); setCode(""); }}>{byCode ? "Use my face" : "Use my code and a photo"}</Button></>
        : <><p>{state?.consent}</p><input className="in" aria-label="Worker code" placeholder="Worker code" autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} /><label className="tick"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />The worker has heard this and agrees</label><Button kind="main" size="big" busy={busy} disabled={!agreed || !code.trim()} onClick={() => void enrol()}>Take pictures</Button><p className="small">Look at the camera. Then turn the head a little to the side the phone shows.</p></>}
      <div className="row between"><Button size="sm" onClick={() => { setMode(mode === "punch" ? "enrol" : "punch"); setCode(""); }}>{mode === "punch" ? "Register a face" : "Back to punching"}</Button><Button size="sm" onClick={() => void leave()}>Sign out phone</Button></div></main></div>;
}
export const isKiosk = () => !!saved()?.token;
