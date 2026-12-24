import type { components } from "@saiflow/api-client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { useMe } from "../auth/session";
import { api, call } from "../services/api";
import { can } from "../tenants/permissions";
import { useTenant } from "../tenants/useTenant";
import { useTenantChoice } from "../tenants/useCurrentTenant";

export type PaymentOption = components["schemas"]["PaymentOption"];
export type PaymentOrder = components["schemas"]["PaymentOrderOut"];
export type RecurringBilling = components["schemas"]["RecurringBillingOut"];
export type StripeInvoice = components["schemas"]["StripeInvoiceOut"];

export const payments = {
  subscription: () => call(api.GET("/api/v1/billing/payments/subscription")),
  invoices: () => call(api.GET("/api/v1/billing/payments/invoices")),
  syncSubscription: () => call(api.POST("/api/v1/billing/payments/subscription/sync")),
  portal: () => call(api.POST("/api/v1/billing/payments/portal")),
  create: (option: PaymentOption) => call(api.POST("/api/v1/billing/payments", { body: { plan_code: option.plan_code, period: option.period } })),
  list: () => call(api.GET("/api/v1/billing/payments")),
  resume: (id: number) => call(api.POST("/api/v1/billing/payments/{order_id}/resume", { params: { path: { order_id: id } } })),
  cancel: (id: number) => call(api.POST("/api/v1/billing/payments/{order_id}/cancel", { params: { path: { order_id: id } } })),
  recheck: (id: number) => call(api.POST("/api/v1/billing/payments/{order_id}/recheck", { params: { path: { order_id: id } } })),
  result: (sessionId: string) => call(api.GET("/api/v1/billing/payments/result", { params: { query: { session_id: sessionId } } })),
};

export function pendingPayment(order: PaymentOrder): boolean {
  return order.status === "pending" && order.can_resume && Date.parse(order.payment_deadline) > Date.now();
}

export function usePaymentOrders() {
  const { tenant } = useTenant();
  const me = useMe();
  const boundUser = useTenantChoice(s => s.userId);
  const ready = useTenantChoice(s => s.tenants !== null);
  const list = useQuery({
    queryKey: ["payments", tenant?.tenant_id, me.data?.user_id],
    queryFn: ({ signal }) => call(api.GET("/api/v1/billing/payments", { signal })),
    enabled: !!me.data && boundUser === me.data.user_id && ready && can(tenant, "plan_apply"),
    refetchInterval: 30000,
  });
  const [now, setNow] = useState(Date.now);
  const refetch = list.refetch;
  useEffect(() => {
    const deadlines = list.data?.filter(order => order.status === "pending" && Date.parse(order.payment_deadline) > now).map(o => Date.parse(o.payment_deadline)) ?? [];
    if (!deadlines.length) return;
    const timer = window.setTimeout(() => {
      setNow(Date.now());
      void refetch();
    }, Math.max(1, Math.min(...deadlines) - Date.now() + 10));
    return () => window.clearTimeout(timer);
  }, [list.data, now, refetch]);
  return { ...list, data: list.data?.map(order => order.status === "pending" && Date.parse(order.payment_deadline) <= now
    ? { ...order, status: order.billing_mode === "subscription" ? "confirming" as const : "expired" as const, can_resume: false, can_cancel: false } : order) };
}

export function useRecurringBilling() {
  const { tenant } = useTenant();
  const me = useMe();
  const boundUser = useTenantChoice(s => s.userId);
  const ready = useTenantChoice(s => s.tenants !== null);
  return useQuery({
    queryKey: ["recurring-billing", tenant?.tenant_id, me.data?.user_id],
    queryFn: ({ signal }) => call(api.GET("/api/v1/billing/payments/subscription", { signal })),
    enabled: !!me.data && boundUser === me.data.user_id && ready && can(tenant, "plan_apply"),
  });
}

export function usePaymentInvoices() {
  const { tenant } = useTenant();
  const me = useMe();
  const boundUser = useTenantChoice(s => s.userId);
  const ready = useTenantChoice(s => s.tenants !== null);
  return useQuery({
    queryKey: ["payment-invoices", tenant?.tenant_id, me.data?.user_id],
    queryFn: ({ signal }) => call(api.GET("/api/v1/billing/payments/invoices", { signal })),
    enabled: !!me.data && boundUser === me.data.user_id && ready && can(tenant, "plan_apply"),
  });
}

export function paymentAmount(amount: number, currency: string): string {
  const formatter = new Intl.NumberFormat("en-US", { style: "currency", currency: currency.toUpperCase() });
  const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
  return `${formatter.format(amount / 10 ** digits)} ${currency.toUpperCase()}`;
}
