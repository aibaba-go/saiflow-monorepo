import { screen, waitFor, within } from "@testing-library/react";
import { App } from "antd";
import { useState } from "react";
import { beforeEach, expect, it } from "vitest";

import type { SyncConfig, SyncSources, SyncStep, SyncTable } from "../../services/sync";
import { useLanguage } from "../../stores/language";
import { signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { FieldMappingTable } from "./FieldMappingTable";
import { StepEditor } from "./StepEditor";
import { RuleWizard } from "./RuleWizard";

const prefix = "/api/v1/admin/sync";
const sources: SyncSources = { fields: [{ path: "header.po_no", group: "header", key: "po_no", name: "Order number", type: "text" }, { path: "header.total_amount", group: "header", key: "total_amount", name: "Total", type: "number" }], tables: [], sys: [{ name: "job_id", path: "sys.job_id", type: "text" }], views: [] };
const table: SyncTable = { name: "po_header", columns: [{ name: "saiflow_job_id", data_type: "text", nullable: false, has_default: false }, { name: "po_no", data_type: "varchar", nullable: false, has_default: false }, { name: "total_amount", data_type: "numeric", nullable: true, has_default: false, precision: 14, scale: 2 }, { name: "unknown", data_type: "integer", nullable: false, has_default: false }], uniques: [["saiflow_job_id"]] };
const step: SyncStep = { key: "header", name: "Header", table: "po_header", mode: "FIELDS", grain: { kind: "DOCUMENT" }, write: "REPLACE", link_column: "saiflow_job_id", columns: [{ column: "saiflow_job_id", source: { kind: "sys", name: "job_id" } }] };
const sample = { values: { "header.po_no": "PO-001", "header.total_amount": "฿1,234.505" }, sys: { job_id: "job-1" }, views: [] };
function Mapping({ initial = step }: { initial?: SyncStep }) {
  const [draft, setDraft] = useState(initial);
  return <><FieldMappingTable step={draft} table={table} sources={sources} sample={sample} onChange={setDraft} templateId={3} jobId="job-1" /><output data-testid="config">{JSON.stringify(draft)}</output></>;
}
function Editor() {
  const [config, setConfig] = useState<SyncConfig>({ revoke: "DELETE", steps: [step, { ...step, key: "second", name: "Second" }] });
  return <><StepEditor config={config} onChange={setConfig} targetId={1} templateId={3} issues={[]} /><output data-testid="config">{JSON.stringify(config)}</output></>;
}
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({ [`GET ${prefix}/templates/3/sources`]: () => json(200, sources), [`GET ${prefix}/targets/1/tables`]: () => json(200, { items: [{ name: table.name, column_count: 4 }] }), [`GET ${prefix}/targets/1/tables/po_header`]: () => json(200, table), [`GET ${prefix}/templates/3/sample-jobs`]: () => json(200, { items: [] }), [`POST ${prefix}/rules/validate`]: () => json(200, { errors: [], warnings: [] }), [`POST ${prefix}/rules/preview`]: () => json(200, { steps: [{ key: "header", rows: [] }] }), ...extra });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });
function render(ui: React.ReactNode) { return renderWithProviders(<App>{ui}</App>); }

it("auto-match fills same-name columns without saving or replacing existing mappings", async () => {
  const api = setup(); render(<Mapping />);
  await userEvent.click(screen.getByRole("button", { name: "Auto-match by name" }));
  const draft = JSON.parse(screen.getByTestId("config").textContent!);
  expect(draft.columns).toEqual([{ column: "saiflow_job_id", source: { kind: "sys", name: "job_id" } }, { column: "po_no", source: { kind: "field", path: "header.po_no" } }, { column: "total_amount", source: { kind: "field", path: "header.total_amount" } }]);
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
});

it("shows currency raw values, rounded numeric preview and integer failure reason", async () => {
  setup({ [`POST ${prefix}/rules/preview`]: () => json(200, { steps: [{ key: "header", rows: [[{ column: "total_amount", raw: "฿1,234.505", value: "1234.51", error: null }, { column: "unknown", raw: "฿1,234.505", value: null, error: "not_integer" }]] }] }) });
  render(<Mapping initial={{ ...step, columns: [...step.columns, { column: "total_amount", source: { kind: "field", path: "header.total_amount" }, transforms: [{ op: "number" }] }, { column: "unknown", source: { kind: "field", path: "header.total_amount" }, transforms: [{ op: "number" }] }] }} />);
  expect(await screen.findByText("1234.51")).toBeInTheDocument();
  expect(screen.getAllByText("฿1,234.505").length).toBeGreaterThan(0);
  expect(screen.getByText("not_integer")).toBeInTheDocument();
});

it("concat parts remain editable and show the server's live joined value", async () => {
  setup({ [`POST ${prefix}/rules/preview`]: () => json(200, { steps: [{ key: "header", rows: [[{ column: "po_no", raw: "PO-001 / first", value: "PO-001 / first", error: null }]] }] }) });
  render(<Mapping initial={{ ...step, columns: [...step.columns, { column: "po_no", source: { kind: "concat", parts: [{ kind: "field", path: "header.po_no" }, { kind: "const", value: " / first" }], skip_empty: true } }] }} />);
  expect(await screen.findByText("PO-001 / first")).toBeInTheDocument();
  const value = screen.getByLabelText("Constant part 2");
  await userEvent.clear(value); await userEvent.type(value, " / second");
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns[1].source.parts[1].value).toBe(" / second");
});

it("numeric transformation menu recommends cleanup with an example", async () => {
  setup(); render(<Mapping initial={{ ...step, columns: [...step.columns, { column: "total_amount", source: { kind: "field", path: "header.total_amount" } }] }} />);
  const row = screen.getByText("total_amount").closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: "Add transform" }));
  expect(await screen.findByText(/recommended.*฿1,234.505/)).toBeInTheDocument();
  await userEvent.click(screen.getByText(/recommended.*฿1,234.505/));
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns.find((c: { column: string }) => c.column === "total_amount").transforms).toEqual([{ op: "number" }]);
});

it("required unmapped columns are marked and only-mapped filter hides them", async () => {
  setup(); render(<Mapping />);
  const row = screen.getByText("unknown").closest("tr")!;
  expect(within(row).getByText("Required — unmapped")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: "Only mapped columns" }));
  expect(screen.queryByText("unknown")).toBeNull();
  expect(screen.getByText("saiflow_job_id")).toBeInTheDocument();
});

it("upsert without a unique key shows the server ALTER TABLE fix", async () => {
  setup({ [`POST ${prefix}/rules/validate`]: () => json(200, { errors: [{ code: "sync_unique_missing", location: "steps[0].write", message: "No unique key for upsert", fix: "ALTER TABLE po_header ADD UNIQUE (saiflow_job_id)", params: {}, line: null, column: null, severity: "error" }], warnings: [] }) });
  render(<Editor />);
  expect(await screen.findByText("ALTER TABLE po_header ADD UNIQUE (saiflow_job_id)")).toBeInTheDocument();
});

it("saving a valid two-step rule succeeds", async () => {
  const config: SyncConfig = { revoke: "DELETE", steps: [step, { ...step, key: "second", name: "Second" }] };
  const rule = { id: 7, name: "Two-step PO", target_id: 1, template_id: 3, tenant_id: null, status: "ACTIVE", version: 1, revision: 4, config };
  const api = setup({
    [`GET ${prefix}/targets`]: () => json(200, { items: [{ id: 1, name: "Output", status: "ENABLED", last_check: { ok: true } }] }),
    "GET /api/v1/admin/templates": () => json(200, { items: [{ id: 3, name: "PO", current_version: { id: 1, version: 1 } }] }),
    [`GET ${prefix}/rules/7`]: () => json(200, rule),
    [`PUT ${prefix}/rules/7`]: () => json(200, { ...rule, revision: 5, version: 2 }),
  });
  render(<RuleWizard ruleId={7} />);
  await screen.findByText(/Step 2 · Second/);
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Save and enable" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/rules/7`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/rules/7`)).toEqual([expect.objectContaining({ config, status: "ACTIVE", revision: 4 })]);
});

it("constant value-map fallback is preserved and editable", async () => {
  setup(); render(<Mapping initial={{ ...step, columns: [...step.columns, { column: "po_no", source: { kind: "field", path: "header.po_no" }, transforms: [{ op: "map", values: { A: "Alpha" }, else: { value: 0 } }] }] }} />);
  await userEvent.click(screen.getByText("Value mapping"));
  const fallback = await screen.findByRole("textbox", { name: "Fallback JSON value" });
  expect(fallback).toHaveValue("0");
  await userEvent.clear(fallback); await userEvent.type(fallback, "2");
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns[1].transforms[0].else).toEqual({ value: 2 });
  await userEvent.clear(fallback); await userEvent.type(fallback, "invalid");
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns[1].transforms[0].else).toEqual({ value: 2 });
});

it.each([
  { lang: "en" as const, placeholder: "Choose a source", group: "Header fields" },
  { lang: "zh" as const, placeholder: "选择字段来源", group: "表头字段" },
])("$lang identifies and maps an unmapped field source", async ({ lang, placeholder, group }) => {
  useLanguage.getState().setLang(lang);
  setup(); render(<Mapping />);
  await userEvent.click(screen.getAllByText(placeholder)[0]!);
  await userEvent.click(await screen.findByText(group));
  await userEvent.click(await screen.findByText("Order number · header.po_no · PO-001"));
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns).toContainEqual({ column: "po_no", source: { kind: "field", path: "header.po_no" } });
});

it.each([
  { lang: "en" as const, transform: "Parse date", label: "Date format order" },
  { lang: "zh" as const, transform: "日期解析", label: "日期格式顺序" },
])("$lang exposes a date-format control that changes the saved transformation", async ({ lang, transform, label }) => {
  useLanguage.getState().setLang(lang);
  setup(); render(<Mapping initial={{ ...step, columns: [...step.columns, { column: "po_no", source: { kind: "field", path: "header.po_no" }, transforms: [{ op: "date", order: "DMY" }] }] }} />);
  await userEvent.click(screen.getByText(transform));
  await userEvent.click(await screen.findByRole("combobox", { name: label }));
  await userEvent.click(await screen.findByText("MDY", { selector: ".ant-select-item-option-content" }));
  expect(JSON.parse(screen.getByTestId("config").textContent!).columns[1].transforms[0]).toEqual({ op: "date", order: "MDY" });
});

it("steps can be added, removed and reordered without persistence", async () => {
  const api = setup(); render(<Editor />);
  const second = (await screen.findByText(/Step 2 · Second/)).closest(".ant-card")!;
  await userEvent.click(within(second as HTMLElement).getByRole("button", { name: "Move up" }));
  expect(JSON.parse(screen.getByTestId("config").textContent!).steps[0].key).toBe("second");
  await userEvent.click(screen.getByRole("button", { name: "Add step" }));
  expect(JSON.parse(screen.getByTestId("config").textContent!).steps).toHaveLength(3);
  const newCard = screen.getByText(/Step 3 ·/).closest(".ant-card")!;
  await userEvent.click(within(newCard as HTMLElement).getByRole("button", { name: "Remove step" }));
  expect(JSON.parse(screen.getByTestId("config").textContent!).steps).toHaveLength(2);
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
});
