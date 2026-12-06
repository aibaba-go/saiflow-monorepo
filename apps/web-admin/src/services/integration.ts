import type { components, paths } from "@saiflow/api-client";

import { api, call } from "./api";

type S = components["schemas"];
export type QueryConfig = S["QueryConfig"];
export type QueryConfiguration = S["SyncQueryConfigOut"];
export type OutputColumn = S["OutputColumn"];
export type ChildSpec = S["ChildSpec"];
export type IntegrationApp = S["IntegrationAppOut"];
export type AppCreate = S["IntegrationAppCreateIn"];
export type AppUpdate = S["IntegrationAppUpdateIn"];
export type IntegrationRuntime = S["IntegrationRuntimeOut"];
export type IntegrationLog = S["IntegrationLogOut"];
export type LogsQuery = NonNullable<paths["/api/v1/admin/integration/logs"]["get"]["parameters"]["query"]>;
export type MonitorQuery = NonNullable<paths["/api/v1/admin/integration/monitor"]["get"]["parameters"]["query"]>;

export const integrationKeys = {
  apps: ["integration", "apps"] as const,
  app: (id: number) => ["integration", "app", id] as const,
  logs: ["integration", "logs"] as const,
  monitor: ["integration", "monitor"] as const,
  runtime: ["integration", "runtime"] as const,
  config: (id: number) => ["integration", "config", id] as const,
};

export const integrationApi = {
  publish: (id: number, body: S["SyncRulePublishIn"]) => call(api.POST("/api/v1/admin/sync/rules/{id}/publish", { params: { path: { id } }, body })),
  getQueryConfig: (id: number) => call(api.GET("/api/v1/admin/sync/rules/{id}/query-config", { params: { path: { id } } })),
  saveQueryConfig: (id: number, body: S["SyncQueryConfigIn"]) => call(api.PUT("/api/v1/admin/sync/rules/{id}/query-config", { params: { path: { id } }, body })),
  listApps: () => call(api.GET("/api/v1/admin/integration/apps")),
  createApp: (body: AppCreate) => call(api.POST("/api/v1/admin/integration/apps", { body })),
  getApp: (id: number) => call(api.GET("/api/v1/admin/integration/apps/{id}", { params: { path: { id } } })),
  updateApp: (id: number, body: AppUpdate) => call(api.PUT("/api/v1/admin/integration/apps/{id}", { params: { path: { id } }, body })),
  setAppStatus: (id: number, body: S["IntegrationAppStatusIn"]) => call(api.POST("/api/v1/admin/integration/apps/{id}/status", { params: { path: { id } }, body })),
  rotateSecret: (id: number, body: S["IntegrationAppRotateIn"]) => call(api.POST("/api/v1/admin/integration/apps/{id}/rotate", { params: { path: { id } }, body })),
  listLogs: (query: LogsQuery = {}) => call(api.GET("/api/v1/admin/integration/logs", { params: { query } })),
  monitor: (query: MonitorQuery = {}) => call(api.GET("/api/v1/admin/integration/monitor", { params: { query } })),
  getRuntime: () => call(api.GET("/api/v1/admin/integration/settings/runtime")),
  saveRuntime: (body: S["IntegrationRuntime"]) => call(api.PUT("/api/v1/admin/integration/settings/runtime", { body })),
};
