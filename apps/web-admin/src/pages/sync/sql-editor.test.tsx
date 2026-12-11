import { screen, waitFor } from "@testing-library/react";
import { App } from "antd";
import { useState } from "react";
import { beforeEach, expect, it } from "vitest";

import type { SyncConfig, SyncIssue, SyncStep } from "../../services/sync";
import { useLanguage } from "../../stores/language";
import { signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { SqlStepEditor } from "./SqlStepEditor";
import { StepEditor } from "./StepEditor";

const prefix = "/api/v1/admin/sync";
const step: SyncStep = { key: "header", name: "Header", table: "po_header", mode: "SQL", grain: { kind: "DOCUMENT" }, columns: [], link_column: "saiflow_job_id", sql: { write: "INSERT INTO po_header SELECT * FROM src_document", delete: "DELETE FROM po_header WHERE saiflow_job_id = :sys.job_id", delete_before_write: true, on_type_error: "FAIL" } };
const views = [{ name: "src_document", columns: [{ name: "header__po_no", source: "header.po_no", type: "text" }, { name: "sys__job_id", source: "sys.job_id", type: "text" }] }];
const sample = { values: { "header.po_no": "PO-001" }, sys: { job_id: "job-1" }, views: [{ ...views[0]!, rows: [["PO-001", "job-1"]] }] };
function Editor({ issues = [], integrated = false }: { issues?: SyncIssue[]; integrated?: boolean }) {
  const [config, setConfig] = useState<SyncConfig>({ revoke: "DELETE", steps: [step] });
  return <>{integrated ? <StepEditor config={config} onChange={setConfig} targetId={1} templateId={3} issues={issues} /> : <SqlStepEditor step={config.steps[0]!} views={views} sample={sample} targetId={1} templateId={3} issues={issues} onChange={value => setConfig({ ...config, steps: [value] })} />}<output data-testid="draft">{JSON.stringify(config)}</output></>;
}
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({ [`GET ${prefix}/templates/3/sources`]: () => json(200, { fields: [], tables: [], sys: [], views }), [`GET ${prefix}/templates/3/sample-jobs`]: () => json(200, { items: [] }), [`GET ${prefix}/targets/1/tables`]: () => json(200, { items: [{ name: "po_header", column_count: 2 }] }), [`GET ${prefix}/targets/1/tables/po_header`]: () => json(200, { name: "po_header", columns: [], uniques: [] }), [`POST ${prefix}/rules/validate`]: () => json(200, { errors: [], warnings: [] }), ...extra });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });
function render(ui: React.ReactNode) { return renderWithProviders(<App>{ui}</App>); }

it("generated example fills both SQL editors and the latest draft is validated", async () => {
  const write = "INSERT INTO po_header (saiflow_job_id, po_no) SELECT sys_job_id, header_po_no FROM src_document";
  const deletion = "DELETE FROM po_header WHERE saiflow_job_id = :sys.job_id";
  const api = setup({ [`POST ${prefix}/rules/sql-example`]: () => json(200, { write, delete: deletion }) });
  render(<Editor integrated />);
  await userEvent.click(await screen.findByRole("button", { name: "Generate example SQL" }));
  expect(await screen.findByRole("textbox", { name: "Write SQL" })).toHaveTextContent(write);
  expect(screen.getByRole("textbox", { name: "Delete SQL" })).toHaveTextContent(deletion);
  await waitFor(async () => expect((await api.bodies(`POST ${prefix}/rules/validate`)).at(-1)).toEqual(expect.objectContaining({ config: expect.objectContaining({ steps: [expect.objectContaining({ sql: expect.objectContaining({ write, delete: deletion }) })] }) })));
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
});

it("clicking a built-in view column inserts its name at the editor cursor", async () => {
  setup(); render(<Editor />);
  const editor = await screen.findByRole("textbox", { name: "Write SQL" });
  await userEvent.click(editor);
  await userEvent.keyboard("{End}");
  await userEvent.click(screen.getByRole("button", { name: "header__po_no" }));
  expect(JSON.parse(screen.getByTestId("draft").textContent!).steps[0].sql.write).toContain("src_document.header__po_no");
  expect(screen.getByText("src_document")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "View sample data" }));
  expect(await screen.findByRole("dialog")).toHaveTextContent("PO-001");
});

it("server SQL error includes its line, column and suggested fix", async () => {
  setup(); render(<Editor issues={[{ code: "sync_sql_view_unknown", location: "steps[0].sql.write", message: "Unknown source view", fix: "Use src_document", params: {}, line: 1, column: 28, severity: "error" }]} />);
  expect(await screen.findByText("Unknown source view")).toBeInTheDocument();
  expect(screen.getByText("Line 1, column 28")).toBeInTheDocument();
  expect(screen.getByText("Use src_document")).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "Write SQL" })).toHaveAttribute("aria-invalid", "true");
});

it("header snippet uses the actual catalog view and system column aliases", async () => {
  setup(); render(<Editor />);
  await userEvent.click(screen.getByRole("button", { name: "Insert SQL snippet" }));
  await userEvent.click(await screen.findByText("Insert header row"));
  expect(JSON.parse(screen.getByTestId("draft").textContent!).steps[0].sql.write).toContain('SELECT "sys__job_id" FROM "src_document"');
});

it("delete-before-write switch explains both choices", async () => {
  setup(); render(<Editor />);
  expect(screen.getByText(/Runs Delete SQL before every write/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("switch", { name: "Execute Delete SQL before writing" }));
  expect(screen.getByText(/Delete SQL still runs when official data is revoked/)).toBeInTheDocument();
  expect(JSON.parse(screen.getByTestId("draft").textContent!).steps[0].sql.delete_before_write).toBe(false);
});
