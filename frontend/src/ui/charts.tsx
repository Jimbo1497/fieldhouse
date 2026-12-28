import { ReactNode, useEffect, useRef, useState } from "react";
import { day, fmt1, StatDef, time } from "../api";

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [w, set] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const o = new ResizeObserver((e) => set(e[0].contentRect.width));
    o.observe(ref.current);
    return () => o.disconnect();
  }, []);
  return [ref, w];
}
function ticks(max: number, n = 4) {
  if (max <= 0) return [0, 1];
  const raw = max / n, m = 10 ** Math.floor(Math.log10(raw));
  const s = [1, 2, 2.5, 5, 10].map((x) => x * m).find((x) => x >= raw)!;
  return Array.from({ length: Math.ceil(max / s) + 1 }, (_, i) => +(i * s).toFixed(6));
}
export const Tip = ({ x, w, children }: { x: number; w: number; children: ReactNode }) => <div className="tip" style={x > w / 2 ? { right: w - x + 10 } : { left: x + 10 }}>{children}</div>;

export interface Bar { label: string; sub: string; value: number | null }
/** One bar per game, oldest left. `line` is the threshold; bars that clear it are filled. */
export function GameBars({ data, def, line, lineLabel, under, trend, height = 190 }: { under?: boolean; trend?: (number | null)[]; data: Bar[]; def?: Pick<StatDef, "decimals" | "percent">; line?: number; lineLabel?: string; height?: number }) {
  const [ref, w] = useWidth();
  const [h, setH] = useState<number | null>(null);
  const L = 40, R = 8, T = 14, B = 22, ih = height - T - B, iw = Math.max(0, w - L - R);
  const vals = data.map((d) => d.value ?? 0);
  const tk = ticks(Math.max(...vals, line ?? 0, 0.0001));
  const lo = Math.min(0, ...vals), hi = tk[tk.length - 1];
  const y = (v: number) => T + ih * (1 - (v - lo) / (hi - lo || 1));
  const step = iw / Math.max(1, data.length), bw = Math.max(2, Math.min(24, step - 2));
  const every = Math.ceil(data.length / Math.max(2, Math.floor(iw / 60)));
  return (
    <div className="chart" ref={ref} style={{ height }}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label={`Bar chart of the last ${data.length} games${line != null ? ` against a line of ${line}` : ""}`} onPointerLeave={() => setH(null)}
          onPointerMove={(e) => { const i = Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left - L) / step); setH(i >= 0 && i < data.length ? i : null); }}>
          {tk.map((t) => <g key={t}><line x1={L} x2={w - R} y1={y(t)} y2={y(t)} className="grid" /><text x={L - 8} y={y(t) + 4} textAnchor="end">{def?.percent ? Math.round(t * 100) + "%" : t}</text></g>)}
          {data.map((d, i) => {
            if (d.value == null) return null;
            const x = L + i * step + (step - bw) / 2, top = y(Math.max(d.value, 0)), hgt = Math.max(1.5, Math.abs(y(d.value) - y(0))), r = Math.min(4, bw / 2, hgt);
            return <path key={i} className={"bar" + (line == null || (under ? d.value < line : d.value > line) ? "" : " off") + (h === i ? " hot" : "")} d={`M${x},${top + hgt}V${top + r}Q${x},${top} ${x + r},${top}H${x + bw - r}Q${x + bw},${top} ${x + bw},${top + r}V${top + hgt}Z`} />;
          })}
          {trend && <polyline className="trend" points={trend.map((v, i) => (v == null ? "" : `${L + i * step + step / 2},${y(v)}`)).filter(Boolean).join(" ")} />}
          {line != null && <line x1={L} x2={w - R} y1={y(line)} y2={y(line)} className="ref" />}
          {data.map((d, i) => (i % every === 0 ? <text key={i} x={L + i * step + step / 2} y={height - 6} textAnchor="middle">{d.label}</text> : null))}
        </svg>
      )}
      {line != null && lineLabel && <div className="reflabel"><i />{lineLabel}</div>}
      {h != null && data[h] && <Tip x={L + h * step + step / 2} w={w}><b>{fmt1(data[h].value, def)}</b><span>{data[h].sub}</span></Tip>}
    </div>
  );
}

export interface CalBin { lo: number; hi: number; n: number; predicted: number; actual: number }
export function Calibration({ bins, height = 280 }: { bins: CalBin[]; height?: number }) {
  const [ref, w] = useWidth();
  const [h, setH] = useState<number | null>(null);
  const L = 44, R = 14, T = 12, B = 38, iw = Math.max(0, w - L - R), ih = height - T - B;
  const x = (v: number) => L + v * iw, y = (v: number) => T + (1 - v) * ih, mx = Math.max(...bins.map((b) => b.n));
  return (
    <div className="chart" ref={ref} style={{ height }}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label="Predicted probability against how often it happened" onPointerLeave={() => setH(null)}>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => <g key={t}><line x1={L} x2={w - R} y1={y(t)} y2={y(t)} className="grid" /><text x={L - 8} y={y(t) + 4} textAnchor="end">{t * 100}%</text><text x={x(t)} y={height - 20} textAnchor="middle">{t * 100}%</text></g>)}
          <text x={L + iw / 2} y={height - 3} textAnchor="middle">Predicted probability</text>
          <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} className="ref" />
          <polyline points={bins.map((b) => `${x(b.predicted)},${y(b.actual)}`).join(" ")} className="ln" />
          {bins.map((b, i) => <g key={i} onPointerEnter={() => setH(i)}><circle cx={x(b.predicted)} cy={y(b.actual)} r={18} fill="transparent" /><circle cx={x(b.predicted)} cy={y(b.actual)} r={4 + 5 * Math.sqrt(b.n / mx)} className={"dot" + (h === i ? " hot" : "")} /></g>)}
        </svg>
      )}
      <div className="reflabel"><i />Perfect calibration</div>
      {h != null && bins[h] && <Tip x={x(bins[h].predicted)} w={w}><b>Happened {(bins[h].actual * 100).toFixed(1)}%</b><span>Predicted {(bins[h].predicted * 100).toFixed(1)}%</span><span>{bins[h].n.toLocaleString()} cases</span></Tip>}
    </div>
  );
}

/** Steps from a normal game to this projection. */
export function Drivers({ start, steps, end, unit, d }: { start: number; steps: { label: string; delta: number }[]; end: number; unit: string; d: number }) {
  const mx = Math.max(...steps.map((s) => Math.abs(s.delta)), end * 0.05, 0.01);
  return (
    <div className="drivers">
      <div className="drow total"><span>Normal game for this player</span><em /><b>{start.toFixed(d)}</b></div>
      {steps.map((s) => {
        const z = Math.abs(s.delta) < 0.5 * 10 ** -d;
        return <div className="drow" key={s.label}><span>{s.label}</span><em><i className={s.delta >= 0 ? "pos" : "neg"} style={{ width: `${(Math.abs(s.delta) / mx) * 50}%`, [s.delta >= 0 ? "left" : "right"]: "50%" }} /></em><b>{z ? "0" : (s.delta > 0 ? "+" : "−") + Math.abs(s.delta).toFixed(d)}</b></div>;
      })}
      <div className="drow total"><span>Projection, {unit}</span><em /><b>{end.toFixed(d)}</b></div>
    </div>
  );
}

export function Ladder({ rows, unit, mark }: { rows: { at_least: number; p: number }[]; unit: string; mark?: number }) {
  return <div className="ladder">{rows.filter((r) => r.p >= 0.02 && r.p <= 0.995).map((r) => <div key={r.at_least} className={mark === r.at_least ? "on" : ""}><span>{r.at_least}+ {unit}</span><em><i style={{ width: `${r.p * 100}%` }} /></em><b>{Math.round(r.p * 100)}%</b></div>)}</div>;
}

export function Spark({ v, w = 84, h = 24 }: { v: number[]; w?: number; h?: number }) {
  if (v.length < 2) return null;
  const lo = Math.min(...v), hi = Math.max(...v), p = v.map((x, i) => `${2 + (i * (w - 4)) / (v.length - 1)},${h - 3 - ((x - lo) / (hi - lo || 1)) * (h - 6)}`);
  return <svg width={w} height={h} aria-hidden="true" className="spark"><polyline points={p.join(" ")} className="ln" /></svg>;
}

/** A value that holds until it changes, drawn as steps from the first record to now. */
export function Steps({ data, unit = "", name, height = 150 }: { data: { at: string; v: number; sub: string }[]; unit?: string; name: string; height?: number }) {
  const [ref, w] = useWidth(), [h, setH] = useState<number | null>(null);
  const L = 44, R = 12, T = 12, B = 24, iw = Math.max(0, w - L - R), ih = height - T - B;
  if (!data.length) return <p className="dim">Not enough prices to work this out.</p>;
  const t = data.map((d) => +new Date(d.at)), t0 = t[0], t1 = Math.max(t[t.length - 1] + 60000, Math.min(Date.now(), t[t.length - 1] + (t[t.length - 1] - t0 || 60000) * 0.15));
  const lo0 = Math.min(...data.map((d) => d.v)), hi0 = Math.max(...data.map((d) => d.v)), pad = Math.max((hi0 - lo0) * 0.2, unit ? 1 : 0.5), lo = lo0 - pad, hi = hi0 + pad;
  const x = (v: number) => L + ((v - t0) / (t1 - t0 || 1)) * iw, y = (v: number) => T + ih * (1 - (v - lo) / (hi - lo));
  const pts = data.flatMap((d, i) => [`${x(t[i])},${y(d.v)}`, `${x(t[i + 1] ?? t1)},${y(d.v)}`]).join(" "), f = (v: number) => (unit ? Math.round(v) + unit : +v.toFixed(2) + "");
  return (
    <div className="chart" ref={ref} style={{ height }}>
      {w > 0 && <svg width={w} height={height} role="img" aria-label={`The ${name} went from ${f(data[0].v)} to ${f(data[data.length - 1].v)} over ${data.length} records`} onPointerLeave={() => setH(null)} onPointerMove={(e) => { const at = t0 + ((e.clientX - e.currentTarget.getBoundingClientRect().left - L) / iw) * (t1 - t0); let k = 0; t.forEach((v, i) => { if (v <= at) k = i; }); setH(k); }}>
        {[...new Set([lo0, hi0])].map((v) => <g key={v}><line x1={L} x2={w - R} y1={y(v)} y2={y(v)} className="grid" /><text x={L - 8} y={y(v) + 4} textAnchor="end">{f(v)}</text></g>)}
        <polyline points={pts} className="ln" />
        {h != null && <circle cx={x(t[h])} cy={y(data[h].v)} r={4.5} className="dot hot" />}
        <text x={L} y={height - 6}>{day(data[0].at, { month: "short", day: "numeric" })}, {time(data[0].at)}</text><text x={w - R} y={height - 6} textAnchor="end">{day(data[data.length - 1].at, { month: "short", day: "numeric" })}, {time(data[data.length - 1].at)}</text>
      </svg>}
      {h != null && <Tip x={x(t[h])} w={w}><b>{f(data[h].v)}</b><span>{day(data[h].at, { month: "short", day: "numeric" })}, {time(data[h].at)}</span><span>{data[h].sub}</span></Tip>}
    </div>);
}
