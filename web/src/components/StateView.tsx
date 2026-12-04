import styles from "./StateView.module.css";

export function Loading({ what }: { what: string }) {
  return (
    <div className={styles.box} role="status" aria-live="polite">
      <div className={styles.skeleton} aria-hidden="true">
        <span /> <span /> <span />
      </div>
      <p className={styles.text}>Loading {what}…</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className={styles.box} role="alert">
      <p className={styles.title}>The console has no results to show.</p>
      <p className={styles.text}>{message}</p>
      {onRetry && (
        <button className={styles.retry} onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ title, hint }: { title: string; hint: string }) {
  return (
    <div className={styles.box}>
      <p className={styles.title}>{title}</p>
      <p className={styles.text}>{hint}</p>
    </div>
  );
}
