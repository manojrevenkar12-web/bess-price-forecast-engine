import { Empty } from "../../components/StateView";
import { num } from "../../data/format";
import type { Report } from "../../data/types";
import styles from "./DataView.module.css";

export function DataView({ report }: { report: Report }) {
  const a = report.audit;
  return (
    <section aria-labelledby="data-title">
      <h2 id="data-title" className={styles.h}>Eval contract</h2>
      <table className={styles.contract}>
        <thead>
          <tr>
            <th>Check</th>
            <th>Claim</th>
            <th className="n">Value</th>
            <th className="n">Against</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {report.contract.map((c) => (
            <tr key={c.id}>
              <td>{c.id}</td>
              <td>{c.claim}</td>
              <td className="n">{typeof c.value === "number" ? num(c.value, 3) : String(c.value)}</td>
              <td className="n">{typeof c.against === "number" ? num(c.against, 3) : String(c.against)}</td>
              <td className={c.passed ? styles.pass : styles.fail}>{c.passed ? "pass" : "fail"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h2 className={styles.h}>The data</h2>
      {!a ? (
        <Empty title="No data audit in this report." hint="Run `bpfe ingest` on the SMARD exports to produce reports/data_audit.json." />
      ) : (
        <>
          <p className={styles.lead}>
            {a.steps.toLocaleString("en-GB")} quarter-hour steps from {a.from} to {a.to}, {a.complete_days.toLocaleString("en-GB")} complete days.
            Source: {a.source}.
          </p>
          <table>
            <thead>
              <tr>
                <th>Check</th>
                <th>Series</th>
                <th className="n">Count</th>
                <th>Meaning</th>
                <th>Examples</th>
              </tr>
            </thead>
            <tbody>
              {a.checks.map((c) => (
                <tr key={`${c.check}-${c.series}`}>
                  <td>{c.check}</td>
                  <td>{c.series}</td>
                  <td className="n">{c.count.toLocaleString("en-GB")}</td>
                  <td>{c.detail}</td>
                  <td>{c.examples.join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
