import { render, screen } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FilterChips } from ".";
import { BarRanking } from "../BarRanking";
import { RecommendationList } from "../RecommendationList";
import { useLanguage } from "../../../stores/language";

const user = userEventLib.setup();
beforeEach(() => useLanguage.getState().setLang("en"));

describe("FilterChips (FR-SYS-208)", () => {
  it("removes one filter or clears them all, and shows nothing without filters", async () => {
    const onRemove = vi.fn();
    const onClear = vi.fn();
    const { rerender, container } = render(<FilterChips chips={[{ key: "prod", label: "Raw material" }, { key: "party", label: "A Co." }]} onRemove={onRemove} onClear={onClear} />);
    await user.click(screen.getByRole("button", { name: "Remove filter Raw material" }));
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onRemove).toHaveBeenCalledWith("prod");
    expect(onClear).toHaveBeenCalledTimes(1);
    rerender(<FilterChips chips={[]} onRemove={onRemove} onClear={onClear} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("BarRanking (FR-SYS-204/205)", () => {
  it("ranks with amounts and shares and selects a counterparty", async () => {
    const onSelect = vi.fn();
    render(<BarRanking title="Top" rows={[["A", 300], ["B", 100]]} total={1000} format={(v) => `฿${v}`} selected="B" onSelect={onSelect} />);
    const a = screen.getByRole("button", { name: /A/ });
    expect(a).toHaveTextContent("฿300");
    expect(a).toHaveTextContent("30%");
    expect(screen.getByRole("button", { name: /B/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(a);
    expect(onSelect).toHaveBeenCalledWith("A");
  });
});

describe("RecommendationList (AC-FR-SYS-206-02)", () => {
  it("shows ticked items as pressed and toggles them", async () => {
    const onToggle = vi.fn();
    render(<RecommendationList items={[{ id: "e1", text: "Compare quotes", sub: "Expected saving" }, { id: "e2", text: "Set an alert" }]} done={{ e1: true }} onToggle={onToggle} />);
    expect(screen.getByRole("button", { name: /Compare quotes/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Set an alert/ })).toHaveAttribute("aria-pressed", "false");
    await user.click(screen.getByRole("button", { name: /Set an alert/ }));
    expect(onToggle).toHaveBeenCalledWith("e2");
  });
});
