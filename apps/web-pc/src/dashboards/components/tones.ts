/** Chart colours: CSS variables of @saiflow/ui only, never literal colours (STD-006 §3.7). */
export type Tone = "c1" | "muted";

export const TONE_VAR: Record<Tone, string> = {
  c1: "var(--brand-blue)",
  muted: "var(--pc-icon-muted)",
};
