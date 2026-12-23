/** Opening an insight, reminder or ranking: apply its target, go to its dashboard, scroll to
 * the table and say which filters were applied (FR-SYS-208). */
import { App } from "antd";
import { useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { useT } from "../i18n";
import { useDemoDashboard } from "./store";
import { FILTER_KEYS, filterLabel } from "./text";
import type { DemoTarget, DemoView } from "./types";

export const DEMO_PATHS: Record<DemoView, string> = {
  overview: "/dashboard",
  expense: "/dashboard/expense",
  sales: "/dashboard/sales",
};

export const TABLE_ID = "demo-transactions-card";

interface JumpState { demoScroll?: boolean }

export function useGoTo() {
  const t = useT();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const applyTarget = useDemoDashboard((s) => s.applyTarget);
  return (target: DemoTarget) => {
    applyTarget(target);
    const filters = target.filters ?? {};
    const labels = FILTER_KEYS.filter((k) => filters[k]).map((k) => filterLabel(t, k, filters));
    if (labels.length) void message.info(t("demo.filters.applied", { filters: labels.join(", ") }));
    navigate(DEMO_PATHS[target.view], { state: { demoScroll: target.view !== "overview" } satisfies JumpState });
  };
}

/** On a page reached by a jump, bring the transaction table into view. */
export function useScrollToTableOnJump() {
  const location = useLocation();
  useEffect(() => {
    if (!(location.state as JumpState | null)?.demoScroll) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    document.getElementById(TABLE_ID)?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }, [location.key, location.state]);
}
