import type { components } from "@saiflow/api-client";

import { api, call } from "./api";

export type PaymentOrder = components["schemas"]["AdminPaymentOrderOut"];
export type PaymentLink = components["schemas"]["PaymentLinkOut"];
export type PaymentStatus = PaymentOrder["status"];
export const paymentStatuses: PaymentStatus[] = ["pending", "confirming", "activated", "failed", "expired", "cancelled", "needs_attention", "resolved"];
export const paymentKeys = { links: ["payment-links"] as const, orders: ["payment-orders"] as const };
export const payments = {
  config: () => call(api.GET("/api/v1/admin/payment-links")),
  configure: (code: string, period: string, url: string | null) => call(api.PUT("/api/v1/admin/plans/{code}/payment-links/{period}", { params: { path: { code, period } }, body: { url } })),
  list: (status?: PaymentStatus) => call(api.GET("/api/v1/admin/payment-orders", { params: { query: { status } } })),
  recheck: (id: number) => call(api.POST("/api/v1/admin/payment-orders/{order_id}/recheck", { params: { path: { order_id: id } } })),
  cancel: (id: number) => call(api.POST("/api/v1/admin/payment-orders/{order_id}/cancel", { params: { path: { order_id: id } } })),
  resolve: (id: number, note: string) => call(api.POST("/api/v1/admin/payment-orders/{order_id}/resolve", { params: { path: { order_id: id } }, body: { note } })),
};

export function paymentAmount(amount: number, currency: string): string {
  const formatter = new Intl.NumberFormat("en-US", { style: "currency", currency: currency.toUpperCase() });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return `${formatter.format(amount / 10 ** digits)} ${currency.toUpperCase()}`;
}
