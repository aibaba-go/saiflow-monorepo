/** Chart colours of the demo dashboards: CSS variables of @saiflow/ui only, never literal
 * colours (STD-006 §3.7, FR-SYS-132). */
export type Tone = "c1" | "c2" | "c3" | "c4" | "c5" | "c6" | "ok" | "warn" | "orange" | "bad" | "muted";

export const TONE_VAR: Record<Tone, string> = {
  c1: "var(--brand-blue)",
  c2: "var(--accent-cyan)",
  c3: "var(--accent-violet)",
  c4: "var(--accent-amber)",
  c5: "var(--pc-icon-muted)",
  c6: "var(--accent-rose)",
  ok: "var(--success)",
  warn: "var(--accent-amber)",
  orange: "var(--accent-rose)",
  bad: "var(--danger)",
  muted: "var(--pc-icon-muted)",
};

/** Categorical series in order. */
export const SERIES_TONES: readonly Tone[] = ["c1", "c2", "c3", "c4", "c5", "c6"];
