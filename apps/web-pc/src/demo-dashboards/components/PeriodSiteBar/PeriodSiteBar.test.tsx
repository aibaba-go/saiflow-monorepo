import { render, screen } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PeriodSiteBar } from ".";
import { DemoReminders } from "../DemoReminders";
import { useLanguage } from "../../../stores/language";
import { dayOf } from "../../dates";

const user = userEventLib.setup({ pointerEventsCheck: 0 });
const TODAY = dayOf(2026, 12, 23);
const START = dayOf(2024, 12, 1);

async function pick(label: string, option: string) {
  await user.click(screen.getByRole("combobox", { name: label }));
  const opts = await screen.findAllByTitle(option);
  await user.click(opts[opts.length - 1]!);
}

beforeEach(() => useLanguage.getState().setLang("en"));

describe("PeriodSiteBar (FR-SYS-207)", () => {
  it("shows the period's dates and offers the presets", async () => {
    const onPreset = vi.fn();
    render(<PeriodSiteBar preset={{ kind: "month", year: 2026, month: 11 }} today={TODAY} start={START} site="ALL" onPreset={onPreset} onSite={vi.fn()} />);
    expect(screen.getByTestId("demo-range")).toHaveTextContent("Nov 1, 2026 – Nov 30, 2026");
    await pick("Period", "Sep 2026");
    await pick("Period", "Year to date");
    expect(onPreset.mock.calls).toEqual([[{ kind: "month", year: 2026, month: 9 }], [{ kind: "ytd" }]]);
  });

  it("labels the current month as to date", async () => {
    render(<PeriodSiteBar preset={{ kind: "month", year: 2026, month: 12 }} today={TODAY} start={START} site="ALL" onPreset={vi.fn()} onSite={vi.fn()} />);
    expect(screen.getByTitle("Dec 2026 (to date)")).toBeInTheDocument();
    expect(screen.getByTestId("demo-range")).toHaveTextContent("Dec 1, 2026 – Dec 23, 2026");
  });

  it("a custom range shows the range picker with Apply", async () => {
    render(<PeriodSiteBar preset={{ kind: "month", year: 2026, month: 11 }} today={TODAY} start={START} site="ALL" onPreset={vi.fn()} onSite={vi.fn()} />);
    await pick("Period", "Custom range");
    expect(screen.getByRole("button", { name: "Apply" })).toBeEnabled();
  });

  it("chooses a site", async () => {
    const onSite = vi.fn();
    render(<PeriodSiteBar preset={{ kind: "ytd" }} today={TODAY} start={START} site="ALL" onPreset={vi.fn()} onSite={onSite} />);
    await pick("Site", "Rayong plant");
    expect(onSite).toHaveBeenCalledWith("RYG", expect.anything());
  });
});

describe("DemoReminders (FR-SYS-208, Decision 4)", () => {
  it("lists the reminders with their counts and opens the picked one's target", async () => {
    const onPick = vi.fn();
    const target = { view: "expense" as const, tab: "PO" as const, filters: { po: "OVERDUE" as const } };
    render(<DemoReminders items={[{ id: "review", n: 3, target: { view: "overview" } }, { id: "poOverdue", n: 12, target }]} onPick={onPick} />);
    await user.click(screen.getByRole("button", { name: /Demo reminders/ }));
    expect(await screen.findByText("3 documents waiting for review")).toBeInTheDocument();
    await user.click(screen.getByText("12 purchase orders overdue"));
    expect(onPick).toHaveBeenCalledWith(target);
  });
});
