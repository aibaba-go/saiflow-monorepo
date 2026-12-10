import type { components } from "@saiflow/api-client";

import { api, call } from "../../services/api";

export type PaymentOption = components["schemas"]["PaymentOption"];
export type PaymentOrder = components["schemas"]["PaymentOrderOut"];

export const payments = {
  create: (option: PaymentOption) => call(api.POST("/api/v1/billing/payments", { body: { plan_code: option.plan_code, period: option.period } })),
  list: () => call(api.GET("/api/v1/billing/payments")),
  result: (sessionId: string) => call(api.GET("/api/v1/billing/payments/result", { params: { query: { session_id: sessionId } } })),
};

export function paymentAmount(amount: number, currency: string): string {
  const code = currency.toUpperCase();
  const formatter = new Intl.NumberFormat("en-US", { style: "currency", currency: code });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return `${formatter.format(amount / 10 ** digits)} ${code}`;
}
