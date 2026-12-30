/** One document's payments and decisions, and what needs attention (FR-REPORT-026, 028, 031,
 * 032, 038, 041, 043, 044). After every change all figures are read again. */
import type { components } from "@saiflow/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../services/api";
import { dashboardKeys } from "./api";

type Schemas = components["schemas"];
export type BusinessDocument = Schemas["BusinessDocumentOut"];
export type InvoiceLink = Schemas["InvoiceLinkOut"];
export type AttentionGroup = Schemas["AttentionGroupOut"];
export type AttentionItem = Schemas["AttentionItemOut"];
/** exactly one of them */
export type Decision =
  | { direction: "SALES" | "EXPENSE" }
  | { counterparty_id: number }
  | { standalone: boolean }
  | { unpaid: boolean };

const doc = (id: string) => ({ params: { path: { job_id: id } } });
const link = (id: string, key: string) => ({ params: { path: { job_id: id, invoice_no_key: key } } });

export const addPayment = (id: string, paid_on: string, amount: string) =>
  call(api.POST("/api/v1/business-documents/{job_id}/payments", { ...doc(id), body: { paid_on, amount } }));
export const deletePayment = (id: string, payment: number) =>
  call(api.DELETE("/api/v1/business-documents/{job_id}/payments/{payment_id}", { params: { path: { job_id: id, payment_id: payment } } }));
export const confirmLink = (id: string, key: string, paid_on: string, amount: string) =>
  call(api.POST("/api/v1/business-documents/{job_id}/links/{invoice_no_key}/confirm", { ...link(id, key), body: { paid_on, amount } }));
export const ignoreLink = (id: string, key: string) =>
  call(api.POST("/api/v1/business-documents/{job_id}/links/{invoice_no_key}/ignore", link(id, key)));
export const decide = (id: string, body: Decision) => call(api.PATCH("/api/v1/business-documents/{job_id}", { ...doc(id), body }));
export const retryDocument = (id: string) => call(api.POST("/api/v1/business-documents/{job_id}/retry", doc(id)));

const documentKey = (tenant: number, id: string | null) => [...dashboardKeys.all(tenant), "document", id] as const;

export function useDocument(tenant: number, id: string | null) {
  return useQuery({
    queryKey: documentKey(tenant, id),
    queryFn: () => call(api.GET("/api/v1/business-documents/{job_id}", doc(id!))),
    enabled: id !== null,
  });
}

export function useAttention(tenant: number) {
  return useQuery({
    queryKey: [...dashboardKeys.all(tenant), "attention"],
    queryFn: () => call(api.GET("/api/v1/business-dashboards/attention")),
  });
}

/** Run a change, then read every figure of the organization again. */
export function useChange(tenant: number) {
  const queryClient = useQueryClient();
  return async <R>(change: Promise<R>): Promise<R> => {
    try {
      return await change;
    } finally {
      // also after a refusal: somebody else may have changed the document meanwhile
      void queryClient.invalidateQueries({ queryKey: dashboardKeys.all(tenant) });
    }
  };
}
