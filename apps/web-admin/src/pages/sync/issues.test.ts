import { expect, it } from "vitest";

import { translate, type T } from "../../i18n";
import type { SyncIssue } from "../../services/sync";
import { issueText } from "./issues";

const t: T = (key, vars) => translate("en", key, vars);
const issue: SyncIssue = { code: "sync_table_missing", location: "steps[0].table", message: "Missing table", fix: "CREATE TABLE po_header (...)" , params: {}, severity: "error", column: null, line: null };

it("prefers translated issue text while preserving the actionable SQL fix", () => {
  expect(issueText(t, issue)).toEqual({ message: "Target table is missing. Create it first or choose an existing table.", fix: issue.fix });
});

it("preserves unknown server issue text instead of hiding new validation codes", () => {
  expect(issueText(t, { ...issue, code: "new_check", message: "DBA must repair this table", fix: null })).toEqual({ message: "DBA must repair this table" });
});
