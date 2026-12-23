import { useId, useLayoutEffect, useRef, useState } from "react";
import { clock, minuteOfDay, num, time } from "./format";

export type ChartData = { title: string; kind: string; labels: string[]; series: { name: string; values: (number | null)[] }[]; unit?: string };
const COLOURS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"];
const nice = (m: number) => { const p = 10 ** Math.floor(Math.log10(m || 1)); return [1, 2, 2.5, 5, 10].map((x) => x * p).find((x) => x >= m) ?? m; };
const label = (v: number | null, unit?: string) => v === null ? "no data" : `${unit === "₹" ? "₹" : ""}${unit === "₹" && v >= 1e5 ? `${num(v / 1e5, 1)} L` : num(v, 1)}${unit && unit !== "₹" ? (unit === "%" ? "%" : ` ${unit}`) : ""}`;

/** One chart with its table, so the numbers never depend on seeing colour or hovering. */
export function Chart({ data }: { data: ChartData }) {
  const [table, set] = useState(false), id = useId();
  const has = data.series.some((s) => s.values.some((v) => v !== null && v !== 0));
  return <section className="card stack" aria-labelledby={id}><div className="row between"><h2 id={id}>{data.title}</h2>{has && <button className="btn plain sm" onClick={() => set(!table)}>{table ? "Show chart" : "Show table"}</button>}</div>
    {!has ? <p className="soft">Nothing to show for this period yet.</p> : table ? <Numbers data={data} /> : <>{data.series.length > 1 && <div className="legend">{data.series.map((s, i) => <span key={s.name}><i style={{ background: COLOURS[i % 5] }} />{s.name}</span>)}</div>}{data.kind === "line" ? <Lines data={data} /> : data.kind === "column" || data.series.length > 1 ? <Columns data={data} /> : <Bars data={data} />}</>}</section>;
}
const Numbers = ({ data }: { data: ChartData }) => <div className="tablebox"><table><thead><tr><th /> {data.series.map((s) => <th key={s.name} className="num">{s.name}</th>)}</tr></thead><tbody>{data.labels.map((l, i) => <tr key={i}><td>{l}</td>{data.series.map((s) => <td key={s.name} className="num">{label(s.values[i], data.unit)}</td>)}</tr>)}</tbody></table></div>;
function Bars({ data }: { data: ChartData }) {
  const v = data.series[0].values, m = Math.max(...v.map((x) => x ?? 0), 1);
  return <div className="bars">{data.labels.map((l, i) => [<span key={`a${i}`} title={l}>{l}</span>, <div key={`b${i}`} title={`${l}: ${label(v[i], data.unit)}`}><i style={{ width: `${((v[i] ?? 0) / m) * 100}%` }} /></div>, <span key={`c${i}`} className="num strong">{label(v[i], data.unit)}</span>])}</div>;
}
const H = 210, L = 46, B = 26, T = 12;
/** Charts are drawn at the width they are shown at, so their text keeps its size on a phone. */
function useWidth<E extends Element>(first: number) {
  const box = useRef<E>(null), [width, set] = useState(first);
  useLayoutEffect(() => { const el = box.current; if (!el) return; const see = () => { const w = Math.round(el.getBoundingClientRect().width); if (w > 0) set(w); }; see(); if (typeof ResizeObserver === "undefined") return; const o = new ResizeObserver(see); o.observe(el); return () => o.disconnect(); }, []);
  return [box, width] as const;
}
function useTip() {
  const [box, W] = useWidth<HTMLDivElement>(560), [at, set] = useState<number | null>(null);
  return { box, W, at, set, move: (n: number) => (e: React.PointerEvent) => { const r = box.current!.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * W; set(Math.max(0, Math.min(n - 1, Math.floor(((x - L) / (W - L - 8)) * n)))); } };
}
function Frame({ data, children, max }: { data: ChartData; max: number; children: (x: (i: number) => number, y: (v: number) => number, W: number) => React.ReactNode }) {
  const n = data.labels.length, t = useTip(), W = t.W, step = (W - L - 8) / n, x = (i: number) => L + step * (i + 0.5), y = (v: number) => H - B - (v / max) * (H - B - T), skip = Math.ceil(n / Math.min(8, (W - L) / 46));
  return <div className="rel" ref={t.box} onPointerMove={t.move(n)} onPointerLeave={() => t.set(null)} tabIndex={0} role="img" aria-label={`${data.title}. ${data.series.map((s) => `${s.name}: ${data.labels.map((l, i) => `${l} ${label(s.values[i], data.unit)}`).join(", ")}`).join(". ")}`}
    onKeyDown={(e) => { if (e.key === "ArrowRight") t.set(Math.min(n - 1, (t.at ?? -1) + 1)); if (e.key === "ArrowLeft") t.set(Math.max(0, (t.at ?? n) - 1)); }} onBlur={() => t.set(null)}>
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} aria-hidden="true">{[0, 0.5, 1].map((f) => <g key={f}><line className={f ? "grid" : "axis"} x1={L} x2={W} y1={y(max * f)} y2={y(max * f)} /><text x={L - 7} y={y(max * f) + 4} textAnchor="end">{label(max * f, data.unit)}</text></g>)}
      {t.at !== null && <line x1={x(t.at)} x2={x(t.at)} y1={T} y2={H - B} stroke="var(--edge)" strokeDasharray="3 3" />}{children(x, y, W)}{data.labels.map((l, i) => i % skip === 0 && <text key={i} x={x(i)} y={H - 7} textAnchor="middle">{l.replace(/ (\d\d)(\d\d)$/, "")}</text>)}</svg>
    {t.at !== null && <div className="tip" style={{ left: `${Math.min(85, Math.max(15, (x(t.at) / W) * 100))}%`, top: `${(T / H) * 100 + 14}%` }}><strong>{data.labels[t.at]}</strong>{data.series.map((s) => <div key={s.name}>{data.series.length > 1 ? `${s.name}: ` : ""}{label(s.values[t.at!], data.unit)}</div>)}</div>}</div>;
}
const top = (d: ChartData) => nice(Math.max(...d.series.flatMap((s) => s.values.map((v) => v ?? 0)), 1));
const Lines = ({ data }: { data: ChartData }) => <Frame data={data} max={top(data)}>{(x, y) => data.series.map((s, k) => { let d = "", pen = false; s.values.forEach((v, i) => { if (v === null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i)} ${y(v)}`; pen = true; }); return <g key={s.name}><path d={d} fill="none" stroke={COLOURS[k % 5]} strokeWidth={2} strokeLinejoin="round" />{s.values.map((v, i) => v !== null && <circle key={i} cx={x(i)} cy={y(v)} r={4} fill={COLOURS[k % 5]} stroke="var(--card)" strokeWidth={2} />)}</g>; })}</Frame>;
const Columns = ({ data }: { data: ChartData }) => <Frame data={data} max={top(data)}>{(x, y, W) => { const n = data.series.length, w = Math.min(26, ((W - L) / data.labels.length) * 0.7 / n); return data.series.map((s, k) => s.values.map((v, i) => { if (!v) return null; const l = x(i) - (n * w) / 2 + k * w + 1, t = y(v), h = y(0) - t, r = Math.min(4, h); return <path key={`${k}-${i}`} fill={COLOURS[k % 5]} d={`M${l} ${t + h}v${-(h - r)}q0 ${-r} ${r} ${-r}h${w - 2 - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`} />; })); }}</Frame>;

/** The day ribbon. The shift is a hill from start to end, time at work fills it, and punches sit on the line. A night shift simply runs past midnight. */
export function Ribbon({ start, end, punches, inside, compact }: { start?: string | null; end?: string | null; punches: { at: string; direction: string }[]; inside?: boolean; compact?: boolean }) {
  const m = (s: string) => { const [h, x] = s.split(":").map(Number); return h * 60 + x; };
  const a = start ? m(start) : 540, b0 = end ? m(end) : 1080, b = b0 <= a ? b0 + 1440 : b0, from = Math.floor((a - 120) / 60) * 60, to = Math.ceil((b + 120) / 60) * 60, [box, w] = useWidth<SVGSVGElement>(640), hour = w < 460 ? 180 : 120, h = compact ? 40 : 86, base = h - (compact ? 4 : 22);
  const x = (v: number) => ((v - from) / (to - from)) * w, at = (iso: string) => { let v = minuteOfDay(iso); while (v < from) v += 1440; return Math.min(v, to); };
  const hill = (p: number, q: number, k: number) => `M${x(p)} ${base}C${x(p + (q - p) * 0.12)} ${base - k * 1.02} ${x(p + (q - p) * 0.3)} ${base - k} ${x((p + q) / 2)} ${base - k}S${x(q - (q - p) * 0.12)} ${base - k * 1.02} ${x(q)} ${base}Z`;
  const id = useId(), spans: [number, number][] = [], now = at(new Date().toISOString());
  for (let i = 0; i < punches.length; i += 2) spans.push([at(punches[i].at), punches[i + 1] ? at(punches[i + 1].at) : inside ? now : at(punches[i].at) + 6]);
  const words = `Shift ${clock(start)} to ${clock(end)}. ${punches.length ? `Punches: ${punches.map((p) => time(p.at)).join(", ")}` : "No punches yet"}.`;
  return <svg ref={box} className="ribbon" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={words}><defs><clipPath id={id}>{spans.map(([p, q], i) => <rect key={i} x={x(p)} y={0} width={Math.max(3, x(q) - x(p))} height={h} />)}</clipPath></defs>
    {start && <path className="rib-shift" d={hill(a, b, base - 6)} />}<path className="rib-in" d={start ? hill(a, b, base - 6) : `M0 ${base}h${w}v-14H0z`} clipPath={`url(#${id})`} opacity={0.88} /><line className="rib-base" x1={0} x2={w} y1={base} y2={base} />
    {!compact && Array.from({ length: Math.floor((to - from) / hour) + 1 }, (_, i) => from + i * hour).map((v) => <text key={v} x={Math.min(w - 14, Math.max(14, x(v)))} y={h - 5} textAnchor="middle">{((v / 60 + 24) % 12 || 12)}{((v / 60 + 24) % 24) < 12 ? " am" : " pm"}</text>)}
    {now > from && now < to && !compact && <><line className="rib-now" x1={x(now)} x2={x(now)} y1={12} y2={base + 5} /><circle className="rib-sun" cx={x(now)} cy={7} r={6} /></>}{punches.map((p, i) => <circle key={i} className="rib-dot" cx={x(at(p.at))} cy={base} r={compact ? 3.5 : 6} />)}</svg>;
}
