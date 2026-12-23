import { fireEvent, render, screen } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LineChart } from ".";

const user = userEventLib.setup();
const props = {
  title: "Sales amount trend",
  labels: ["Jan", "Feb", "Mar"],
  series: [
    { name: "2026", values: [10, 12, null], tone: "c1" as const },
    { name: "2025", values: [8, 9, 11], tone: "c5" as const },
  ],
  format: (v: number) => `฿${v}M`,
  axisFormat: (v: number) => String(v),
};

describe("LineChart (FR-SYS-204, FR-SYS-208)", () => {
  it("shows the current and comparison values of a point on hover", () => {
    const { container } = render(<LineChart {...props} />);
    fireEvent.mouseEnter(container.querySelector('rect[data-index="1"]')!);
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("Feb");
    expect(tip).toHaveTextContent("2026: ฿12M");
    expect(tip).toHaveTextContent("2025: ฿9M");
    fireEvent.mouseLeave(container.querySelector(".pc-demo-chart")!);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("draws no current point where there is no value, and shows a dash for it", () => {
    const { container } = render(<LineChart {...props} />);
    expect(container.querySelectorAll('g[data-series="2026"] circle')).toHaveLength(2);
    expect(container.querySelectorAll('g[data-series="2025"] circle')).toHaveLength(3);
    fireEvent.mouseEnter(container.querySelector('rect[data-index="2"]')!);
    expect(screen.getByRole("tooltip")).toHaveTextContent("2026: –");
  });

  it("picks a month with data by click or keyboard, not a future one", async () => {
    const onPick = vi.fn();
    render(<LineChart {...props} onPick={onPick} />);
    const months = screen.getAllByRole("button");
    expect(months.map((b) => b.getAttribute("aria-label"))).toEqual(["Jan", "Feb"]);
    await user.click(months[1]!);
    months[0]!.focus();
    await user.keyboard("{Enter}");
    expect(onPick.mock.calls).toEqual([[1], [0]]);
  });

  it("shades the selected period's months", () => {
    const { container } = render(<LineChart {...props} band={[1]} />);
    expect(container.querySelectorAll(".pc-demo-chart__band")).toHaveLength(1);
  });
});
