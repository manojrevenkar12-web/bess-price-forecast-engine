import { useCallback, useEffect, useState } from "react";
import type { Report } from "./types";

export type Load<T> = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; data: T };

export function useReport(url = `${import.meta.env.BASE_URL}data/report.json`): [Load<Report>, () => void] {
  const [load, setLoad] = useState<Load<Report>>({ state: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setLoad({ state: "loading" });
    fetch(url)
      .then((r) => {
        if (!r.ok) throw new Error(`The results file could not be loaded (HTTP ${r.status}). Run \`bpfe report\`, then try again.`);
        return r.json() as Promise<Report>;
      })
      .then((data) => live && setLoad({ state: "ready", data }))
      .catch((e: unknown) => live && setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [url, attempt]);
  const retry = useCallback(() => setAttempt((a) => a + 1), []);
  return [load, retry];
}
