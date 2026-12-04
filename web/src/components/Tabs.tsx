import { motion } from "framer-motion";
import { quick } from "../theme/motion";
import styles from "./Tabs.module.css";

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string }[]; value: T; onChange: (t: T) => void }) {
  return (
    <nav className={styles.tabs} role="tablist" aria-label="Console sections">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} className={styles.tab} onClick={() => onChange(t.id)}>
          {t.label}
          {value === t.id && <motion.span layoutId="tab-underline" className={styles.underline} transition={quick} />}
        </button>
      ))}
    </nav>
  );
}
