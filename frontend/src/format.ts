const IST = "Asia/Kolkata";
export const money = (v: unknown, digits = 0) => v === null || v === undefined || v === "" ? "–" : isNaN(Number(v)) ? String(v) : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(v));
export const lakh = (v: number) => Math.abs(v) >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : Math.abs(v) >= 1e5 ? `₹${(v / 1e5).toFixed(2)} L` : money(v);
export const num = (v: unknown, digits = 2) => v === null || v === undefined || v === "" ? "–" : isNaN(Number(v)) ? String(v) : new Intl.NumberFormat("en-IN", { maximumFractionDigits: digits }).format(Number(v));
const asDate = (v: string) => new Date(v.length === 10 ? `${v}T00:00:00+05:30` : v);
const fmt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-IN", { timeZone: IST, ...o });
export const day = (v?: string | null, o: Intl.DateTimeFormatOptions = { day: "numeric", month: "short", year: "numeric" }) => v ? fmt(o).format(asDate(v)) : "–";
export const shortDay = (v?: string | null) => day(v, { day: "numeric", month: "short" });
export const weekday = (v: string) => day(v, { weekday: "short" });
export const month = (v?: string | null) => day(v, { month: "long", year: "numeric" });
export const time = (v?: string | null) => v ? fmt({ hour: "numeric", minute: "2-digit", hour12: true }).format(new Date(v)) : "–";
export const clock = (v?: string | null) => { if (!v) return "–"; const [h, m] = v.split(":").map(Number); return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`; };
export const when = (v?: string | null) => v ? `${shortDay(v)}, ${time(v)}` : "–";
export const hours = (m?: number | null) => m ? `${Math.floor(m / 60)} h ${String(Math.round(m % 60)).padStart(2, "0")} min` : "0 h";
/** Today's date in India, as YYYY-MM-DD, whatever the clock on this device says about zones. */
export const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: IST }).format(new Date());
export const addDays = (d: string, n: number) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); };
export const addMonths = (d: string, n: number) => { const x = new Date(`${d.slice(0, 7)}-01T12:00:00Z`); x.setUTCMonth(x.getUTCMonth() + n); return x.toISOString().slice(0, 10); };
/** Minutes after midnight in India. */
export const minuteOfDay = (v: string) => { const p = fmt({ hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(new Date(v)); const g = (t: string) => Number(p.find((x) => x.type === t)?.value ?? 0); return (g("hour") % 24) * 60 + g("minute"); };
export const taxYear = (d = today()) => { const [y, m] = d.split("-").map(Number); const a = m >= 4 ? y : y - 1; return `${a}-${String((a + 1) % 100).padStart(2, "0")}`; };
export const ago = (v: string) => { const s = (Date.now() - new Date(v).getTime()) / 1000; return s < 90 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : s < 86400 * 7 ? `${Math.round(s / 86400)} days ago` : day(v); };
export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
export const initials = (n: string) => n.split(/\s+/).filter(Boolean).slice(0, 2).map((x) => x[0]).join("").toUpperCase();
const SHORT = /\b(hr|pf|esi|pan|uan|tan|kpi|ai|ctc|lop|sla|url|lwf|tds|id)\b/gi;
export const sentence = (s: string) => { const t = s.replaceAll("_", " ").replaceAll("-", " "); return (t.charAt(0).toUpperCase() + t.slice(1)).replace(SHORT, (x) => x.toUpperCase()); };
/** A label inside a sentence. Short forms such as HR stay in capitals. */
export const low = (s: string) => /^[A-Z][a-z]/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s;
