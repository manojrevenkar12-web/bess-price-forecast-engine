import { AnimatePresence, motion } from "framer-motion";
import { useState } from "react";
import { ErrorState, Loading } from "../components/StateView";
import { Tabs } from "../components/Tabs";
import { eur, pct, perYear } from "../data/format";
import { useReport } from "../data/useReport";
import { DataView } from "../features/data/DataView";
import { DayView } from "../features/day/DayView";
import { Drift } from "../features/drift/Drift";
import { Faults } from "../features/faults/Faults";
import { Models } from "../features/models/Models";
import { quick } from "../theme/motion";
import styles from "./App.module.css";

type Tab = "models" | "drift" | "faults" | "data";
const TABS: { id: Tab; label: string }[] = [
  { id: "models", label: "Models and revenue" },
  { id: "drift", label: "Drift" },
  { id: "faults", label: "Broken inputs" },
  { id: "data", label: "Contract and data" },
];

export function App() {
  const [load, retry] = useReport();
  const [tab, setTab] = useState<Tab>("models");
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <p className={styles.name}>bess-price-forecast-engine</p>
        <h1 className={styles.title}>What a day-ahead price forecast earns a battery</h1>
      </header>
      {load.state === "loading" && <Loading what="the held-out results" />}
      {load.state === "error" && <ErrorState message={load.message} onRetry={retry} />}
      {load.state === "ready" && (
        <>
          <p className={styles.lead}>
            {load.data.period.heldout.days} held-out delivery days in Germany ({load.data.period.heldout.from} to {load.data.period.heldout.to}),
            forecast at 10:00 the day before and settled at the real clearing prices. Trading a 1 MW / 2 MWh battery on the engine's forecast earns{" "}
            <b>{eur(load.data.engine.per_mw_year)} per MW per year</b>, {pct(load.data.engine.capture)} of what perfect foresight would have earned,
            and {eur(perYear(load.data.engine.vs_naive.mean))} a year more than trading on the naive forecast.
          </p>
          <DayView days={load.data.days} />
          <Tabs tabs={TABS} value={tab} onChange={setTab} />
          <AnimatePresence mode="wait">
            <motion.div key={tab} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={quick}>
              {tab === "models" && <Models report={load.data} />}
              {tab === "drift" && <Drift report={load.data} />}
              {tab === "faults" && <Faults report={load.data} />}
              {tab === "data" && <DataView report={load.data} />}
            </motion.div>
          </AnimatePresence>
        </>
      )}
      <footer className={styles.footer}>
        Generated from {load.state === "ready" ? load.data.generated_from : "reports/heldout.json"} by <code>bpfe report</code>. Market data:
        Bundesnetzagentur | SMARD.de, CC BY 4.0.
      </footer>
    </main>
  );
}
