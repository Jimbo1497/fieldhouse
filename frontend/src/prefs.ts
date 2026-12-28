import { useEffect, useState } from "react";

/** Choices kept in this browser: how odds are written, and which sportsbooks take part. Empty = all. */
export interface Prefs { format: "american" | "decimal"; books: string[] }
const DEFAULT: Prefs = { format: "american", books: [] };
let cur: Prefs = (() => { try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem("fh-odds") ?? "{}") }; } catch { return DEFAULT; } })();
const subs = new Set<(p: Prefs) => void>();
export function setPrefs(o: Partial<Prefs>) {
  cur = { ...cur, ...o };
  try { localStorage.setItem("fh-odds", JSON.stringify(cur)); } catch { /* storage blocked */ }
  subs.forEach((f) => f(cur));
}
export function usePrefs(): [Prefs, typeof setPrefs] {
  const [p, set] = useState(cur);
  useEffect(() => { subs.add(set); set(cur); return () => { subs.delete(set); }; }, []);
  return [p, setPrefs];
}
export const dec = (a: number) => 1 + (a > 0 ? a / 100 : 100 / -a);
export const american = (a: number) => (a > 0 ? "+" : "−") + Math.abs(a);
