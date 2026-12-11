import { isMessageKey, type T, type Vars } from "../../i18n";
import type { SyncIssue } from "../../services/sync";

export function issueText(t: T, issue: SyncIssue): { message: string; fix?: string } {
  const key = `sync.issue.${issue.code}`;
  const vars: Vars = Object.fromEntries(Object.entries(issue.params).filter((entry): entry is [string, string | number] => typeof entry[1] === "string" || typeof entry[1] === "number"));
  return { message: isMessageKey(key) ? t(key, vars) : issue.message, ...(issue.fix ? { fix: issue.fix } : {}) };
}
