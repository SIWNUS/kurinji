import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { Link, Route, Routes, useLocation, useSearchParams } from "react-router";
import { api, type Row, useRun } from "./api";
import { Button, Toasts } from "./ui";
import { DemoStart } from "./demo";
import { Hills } from "./hills";
import { Mark } from "./icons";

function Gate({ title, children }: { title: string; children: ReactNode }) {
  useEffect(() => { document.title = `${title} – Kurinji`; }, [title]);
  return <div className="gate"><div className="art"><Hills /><div className="row" style={{ position: "relative", font: "600 1.5rem/1 var(--head)" }}><Mark size={38} />Kurinji</div><h1 style={{ marginTop: "clamp(4px, 5vh, 48px)" }}>People, time and pay for every site</h1><span className="not-phone" style={{ flex: 1 }} /></div><main>{children}</main><Toasts /></div>;
}
const Text = ({ label, name, type = "text", auto, hint, ...r }: { label: string; name: string; type?: string; auto?: string; hint?: string; inputMode?: "numeric"; autoFocus?: boolean }) => <div className="field"><label htmlFor={name}>{label}</label><input className="in" id={name} name={name} type={type} autoComplete={auto} required {...r} />{hint && <small>{hint}</small>}</div>;
const values = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); return Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>; };

function SignIn({ sso, again }: { sso: boolean; again: () => void }) {
  const [step, setStep] = useState<"name" | "code">("name"), [error, setError] = useState(""), [url] = useSearchParams(), { run, busy } = useRun();
  const why = ({ expired: "That sign-in took too long. Try again.", sso: "The company sign-in did not work. Try again, or use your password.", unknown: "Your company account is not linked to a user here. Ask your administrator to add your email address." } as Row)[url.get("error") ?? ""];
  const send = (path: string, body: Row) => void run(() => api(path, body), { ok: null, quiet: true, onError: (e) => setError(e.message) }).then((r) => { if (r?.mfa) { setStep("code"); setError(""); } else if (r?.signed_in) again(); });
  return <Gate title="Sign in">{step === "name" ? <form onSubmit={(e) => send("auth/login/", values(e))}><h1>Sign in</h1>{(error || why) && <div className="note bad-n" role="alert">{error || why}</div>}<Text label="Email or worker code" name="username" auto="username" autoFocus /><Text label="Password" name="password" type="password" auto="current-password" /><Button type="submit" kind="main" busy={busy}>Sign in</Button>{sso && <a className="btn" href="/api/auth/oidc/start/">Sign in with your company account</a>}<div className="row between"><Link to="/forgot">Forgot password</Link><Link to="/candidate-link">I applied for a job</Link></div><p className="soft small"><a href="/careers">See open positions</a></p></form>
    : <form onSubmit={(e) => send("auth/mfa/", values(e))}><h1>Enter your code</h1><p className="soft">Open your authenticator app and type the six-digit code for Kurinji.</p>{error && <div className="note bad-n" role="alert">{error}</div>}<Text label="Code" name="code" auto="one-time-code" inputMode="numeric" autoFocus /><Button type="submit" kind="main" busy={busy}>Sign in</Button><Button kind="plain" onClick={() => { setStep("name"); setError(""); }}>Use another account</Button></form>}</Gate>;
}
/** Shown once, before anyone has an account. */
function First({ loading }: { loading: boolean }) {
  const [kind, setKind] = useState<"" | "own" | "demo">(""), [made, setMade] = useState<Row | null>(null), [error, setError] = useState(""), [wait, setWait] = useState(loading), { run, busy } = useRun();
  useEffect(() => { if (!wait) return; const t = setInterval(() => void api("auth/state/").then((s) => { if (!s.loading) setWait(false); }, () => undefined), 3000); return () => clearInterval(t); }, [wait]);
  const send = (body: Row) => void run(() => api("auth/first/", body), { ok: null, quiet: true, onError: (e) => setError(e.message) }).then((r) => { if (r?.signed_in) location.replace("/"); else if (r) { setMade(r); setError(""); setWait(true); } });
  const code = <Text label="Setup code" name="code" auto="off" hint="It is in the log of the server. With Docker, run: docker compose logs setup" />, bad = error && <div className="note bad-n" role="alert">{error}</div>;
  if (made || wait) return <Gate title="Demo data"><div className="box"><h1>{wait ? "Loading the demo data" : "The demo data is ready"}</h1>{wait && <p className="soft" role="status">An invented company group with a year of records is being created. This takes about two minutes.</p>}{made && <><p>Every demo account has this password. Write it down, it is shown only once.</p><p><strong style={{ fontSize: "1.3rem", userSelect: "all" }}>{made.password}</strong></p><ul className="list">{made.accounts.map((a: Row) => <li key={a.username}><strong>{a.username}</strong><span className="soft">{a.role}</span></li>)}</ul></>}{!wait && <a className="btn main-btn" href="/">Sign in</a>}</div></Gate>;
  if (kind === "own") return <Gate title="First account"><form onSubmit={(e) => send(values(e))}><h1>Create the first account</h1><p className="soft">You will be HR head and system administrator. You can create other accounts and hand over a role later.</p>{bad}{code}<Text label="Your name" name="name" auto="name" /><Text label="Email" name="email" type="email" auto="email" /><Text label="Password" name="password" type="password" auto="new-password" hint="At least 10 characters. A few unrelated words work well." /><Button type="submit" kind="main" busy={busy}>Create the account</Button><Button kind="plain" onClick={() => { setKind(""); setError(""); }}>Back</Button></form></Gate>;
  if (kind === "demo") return <Gate title="Demo data"><form onSubmit={(e) => send({ ...values(e), demo: true })}><h1>Load demo data</h1><p className="soft">Three invented companies, 300 people and a year of attendance and pay. Use this only on a test installation: to start with real records you need an empty database.</p>{bad}{code}<Button type="submit" kind="main" busy={busy}>Load the demo data</Button><Button kind="plain" onClick={() => { setKind(""); setError(""); }}>Back</Button></form></Gate>;
  return <Gate title="Welcome"><div className="box"><h1>Welcome to Kurinji</h1><p className="soft">Nobody has an account here yet. How do you want to start?</p><Button kind="main" size="big" onClick={() => setKind("own")}>Set up my company</Button><Button size="big" onClick={() => setKind("demo")}>Look around with demo data</Button></div></Gate>;
}
function Ask({ title, about, label, name, path, button }: { title: string; about: string; label: string; name: string; path: string; button: string }) {
  const [said, set] = useState<[boolean, string] | null>(null), { run, busy } = useRun();
  return <Gate title={title}><form onSubmit={(e) => void run(() => api(path, values(e)), { ok: null, quiet: true, onError: (x) => set([false, x.message]) }).then((r) => r && set([true, r.detail]))}><h1>{title}</h1><p className="soft">{about}</p>{said && <div className={`note ${said[0] ? "good-n" : "bad-n"}`} role="alert">{said[1]}</div>}<Text label={label} name={name} auto="username" /><Button type="submit" kind="main" busy={busy}>{button}</Button><Link to="/login">Back to sign in</Link></form></Gate>;
}
function Reset() {
  const [url] = useSearchParams(), [error, setError] = useState(""), [done, setDone] = useState(""), { run, busy } = useRun();
  return <Gate title="Choose a password"><form onSubmit={(e) => { const v = values(e); if (v.new !== v.again) { setError("The two passwords are different. Type them again."); return; } void run(() => api("auth/reset/", { token: url.get("token"), new: v.new }), { ok: null, quiet: true, onError: (x) => setError(x.message) }).then((r) => r && setDone(r.detail)); }}><h1>Choose a password</h1>{error && !done && <div className="note bad-n" role="alert">{error}</div>}{done ? <><div className="note good-n">{done}</div><Link className="btn main-btn" to="/login">Sign in</Link></> : <><Text label="New password" name="new" type="password" auto="new-password" hint="At least 10 characters. A few unrelated words work well." /><Text label="Type it again" name="again" type="password" auto="new-password" /><Button type="submit" kind="main" busy={busy}>Set password</Button></>}</form></Gate>;
}
function Candidate() {
  const [url] = useSearchParams(), token = url.get("token"), [error, setError] = useState(""), { run, busy } = useRun();
  if (!token) return <Ask title="See your application" about="Type the email address you applied with. We will send a link that opens your application." label="Email address" name="email" path="auth/candidate-link/again/" button="Send me a link" />;
  return <Gate title="Your application"><div className="box"><h1>Open your application</h1><p className="soft">This link is only for you. Do not share it.</p>{error && <div className="note bad-n" role="alert">{error} <Link to="/candidate-link">Send a new link</Link></div>}<Button kind="main" busy={busy} onClick={() => void run(() => api("auth/candidate-link/", { token }), { ok: null, quiet: true, onError: (e) => setError(e.message) }).then((r) => { if (r) { location.replace("/"); } })}>Open my application</Button></div></Gate>;
}
/** After a temporary password was given, nothing else opens until it is changed. */
export function NewPassword({ done }: { done: () => void }) {
  const [error, setError] = useState(""), { run, busy } = useRun();
  return <Gate title="Change your password"><form onSubmit={(e) => { const v = values(e); if (v.new !== v.again) { setError("The two passwords are different. Type them again."); return; } void run(() => api("auth/password/", { old: v.old, new: v.new }), { quiet: true, onError: (x) => setError(x.message) }).then((r) => r && done()); }}><h1>Choose your own password</h1><p className="soft">The one you were given works only once.</p>{error && <div className="note bad-n" role="alert">{error}</div>}<Text label="Password you were given" name="old" type="password" auto="current-password" /><Text label="New password" name="new" type="password" auto="new-password" hint="At least 10 characters. A few unrelated words work well." /><Text label="Type it again" name="again" type="password" auto="new-password" /><Button type="submit" kind="main" busy={busy}>Save password</Button></form></Gate>;
}
export function AuthRoutes({ sso, again, fresh, loading, demo }: { sso: boolean; again: () => void; fresh: boolean; loading: boolean; demo: boolean }) {
  const at = useLocation(), [start] = useState(fresh || loading); // stays until the page is opened again, so the demo password is not lost
  const [typed, setTyped] = useState(false);
  if (start) return <First loading={loading} />;
  return <Routes key={at.pathname}><Route path="/forgot" element={<Ask title="Forgot password" about="Type your email or worker code. If your account has an email address, we will send a link to it." label="Email or worker code" name="username" path="auth/forgot/" button="Send me a link" />} /><Route path="/reset" element={<Reset />} /><Route path="/candidate-link" element={<Candidate />} /><Route path="*" element={demo && !typed ? <Gate title="Demo"><DemoStart typed={() => setTyped(true)} /></Gate> : <SignIn sso={sso} again={again} />} /></Routes>;
}
