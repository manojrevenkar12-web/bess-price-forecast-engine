import { AnimatePresence, motion } from "framer-motion";
import { useMemo, useState } from "react";
import { Empty } from "../../components/StateView";
import { eur, niceTicks, num, pct } from "../../data/format";
import type { Day, Step } from "../../data/types";
import { standard } from "../../theme/motion";
import styles from "./DayView.module.css";

const W = 960;
const PAD = { l: 56, r: 16 };
const PRICE_H = 240;
const POWER_H = 84;
const SOC_H = 44;
const GAP = 22;


function scale(d0: number, d1: number, r0: number, r1: number) {
  const k = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
  return (v: number) => r0 + (v - d0) * k;
}

function area(steps: Step[], x: (i: number) => number, y: (v: number) => number, lo: keyof Step, hi: keyof Step) {
  const top = steps.map((s, i) => `${x(i)},${y(s[hi] as number)}`).join(" L");
  const bottom = steps.map((s, i) => `${x(i)},${y(s[lo] as number)}`).reverse().join(" L");
  return `M${top} L${bottom} Z`;
}

function line(steps: Step[], x: (i: number) => number, y: (v: number) => number, key: keyof Step) {
  return "M" + steps.map((s, i) => `${x(i)},${y(s[key] as number)}`).join(" L");
}

export function DayView({ days }: { days: Day[] }) {
  const [pick, setPick] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);
  const day = days[Math.min(pick, days.length - 1)];

  const geo = useMemo(() => {
    if (!day) return null;
    const s = day.steps;
    const lo = Math.min(...s.map((v) => Math.min(v.price, v["q0.1"])));
    const hi = Math.max(...s.map((v) => Math.max(v.price, v["q0.9"])));
    const padY = (hi - lo) * 0.06 || 5;
    const x = scale(0, s.length - 1, PAD.l, W - PAD.r);
    const y = scale(lo - padY, hi + padY, PRICE_H, 8);
    const p0 = PRICE_H + GAP;
    const py = scale(-1, 1, p0 + POWER_H, p0);
    const s0 = p0 + POWER_H + GAP;
    const maxSoc = Math.max(...s.map((v) => v.soc), 0.01);
    const sy = scale(0, maxSoc * 1.05, s0 + SOC_H, s0);
    return { s, lo: lo - padY, hi: hi + padY, x, y, py, sy, p0, s0, height: s0 + SOC_H + 26 };
  }, [day]);

  if (!day || !geo) return <Empty title="No sample days in this report." hint="Sample days come from the held-out run's cached forecasts. Run `bpfe heldout`, then `bpfe report`." />;
  const { s, x, y, py, sy, p0, s0, height } = geo;
  const step = (W - PAD.l - PAD.r) / Math.max(s.length - 1, 1);
  const barW = Math.max(step - 2, 1);
  const h = hover == null ? null : s[hover];
  const zeroVisible = geo.lo < 0 && geo.hi > 0;

  function onMove(e: React.PointerEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const sx = ((e.clientX - box.left) / box.width) * W;
    const i = Math.round((sx - PAD.l) / step);
    setHover(i >= 0 && i < s.length ? i : null);
  }

  const summary = `${day.date}: the plan earned ${eur(day.net)} per MW; perfect foresight would have earned ${eur(day.perfect)}${
    day.capture == null ? "" : ` (${pct(day.capture)} captured)`
  }. Prices ranged from ${eur(Math.min(...s.map((v) => v.price)))} to ${eur(Math.max(...s.map((v) => v.price)))} per MWh.`;

  return (
    <section className={styles.wrap} aria-labelledby="day-title">
      <div className={styles.picker} role="radiogroup" aria-label="Sample day">
        {days.map((d, i) => (
          <button key={d.date} role="radio" aria-checked={i === pick} className={styles.pick} onClick={() => setPick(i)}>
            <span className={styles.why}>{d.why}</span>
            <span className={styles.date}>{d.date}</span>
          </button>
        ))}
      </div>
      <h2 id="day-title" className={styles.title}>
        {day.date}: earned <strong>{eur(day.net)}</strong> per MW of a possible {eur(day.perfect)}
        {day.capture != null && <span className={styles.capture}> ({pct(day.capture)} captured)</span>}
      </h2>
      <div className={styles.readout} aria-live="polite">
        {h ? (
          <>
            <span><b>{h.t}</b></span>
            <span>cleared <b>{eur(h.price)}</b></span>
            <span>forecast {eur(h["q0.5"])}, 80% band {eur(h["q0.1"])} to {eur(h["q0.9"])}</span>
            <span className={h.discharge > 0.001 ? styles.sell : h.charge > 0.001 ? styles.buy : undefined}>
              {h.discharge > 0.001 ? `selling ${num(h.discharge, 2)} MW` : h.charge > 0.001 ? `buying ${num(h.charge, 2)} MW` : "idle"}
            </span>
            <span>state of charge {num(h.soc, 2)} MWh</span>
          </>
        ) : (
          <span className={styles.hint}>Point at the chart to read a quarter-hour.</span>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${height}`} className={styles.chart} role="img" aria-label={summary} onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {zeroVisible && <rect x={PAD.l} y={y(0)} width={W - PAD.l - PAD.r} height={PRICE_H - y(0)} className={styles.negative} />}
        {niceTicks(geo.lo, geo.hi).map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} className={t === 0 ? styles.zero : styles.grid} />
            <text x={PAD.l - 8} y={y(t)} className={styles.tick} textAnchor="end" dominantBaseline="middle">
              {t}
            </text>
          </g>
        ))}
        <text x={PAD.l} y={PRICE_H + 14} className={styles.axis}>€/MWh, day-ahead, by quarter-hour (local time)</text>
        <AnimatePresence mode="wait">
          <motion.g key={day.date} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={standard}>
            <path d={area(s, x, y, "q0.1", "q0.9")} className={styles.bandOuter} />
            <path d={area(s, x, y, "q0.25", "q0.75")} className={styles.bandInner} />
            <path d={line(s, x, y, "q0.5")} className={styles.forecast} />
            {/* the cleared price draws in once per day (CSS, off under reduced motion): the one orchestrated moment of the page */}
            <path d={line(s, x, y, "price")} pathLength={1} className={styles.price} />
            {s.map((v, i) =>
              v.discharge > 0.001 || v.charge > 0.001 ? (
                <rect
                  key={i}
                  x={x(i) - barW / 2}
                  width={barW}
                  y={v.discharge > 0.001 ? py(v.discharge) : py(0)}
                  height={Math.abs(py(v.discharge > 0.001 ? v.discharge : -v.charge) - py(0))}
                  className={v.discharge > 0.001 ? styles.sellBar : styles.buyBar}
                  rx={1.5}
                />
              ) : null,
            )}
            <path d={"M" + s.map((v, i) => `${x(i)},${sy(v.soc)}`).join(" L")} className={styles.soc} />
          </motion.g>
        </AnimatePresence>
        <line x1={PAD.l} x2={W - PAD.r} y1={py(0)} y2={py(0)} className={styles.zero} />
        <text x={PAD.l - 8} y={py(0.8)} className={styles.tick} textAnchor="end" dominantBaseline="middle">sell</text>
        <text x={PAD.l - 8} y={py(-0.8)} className={styles.tick} textAnchor="end" dominantBaseline="middle">buy</text>
        <text x={PAD.l} y={p0 + POWER_H + 14} className={styles.axis}>battery plan, MW (1 MW / 2 MWh)</text>
        <text x={PAD.l} y={s0 + SOC_H + 14} className={styles.axis}>state of charge, MWh</text>
        {s.map((v, i) =>
          i > 0 && ["06:00", "12:00", "18:00"].includes(v.t) ? (
            <text key={v.t} x={x(i)} y={s0 + SOC_H + 14} className={styles.tick} textAnchor="middle">
              {v.t}
            </text>
          ) : null,
        )}
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={4} y2={s0 + SOC_H} className={styles.cursor} />}
      </svg>
      <div className={styles.legend}>
        <span><i className={styles.kPrice} /> cleared price</span>
        <span><i className={styles.kForecast} /> median forecast</span>
        <span><i className={styles.kBand} /> 50% and 80% forecast bands</span>
        <span><i className={styles.kSell} /> selling</span>
        <span><i className={styles.kBuy} /> buying</span>
        <button className={styles.tableToggle} onClick={() => setShowTable((v) => !v)} aria-expanded={showTable}>
          {showTable ? "Hide the numbers" : "Show the numbers"}
        </button>
      </div>
      {showTable && (
        <div className={styles.tableWrap}>
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th className="n">Cleared €/MWh</th>
                <th className="n">Forecast</th>
                <th className="n">10%</th>
                <th className="n">90%</th>
                <th className="n">Buy MW</th>
                <th className="n">Sell MW</th>
                <th className="n">SoC MWh</th>
              </tr>
            </thead>
            <tbody>
              {s.map((v) => (
                <tr key={v.t + v.price}>
                  <td>{v.t}</td>
                  <td className="n">{num(v.price, 2)}</td>
                  <td className="n">{num(v["q0.5"], 2)}</td>
                  <td className="n">{num(v["q0.1"], 2)}</td>
                  <td className="n">{num(v["q0.9"], 2)}</td>
                  <td className="n">{num(v.charge, 2)}</td>
                  <td className="n">{num(v.discharge, 2)}</td>
                  <td className="n">{num(v.soc, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
