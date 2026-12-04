import { eur, pct } from "../../data/format";
import type { Report } from "../../data/types";
import styles from "./Faults.module.css";

const NAMES: Record<string, string> = {
  alert_only: "Alert only: log it, trade the engine anyway",
  targeted: "Drop the feed only when the day's shape is wrong",
  degrade: "Drop the failed feed: LEAR trained without it",
  naive_fallback: "Fall back to the naive forecast",
  stand_aside: "Stand aside for the day",
};

export function Faults({ report }: { report: Report }) {
  const f = report.faults;
  const span = Math.max(1, ...f.policies.map((p) => Math.abs(p.saved_vs_alert_only)));
  const chosen = report.engine.gate_policy ?? "alert_only";
  return (
    <section aria-labelledby="faults-title">
      <h2 id="faults-title" className={styles.h}>When an input feed breaks</h2>
      <p className={styles.lead}>
        On {f.fault_days} held-out days one input was corrupted in what the desk sees at 10:00: a stale forecast feed, wind in GW instead of MW, a
        zero-filled solar block, a repeated price file, or forecasts shifted by an hour. The gate caught {pct(f.detected_share)} of them and raised
        a false alarm on {pct(f.false_alarm_share, 1)} of clean days. The question is what to do once it has caught one.
      </p>
      <ul className={styles.bars} aria-label="Revenue saved compared with alerting only, per gate policy">
        {f.policies.map((p) => {
          const w = (50 * Math.abs(p.saved_vs_alert_only)) / span;
          const good = p.saved_vs_alert_only >= 0;
          return (
            <li key={p.id} className={p.id === chosen ? styles.chosen : undefined}>
              <span className={styles.name}>
                {NAMES[p.id] ?? p.id}
                {p.id === chosen && <em> chosen on dev</em>}
              </span>
              <span className={styles.track}>
                <span className={styles.axis} />
                <span className={good ? styles.gain : styles.loss} style={good ? { left: "50%", width: `${w}%` } : { right: "50%", width: `${w}%` }} />
              </span>
              <span className={styles.value}>{(good ? "+" : "") + eur(p.saved_vs_alert_only)}</span>
            </li>
          );
        })}
      </ul>
      <p className={styles.note}>Euros per MW over the held-out period, relative to alerting only. Each policy also pays for its false alarms.</p>
      <table>
        <thead>
          <tr>
            <th>Injected fault</th>
            <th className="n">Days</th>
            <th className="n">Caught</th>
            <th className="n">Lost, alert only</th>
            <th className="n">Lost, targeted</th>
            <th className="n">Lost, drop feed</th>
            <th className="n">Lost, naive</th>
            <th className="n">Lost, stand aside</th>
          </tr>
        </thead>
        <tbody>
          {f.by_kind.map((k) => (
            <tr key={k.id}>
              <td>{k.id.replace(/_/g, " ")}</td>
              <td className="n">{k.days}</td>
              <td className="n">{k.caught}</td>
              <td className="n">{eur(k.lost_alert_only as number)}</td>
              <td className="n">{eur(k.lost_targeted as number)}</td>
              <td className="n">{eur(k.lost_degrade as number)}</td>
              <td className="n">{eur(k.lost_naive_fallback as number)}</td>
              <td className="n">{eur(k.lost_stand_aside as number)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3 className={styles.h3}>On the real, uncorrupted inputs</h3>
      {report.gate_real.findings.length === 0 ? (
        <p className={styles.note}>The gate flagged none of the {report.gate_real.days} held-out days.</p>
      ) : (
        <>
          <p className={styles.note}>
            The gate flagged {report.gate_real.flagged_days} of {report.gate_real.days} held-out days in the SMARD data itself.
          </p>
          <table>
            <thead>
              <tr>
                <th>Day</th>
                <th>Feed</th>
                <th>Check</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {report.gate_real.findings.slice(0, 20).map((x, i) => (
                <tr key={`${x.date}-${x.feed}-${i}`}>
                  <td>{x.date}</td>
                  <td>{x.feed}</td>
                  <td>{x.check}</td>
                  <td>{x.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
