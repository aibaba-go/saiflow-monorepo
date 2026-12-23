import { render, screen, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TransactionTable } from ".";
import { useLanguage } from "../../../stores/language";
import { dayOf } from "../../dates";
import { MORE_ROWS, PAGE_SIZE } from "../../store";
import type { DemoDoc } from "../../types";

const user = userEventLib.setup();

function doc(i: number, over: Partial<DemoDoc> = {}): DemoDoc {
  return {
    id: i, no: `PO-2611-${String(i).padStart(5, "0")}`, type: "PO", cat: "EXP", party: `Supplier ${i}`, taxId: "0100000000001",
    prod: "RAW", day: dayOf(2026, 11, 30) - i, amount: 1000 + i, site: "HQ", status: "COMPLETED", exported: false,
    poStatus: "PARTIAL", due: dayOf(2026, 12, 30), ...over,
  };
}

function Harness({ rows, onView = vi.fn(), onDownload = vi.fn() }: { rows: DemoDoc[]; onView?: () => void; onDownload?: () => void }) {
  const [limit, setLimit] = useState(PAGE_SIZE);
  return <TransactionTable rows={rows} limit={limit} refDay={dayOf(2026, 11, 30)} partyLabel="Supplier" onShowMore={() => setLimit((l) => l + MORE_ROWS)} onView={onView} onDownload={onDownload} />;
}

const bodyRows = () => within(screen.getByTestId("demo-transactions")).getAllByRole("row").slice(1);

beforeEach(() => useLanguage.getState().setLang("en"));

describe("TransactionTable (FR-SYS-206)", () => {
  it("shows 8 of 70 purchase orders, then 18 after Show more (AC-FR-SYS-206-01)", async () => {
    render(<Harness rows={Array.from({ length: 70 }, (_, i) => doc(i + 1))} />);
    expect(bodyRows()).toHaveLength(8);
    expect(screen.getByText("Showing 8 of 70")).toBeInTheDocument();
    expect(within(bodyRows()[0]!).getByText("Partial")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(bodyRows()).toHaveLength(18);
    expect(screen.getByText("Showing 18 of 70")).toBeInTheDocument();
  });

  it("hides Show more when every row is shown, and says when none match", () => {
    const { unmount } = render(<Harness rows={[doc(1)]} />);
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
    unmount();
    render(<Harness rows={[]} />);
    expect(screen.getByText("No documents match these filters.")).toBeInTheDocument();
  });

  it("shows a credit note as negative, a sales invoice's payment and other workflow states", () => {
    render(<Harness rows={[
      doc(1, { type: "CN", no: "CN-1", amount: 4500.5, poStatus: undefined }),
      doc(2, { type: "INV", no: "INV-1", cat: "SAL", poStatus: undefined, day: dayOf(2026, 10, 1), due: dayOf(2026, 10, 31), paidDay: Infinity }),
      doc(3, { type: "GRN", no: "GRN-1", poStatus: undefined, status: "REVIEW" }),
    ]} />);
    const [cn, inv, grn] = bodyRows();
    expect(within(cn!).getByText("−4,500.50")).toBeInTheDocument();
    expect(within(cn!).getByText("Completed")).toBeInTheDocument();
    expect(within(inv!).getByText("Overdue")).toBeInTheDocument();
    expect(within(grn!).getByText("In review")).toBeInTheDocument();
  });

  it("opens and downloads a row", async () => {
    const onView = vi.fn();
    const onDownload = vi.fn();
    render(<Harness rows={[doc(1)]} onView={onView} onDownload={onDownload} />);
    await user.click(screen.getByRole("button", { name: "PO-2611-00001" }));
    await user.click(screen.getByRole("button", { name: "View PO-2611-00001" }));
    await user.click(screen.getByRole("button", { name: "Download PO-2611-00001" }));
    expect(onView).toHaveBeenCalledTimes(2);
    expect(onDownload).toHaveBeenCalledTimes(1);
  });
});
