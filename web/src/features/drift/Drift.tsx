import { useState } from "react";
import { Empty } from "../../components/StateView";
import { eur, niceTicks, num, spread } from "../../data/format";
import type { Report } from "../../data/types";
import styles from "./Drift.module.css";

const SERIES = [
  { id: "gbm_cal", label: "LightGBM, refitted every 14 days", cls: "s1" },
  { id: "gbm_static", label: "LightGBM, trained once on 2023", cls: "s2" },
  { id: "lear", label: "LEAR, refitted weekly", cls: "s3" },
] as const;

const W = 960;
const H = 220;
const L = 48;
const R = 190;

export function Drift({ report }: { report: Report }) {
  const [hover, setHover] = useState<number | null>(null);
  const months = report.monthly;
  if (months.length < 2) return <Empty title="Not enough months to show drift." hint="Drift needs at least two held-out months." />;
  const vals = months.flatMap((m) => SERIES.map((s) => m.mae[s.id] ?? 0));
  const hi = Math.max(...vals) * 1.1;
  const x = (i: number) => L + (i * (W - L - R)) / (months.length - 1);
  const y = (v: number) => H - 24 - (v / hi) * (H - 40);
  const path = (id: string) => "M" + months.map((m, i) => `${x(i)},${y(m.mae[id] ?? 0)}`).join(" L");
  const last = months.length - 1;
  const gridVals = niceTicks(0, hi, 4).filter((g) => g > 0);
  const labelY = spread(SERIES.map((s) => y(months[months.length - 1]?.mae[s.id] ?? 0)), 15);
  const h = hover == null ? null : months[hover];
  const psiMax = Math.max(0.3, ...report.psi.map((p) => p.psi || 0));
  return (
    <section aria-labelledby="drift-title">
      <h2 id="drift-title" className={styles.h}>Prices are not stationary: error by month</h2>
      <p className={styles.lead}>
        The same LightGBM, once refitted on a rolling year and once frozen after 2023. The gap between the two lines is what drift costs a model nobody
        retrains.
      </p>
      <div className={styles.readout} aria-live="polite">
        {h ? (
          <>
            <b>{h.month}</b>
            {SERIES.map((s) => (
              <span key={s.id}>
                {s.label}: {num(h.mae[s.id], 1)} €/MWh
              </span>
            ))}
            <span>engine earned {eur(h.engine)} of {eur(h.perfect)}</span>
          </>
        ) : (
          <span className={styles.hint}>Point at a month to read it.</span>
        )}
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className={styles.chart}
        role="img"
        aria-label={`Monthly mean absolute error of three models from ${months[0]?.month} to ${months[last]?.month}`}
        onPointerLeave={() => setHover(null)}
        onPointerMove={(e) => {
          const b = e.currentTarget.getBoundingClientRect();
          const sx = ((e.clientX - b.left) / b.width) * W;
          const i = Math.round(((sx - L) / (W - L - R)) * (months.length - 1));
          setHover(i >= 0 && i <= last ? i : null);
        }}
      >
        {gridVals.map((g) => (
          <g key={g}>
            <line x1={L} x2={W - R} y1={y(g)} y2={y(g)} className={styles.grid} />
            <text x={L - 8} y={y(g)} className={styles.tick} textAnchor="end" dominantBaseline="middle">
              {g}
            </text>
          </g>
        ))}
        <line x1={L} x2={W - R} y1={y(0)} y2={y(0)} className={styles.base} />
        {SERIES.map((s) => (
          <g key={s.id}>
            <path d={path(s.id)} className={`${styles.line} ${styles[s.cls]}`} />
            {months.map((m, i) => (
              <circle key={m.month} cx={x(i)} cy={y(m.mae[s.id] ?? 0)} r={hover === i ? 4.5 : 3} className={`${styles.dot} ${styles[s.cls]}`} />
            ))}
            <text x={x(last) + 10} y={labelY[SERIES.indexOf(s)]} className={styles.direct} dominantBaseline="middle">
              {s.label.split(",")[0]} {s.id === "gbm_static" ? "(frozen)" : s.id === "gbm_cal" ? "(refitted)" : ""}
            </text>
          </g>
        ))}
        {months.map((m, i) =>
          i % Math.ceil(months.length / 8) === 0 || i === last ? (
            <text key={m.month} x={x(i)} y={H - 6} className={styles.tick} textAnchor="middle">
              {m.month}
            </text>
          ) : null,
        )}
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={8} y2={y(0)} className={styles.cursor} />}
      </svg>
      <div className={styles.legend}>
        {SERIES.map((s) => (
          <span key={s.id}>
            <i className={styles[s.cls]} /> {s.label}
          </span>
        ))}
      </div>
      <h3 className={styles.h3}>Input drift: residual-load forecast against 2023 (PSI)</h3>
      <ul className={styles.psi} aria-label="Population stability index of the residual-load forecast by month">
        {report.psi.map((p) => (
          <li key={p.month} title={`${p.month}: PSI ${p.psi}`}>
            <span className={p.psi > 0.25 ? styles.psiHigh : styles.psiBar} style={{ height: `${Math.max(4, (100 * (p.psi || 0)) / psiMax)}%` }} />
            <small>{p.month.slice(2)}</small>
          </li>
        ))}
      </ul>
      <p className={styles.note}>Bars above 0.25 (darker) mean the month's residual load looks unlike the year the frozen model learned from.</p>
    </section>
  );
}
