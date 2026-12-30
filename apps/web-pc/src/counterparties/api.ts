/** The supplier and customer directory (FR-REPORT-042), keyed by organization. */
import type { components } from "@saiflow/api-client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api, call } from "../services/api";

export type Counterparty = components["schemas"]["CounterpartyOut"];
export type CounterpartyIn = components["schemas"]["CounterpartyIn"];

export interface CounterpartyQuery {
  q?: string;
  role?: "supplier" | "customer";
  without_tax_id?: boolean;
  page: number;
  page_size: number;
}

const one = (id: number) => ({ params: { path: { counterparty_id: id } } });

export const counterpartyKey = (tenant: number) => ["counterparties", tenant] as const;

export function useCounterparties(tenant: number, query: CounterpartyQuery, enabled = true) {
  return useQuery({
    queryKey: [...counterpartyKey(tenant), query],
    queryFn: () => call(api.GET("/api/v1/counterparties", { params: { query } })),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export const createCounterparty = (body: CounterpartyIn) => call(api.POST("/api/v1/counterparties", { body }));
export const saveCounterparty = (id: number, body: CounterpartyIn) =>
  call(api.PUT("/api/v1/counterparties/{counterparty_id}", { ...one(id), body }));
export const deleteCounterparty = (id: number) => call(api.DELETE("/api/v1/counterparties/{counterparty_id}", one(id)));
export const mergeCounterparty = (into: number, source_id: number) =>
  call(api.POST("/api/v1/counterparties/{counterparty_id}/merge", { ...one(into), body: { source_id } }));
