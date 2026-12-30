import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { missingFields, ReportMappingForm, type ReportMapping } from "./index";

const field = (path: string, name: string, type = "string") => ({ path, name, names: { th: null }, group_name: "Head", group_names: {}, type });
const mapping: ReportMapping = {
  status: "SUGGESTED",
  revision: 0,
  doc_type: "INVOICE",
  can_edit: true,
  active: true,
  fields: { doc_no: "h.no", doc_date: "h.date", seller_name: "h.seller", buyer_name: "h.buyer" },
  standard_fields: [
    { key: "doc_no", type: "string", required: true },
    { key: "doc_date", type: "date", required: true },
    { key: "delivery_date", type: "date", required: false },
    { key: "seller_name", type: "string", required: true },
    { key: "buyer_name", type: "string", required: true },
    { key: "total_amount", type: "amount", required: true },
  ],
  template_fields: [field("h.no", "No."), field("h.date", "Date", "date"), field("h.seller", "Seller"), field("h.buyer", "Buyer"), field("h.pay", "Pay", "amount")],
};
const user = userEvent.setup({ pointerEventsCheck: 0 });

describe("ReportMappingForm (FR-REPORT-040)", () => {
  it("points at a missing required field, offers only fitting fields, then saves", async () => {
    const onSave = vi.fn();
    render(<ReportMappingForm mapping={mapping} lang="en" saving={false} onSave={onSave} />);
    await user.click(screen.getByRole("button", { name: "Confirm mapping" }));
    expect(await screen.findByText("Choose a field.")).toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
    await user.click(screen.getByRole("combobox", { name: "Total with VAT" }));
    const options = document.querySelectorAll(".ant-select-item-option-content");
    expect([...options].map((o) => o.textContent)).toEqual(["Head › Pay"]); // text cannot be an amount
    await user.click(options[0]!);
    await user.click(screen.getByRole("button", { name: "Confirm mapping" }));
    expect(onSave).toHaveBeenCalledWith("INVOICE", { ...mapping.fields, total_amount: "h.pay" });
  });

  it("not counted needs no fields", async () => {
    const onSave = vi.fn();
    render(<ReportMappingForm mapping={mapping} lang="zh" saving={false} onSave={onSave} />);
    await user.click(screen.getByText("不计入"));
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "确认映射" }));
    expect(onSave).toHaveBeenCalledWith("NONE", {});
  });

  it("a receipt may have only a delivery date", () => {
    const fields = { ...mapping.fields, doc_date: "", total_amount: "h.pay" };
    expect(missingFields(mapping, "RECEIPT", fields)).toEqual(["doc_date"]);
    expect(missingFields(mapping, "RECEIPT", { ...fields, delivery_date: "h.date" })).toEqual([]);
    expect(missingFields(mapping, "INVOICE", { ...fields, delivery_date: "h.date" })).toEqual(["doc_date"]);
  });

  it("read-only, inactive and refused by the server", () => {
    const { rerender } = render(<ReportMappingForm mapping={{ ...mapping, can_edit: false }} lang="en" saving={false} onSave={vi.fn()} />);
    expect(within(screen.getByTestId("report-mapping")).queryByRole("button", { name: "Confirm mapping" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Seller name" })).toBeDisabled();
    rerender(<ReportMappingForm mapping={mapping} lang="en" saving={false} problems={[{ field: "seller_name", code: "unknown" }]} onSave={vi.fn()} />);
    expect(screen.getByText("This field is no longer in the template.")).toBeInTheDocument();
    rerender(<ReportMappingForm mapping={{ ...mapping, active: false }} lang="en" saving={false} onSave={vi.fn()} />);
    expect(screen.getByText("Activate the template first.")).toBeInTheDocument();
  });
});
