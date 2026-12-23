import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DocumentDrawer } from ".";
import { useLanguage } from "../../../stores/language";
import { dayOf } from "../../dates";
import { formatAmount } from "../../format";
import { lineItems } from "../../mockData";
import type { DemoDoc } from "../../types";

const user = userEventLib.setup();
const INVOICE: DemoDoc = {
  id: 4242, no: "INV-2611-00877", type: "INV", cat: "EXP", party: "Siri Metal Works Co., Ltd.", taxId: "0105512345678",
  prod: "RAW", day: dayOf(2026, 11, 30), amount: 580000, site: "HQ", status: "COMPLETED", exported: false, due: dayOf(2026, 12, 30),
};

function Harness({ onExport = vi.fn() }: { onExport?: (d: DemoDoc) => void }) {
  const [doc, setDoc] = useState<DemoDoc | null>(INVOICE);
  return <DocumentDrawer doc={doc} refDay={dayOf(2026, 11, 30)} onClose={() => setDoc(null)} onExport={onExport} />;
}

beforeEach(() => useLanguage.getState().setLang("en"));

describe("DocumentDrawer (FR-SYS-209)", () => {
  it("adds up and has nothing to edit (AC-FR-SYS-209-01)", async () => {
    render(<Harness />);
    const panel = await screen.findByTestId("demo-document");
    const li = lineItems(INVOICE);
    const cents = (s: string) => Math.round(Number(s.replace(/,/g, "")) * 100);
    const lines = li.items.reduce((s, x) => s + Math.round(x.total * 100), 0);
    const subtotal = cents(panel.querySelector('[data-total="subtotal"]')!.textContent!);
    const vat = cents(panel.querySelector('[data-total="vat"]')!.textContent!);
    expect(lines).toBe(subtotal);
    expect(subtotal + vat).toBe(58_000_000);
    expect(panel.querySelector('[data-total="grand"]')).toHaveTextContent(formatAmount(580000));
    expect(within(panel).getByText("Siri Metal Works Co., Ltd.")).toBeInTheDocument();
    expect(within(panel).getByText("0105512345678")).toBeInTheDocument();
    expect(within(panel).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("radio")).not.toBeInTheDocument();
  });

  it("closes with the close button", async () => {
    render(<Harness />);
    await screen.findByTestId("demo-document");
    // the footer button (the drawer's own X is also named Close)
    const buttons = screen.getAllByRole("button", { name: "Close" });
    await user.click(buttons[buttons.length - 1]!);
    await waitFor(() => expect(screen.queryByTestId("demo-document")).not.toBeInTheDocument());
  });

  it("closes with Esc", async () => {
    render(<Harness />);
    await screen.findByTestId("demo-document");
    // the browser focuses the open drawer, whose dialog takes Esc; jsdom does not move focus
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape", keyCode: 27 });
    await waitFor(() => expect(screen.queryByTestId("demo-document")).not.toBeInTheDocument());
  });

  it("exports the open document", async () => {
    const onExport = vi.fn();
    render(<Harness onExport={onExport} />);
    await user.click(await screen.findByRole("button", { name: "Export this document" }));
    expect(onExport).toHaveBeenCalledWith(INVOICE);
  });
});
