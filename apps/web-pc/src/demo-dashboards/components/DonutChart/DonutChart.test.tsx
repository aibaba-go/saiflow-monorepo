import { render, screen, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DonutChart } from ".";

const user = userEventLib.setup();
const SEGMENTS = [
  { key: "RAW", label: "Raw material", value: 300, tone: "c1" as const },
  { key: "SPARE", label: "Spare part", value: 100, tone: "c2" as const },
];

describe("DonutChart (FR-SYS-208)", () => {
  it("shows each share and the centre", () => {
    render(<DonutChart title="Expense type" segments={SEGMENTS} center="฿400" centerSub="Total" />);
    expect(screen.getByRole("img", { name: "Expense type" })).toHaveTextContent("฿400");
    const [raw, spare] = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(raw).toHaveTextContent("Raw material75%");
    expect(spare).toHaveTextContent("Spare part25%");
    // without onSelect the legend is not interactive
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("a segment and its legend row select the same key; the selection is shown", async () => {
    const onSelect = vi.fn();
    const { container, rerender } = render(<DonutChart title="t" segments={SEGMENTS} center="" centerSub="" onSelect={onSelect} />);
    await user.click(screen.getByRole("button", { name: /Spare part/ }));
    await user.click(container.querySelector('circle[data-key="RAW"]')!);
    expect(onSelect.mock.calls).toEqual([["SPARE"], ["RAW"]]);
    rerender(<DonutChart title="t" segments={SEGMENTS} center="" centerSub="" onSelect={onSelect} selected="SPARE" />);
    expect(screen.getByRole("button", { name: /Spare part/ })).toHaveAttribute("aria-pressed", "true");
    expect(container.querySelector('circle[data-key="RAW"]')).toHaveClass("is-dim");
    expect(container.querySelector('circle[data-key="SPARE"]')).not.toHaveClass("is-dim");
  });
});
