import { motion, useReducedMotion } from "framer-motion";
import { useState } from "react";
import { eur, num, pct } from "../../data/format";
import type { Report } from "../../data/types";
import styles from "./Models.module.css";

type Plan = "median" | "hedged";

export function Models({ report }: { report: Report }) {
  const [plan, setPlan] = useState<Plan>("median");
  const reduce = useReducedMotion();
  const rows = [...report.designs].sort((a, b) => b[plan].per_mw_year - a[plan].per_mw_year);
  const max = Math.max(report.perfect.per_mw_year, ...rows.map((r) => r[plan].per_mw_year));
  const label = (id: string) => report.designs.find((d) => d.id === id)?.label ?? id;
  return (
    <section aria-labelledby="models-title">
      <h2 id="models-title" className={styles.h}>What each forecast earns the battery</h2>
      <p className={styles.lead}>
        Lowest error: <b>{label(report.rank.by_mae[0] ?? "")}</b>. Highest revenue: <b>{label(report.rank.by_revenue[0] ?? "")}</b>. Rank correlation
        between error and revenue across designs: {num(report.rank.spearman, 2)}.
      </p>
      <div className={styles.switch} role="radiogroup" aria-label="Trading plan">
        {(["median", "hedged"] as Plan[]).map((p) => (
          <button key={p} role="radio" aria-checked={plan === p} onClick={() => setPlan(p)}>
            {p === "median" ? "Plan on the median" : "Hedged plan (25%/75% quantiles)"}
          </button>
        ))}
      </div>
      <ul className={styles.bars} aria-label={`Net revenue per MW per year, ${plan} plan`}>
        {rows.map((r) => (
          <li key={r.id} className={r.id === report.engine.design ? styles.engine : undefined}>
            <span className={styles.name}>
              {r.label}
              {r.id === report.engine.design && plan === report.engine.strategy && <em> engine</em>}
            </span>
            <span className={styles.track}>
              <motion.span
                className={r.ablation ? styles.fillMuted : styles.fill}
                initial={reduce ? false : { width: 0 }}
                animate={{ width: `${(100 * Math.max(r[plan].per_mw_year, 0)) / max}%` }}
                transition={{ duration: 0.4, ease: [0.2, 0, 0, 1] }}
              />
              <span className={styles.ref} style={{ left: `${(100 * report.perfect.per_mw_year) / max}%` }} aria-hidden="true" />
            </span>
            <span className={styles.value}>
              {eur(r[plan].per_mw_year)} <small>{pct(r[plan].capture)}</small>
            </span>
          </li>
        ))}
      </ul>
      <p className={styles.note}>The thin rule is perfect foresight ({eur(report.perfect.per_mw_year)} per MW per year). Percentages are the share of it captured.</p>
      <table>
        <thead>
          <tr>
            <th>Design</th>
            <th className="n">MAE €/MWh</th>
            <th className="n">vs naive</th>
            <th className="n">Pinball</th>
            <th className="n">80% band holds</th>
            <th className="n">DM p vs naive</th>
            <th className="n">Cycles/day</th>
          </tr>
        </thead>
        <tbody>
          {report.designs.map((r) => (
            <tr key={r.id}>
              <td>{r.label}</td>
              <td className="n">{num(r.mae, 2)}</td>
              <td className="n">{pct(r.rmae)}</td>
              <td className="n">{num(r.pinball, 2)}</td>
              <td className="n">{pct(r.coverage)}</td>
              <td className="n">{r.dm_p == null ? "—" : r.dm_p < 0.001 ? "<0.001" : num(r.dm_p, 3)}</td>
              <td className="n">{num(r[plan].cycles_per_day, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
