import type { components, paths } from "@saiflow/api-client";

import { api, call } from "./api";

type S = components["schemas"];
export type SyncTarget = S["SyncTargetOut"];
export type SyncTargetInput = S["SyncTargetIn"];
export type SyncCheck = S["SyncCheckOut"];
export type SyncRuntime = S["RuntimeSettings"];
export type SyncRule = S["SyncRuleOut"];
export type SyncRuleInput = S["SyncRuleIn"];
export type SyncRuleUpdate = S["SyncRuleUpdateIn"];
export type SyncIssue = S["SyncIssueOut"];
export type SyncSources = S["SyncSourcesOut"];
export type SyncTable = S["TableInfoOut"];
export type SyncEvent = S["SyncEventOut"];
export type SyncDryRun = S["DryRunOut"];
export type SyncSample = S["SyncSampleOut"];
export type RuleQuery = NonNullable<paths["/api/v1/admin/sync/rules"]["get"]["parameters"]["query"]>;
export type EventQuery = NonNullable<paths["/api/v1/admin/sync/events"]["get"]["parameters"]["query"]>;
export type SyncSource = { kind: "field" | "row" | "sys" | "const" | "concat"; path?: string | null; name?: string | null; value?: unknown; parts?: SyncSource[] | null; skip_empty?: boolean };
export type SyncTransform = { op: "trim" | "upper" | "lower" | "replace" | "left" | "prefix" | "suffix" | "map" | "number" | "round" | "date"; find?: string; with?: string; n?: number; text?: string; values?: Record<string, unknown>; else?: "keep" | "null" | Record<string, unknown>; places?: number; order?: "DMY" | "MDY" | "YMD" };
export type SyncColumnMap = { column: string; source: SyncSource; transforms?: SyncTransform[]; default?: unknown; on_error?: "FAIL" | "NULL" };
export type SyncStep = { key: string; name?: string; table: string; mode: "FIELDS" | "SQL"; grain: { kind: "DOCUMENT" | "LINE"; table?: string | null; skip_empty_rows?: boolean; require_column?: string | null }; write?: "REPLACE" | "UPSERT"; link_column?: string | null; row_no_column?: string | null; columns: SyncColumnMap[]; sql?: { write: string; delete: string; delete_before_write: boolean; on_type_error: "FAIL" | "NULL" } | null };
export type SyncConfig = { revoke: "DELETE" | "KEEP"; steps: SyncStep[] };

export const syncKeys = {
  targets: ["sync", "targets"] as const,
  runtime: ["sync", "runtime"] as const,
  rules: ["sync", "rules"] as const,
  events: ["sync", "events"] as const,
  overview: ["sync", "overview"] as const,
};

export const syncApi = {
  listTargets: () => call(api.GET("/api/v1/admin/sync/targets")),
  getTarget: (id: number) => call(api.GET("/api/v1/admin/sync/targets/{id}", { params: { path: { id } } })),
  targetDefaults: () => call(api.GET("/api/v1/admin/sync/targets/defaults")),
  testTarget: (body: SyncTargetInput) => call(api.POST("/api/v1/admin/sync/targets/test", { body })),
  saveTarget: (id: number | undefined, body: SyncTargetInput) => id === undefined
    ? call(api.POST("/api/v1/admin/sync/targets", { body }))
    : call(api.PUT("/api/v1/admin/sync/targets/{id}", { params: { path: { id } }, body })),
  setTargetStatus: (id: number, body: S["SyncTargetStatusIn"]) => call(api.POST("/api/v1/admin/sync/targets/{id}/status", { params: { path: { id } }, body })),
  deleteTarget: (id: number) => call(api.DELETE("/api/v1/admin/sync/targets/{id}", { params: { path: { id } } })),
  getRuntime: () => call(api.GET("/api/v1/admin/sync/settings/runtime")),
  saveRuntime: (body: SyncRuntime) => call(api.PUT("/api/v1/admin/sync/settings/runtime", { body })),
  listTables: (id: number) => call(api.GET("/api/v1/admin/sync/targets/{id}/tables", { params: { path: { id } } })),
  getTable: (id: number, name: string) => call(api.GET("/api/v1/admin/sync/targets/{id}/tables/{name}", { params: { path: { id, name } } })),
  templateSources: (id: number) => call(api.GET("/api/v1/admin/sync/templates/{id}/sources", { params: { path: { id } } })),
  sampleJobs: (id: number) => call(api.GET("/api/v1/admin/sync/templates/{id}/sample-jobs", { params: { path: { id } } })),
  sampleJob: (id: number, job_id: string) => call(api.GET("/api/v1/admin/sync/templates/{id}/sample-jobs/{job_id}", { params: { path: { id, job_id } } })),
  ddlSuggestion: (id: number) => call(api.GET("/api/v1/admin/sync/templates/{id}/ddl-suggestion", { params: { path: { id } } })),
  presets: (body: S["SyncPresetIn"]) => call(api.POST("/api/v1/admin/sync/rules/presets", { body })),
  sqlExample: (body: S["SyncSqlExampleIn"]) => call(api.POST("/api/v1/admin/sync/rules/sql-example", { body })),
  validateRule: (body: S["SyncValidateIn"]) => call(api.POST("/api/v1/admin/sync/rules/validate", { body })),
  previewRule: (body: S["SyncPreviewIn"]) => call(api.POST("/api/v1/admin/sync/rules/preview", { body })),
  dryRun: (body: S["SyncDryRunIn"]) => call(api.POST("/api/v1/admin/sync/rules/dry-run", { body })),
  listRules: (query: RuleQuery = {}) => call(api.GET("/api/v1/admin/sync/rules", { params: { query } })),
  getRule: (id: number) => call(api.GET("/api/v1/admin/sync/rules/{id}", { params: { path: { id } } })),
  saveRule: (id: number | undefined, body: SyncRuleInput | SyncRuleUpdate) => id === undefined
    ? call(api.POST("/api/v1/admin/sync/rules", { body: body as SyncRuleInput }))
    : call(api.PUT("/api/v1/admin/sync/rules/{id}", { params: { path: { id } }, body: body as SyncRuleUpdate })),
  deleteRule: (id: number, revision: number) => call(api.DELETE("/api/v1/admin/sync/rules/{id}", { params: { path: { id }, query: { revision } } })),
  copyRule: (id: number, body: S["SyncRuleCopyIn"]) => call(api.POST("/api/v1/admin/sync/rules/{id}/copy", { params: { path: { id } }, body })),
  setRuleStatus: (id: number, body: S["SyncRuleStatusIn"]) => call(api.POST("/api/v1/admin/sync/rules/{id}/status", { params: { path: { id } }, body })),
  ruleVersions: (id: number) => call(api.GET("/api/v1/admin/sync/rules/{id}/versions", { params: { path: { id } } })),
  backfill: (id: number, body: S["SyncBackfillIn"]) => call(api.POST("/api/v1/admin/sync/rules/{id}/backfill", { params: { path: { id } }, body })),
  listEvents: (query: EventQuery = {}) => call(api.GET("/api/v1/admin/sync/events", { params: { query } })),
  retryEvents: (body: S["SyncEventRetryIn"]) => call(api.POST("/api/v1/admin/sync/events/retry", { body })),
  deleteEvents: (body: S["SyncEventDeleteIn"]) => call(api.POST("/api/v1/admin/sync/events/delete", { body })),
  overview: () => call(api.GET("/api/v1/admin/sync/overview")),
};
