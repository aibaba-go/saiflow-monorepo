import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, DatePicker, Form, Result, Select, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import type { Dayjs } from "dayjs";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorText } from "../components/ErrorText";
import { fieldErrorText, formLevel, requireFields } from "../components/FieldError";
import { Page } from "../components/Page";
import { BANGKOK_DATE_TIME, bangkokDateTime, formatTime, PLAN_NAMES, toBangkokIso } from "../format";
import { useT } from "../i18n";
import { ApiError, hasField } from "../services/errors";
import {
  idParam,
  orgKeys,
  organizations,
  type Reservation,
  type Subscription,
  type SubscriptionBody,
} from "../services/organizations";

/** A tenant's subscriptions and reservations, and setting its subscription (FR-SYS-066).
 * ?kind=organization|personal only labels the page and the way back. */
export function TenantBillingPage() {
  const t = useT();
  const id = idParam(useParams().id);
  const [params] = useSearchParams();
  const kind = params.get("kind") === "personal" ? "personal" : "organization";
  if (id === null) return <Result status="404" title={t("common.notFound")} />;
  return (
    <Page
      name="billing"
      title={t("billing.title", { id })}
      extra={
        kind === "organization" ? (
          <Link to={`/organizations/${id}`}>{t("billing.kind.organization")}</Link>
        ) : (
          <Typography.Text>{t("billing.kind.personal")}</Typography.Text>
        )
      }
    >
      <Space direction="vertical" size="large" style={{ width: "100%" }}>
        <SubscriptionExpiry key={id} id={id} />
        <SubscriptionForm id={id} />
        <History id={id} />
        <Reservations id={id} />
      </Space>
    </Page>
  );
}

function SubscriptionExpiry({ id }: { id: number }) {
  const t = useT();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const queryKey = orgKeys.subscriptionExpiry(id);
  const expiry = useQuery({ queryKey, queryFn: () => organizations.subscriptionExpiry(id) });
  const [original, setOriginal] = useState<{ endsAt: string; subscriptionId: number } | null>(null);
  const [next, setNext] = useState<Dayjs | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const endsAt = expiry.data?.final_ends_at;
  const subscriptionId = expiry.data?.subscription_id;
  const oldDate = original && bangkokDateTime(original.endsAt).format(BANGKOK_DATE_TIME);
  const nextDate = next?.format(BANGKOK_DATE_TIME);
  const fieldError = hasField(error, "ends_at") ? t("billing.expiryInvalid") : undefined;
  const conflict = error instanceof ApiError && (error.code === "expiry_changed" || error.code === "subscription_inactive")
    ? error.code : null;

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey }),
      queryClient.invalidateQueries({ queryKey: orgKeys.subscriptions(id) }),
    ]);
  }

  async function save() {
    if (!original || !next || oldDate === nextDate) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await organizations.setSubscriptionExpiry(id, {
        expected_ends_at: original.endsAt,
        expected_subscription_id: original.subscriptionId,
        ends_at: toBangkokIso(next),
      });
      setOriginal(null);
      queryClient.setQueryData(queryKey, updated);
      void message.success(t("billing.expirySaved"));
      await refresh();
    } catch (e) {
      setError(e);
      if (e instanceof ApiError && e.status === 409) {
        setOriginal(null);
        await refresh();
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card title={t("billing.expiry")} loading={expiry.isPending}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <ErrorText error={expiry.error} />
        {conflict ? <Alert type="warning" showIcon message={t(`billing.${conflict}`)} />
          : <ErrorText error={fieldError ? null : error} />}
        {!expiry.isError && (endsAt ? bangkokDateTime(endsAt).format(BANGKOK_DATE_TIME) : t("billing.expiryNone"))}
        {expiry.data?.editable === false && <Alert type="info" message={t("billing.stripePeriodManaged")} />}
        {original && expiry.data?.editable !== false ? (
          <Form layout="vertical" style={{ maxWidth: 480 }}>
            <Form.Item label={t("billing.expiryNew")} htmlFor="subscription-expiry"
              validateStatus={fieldError ? "error" : undefined} help={fieldError}>
              <DatePicker id="subscription-expiry" showTime format={BANGKOK_DATE_TIME} value={next} disabled={saving}
                status={fieldError ? "error" : undefined} style={{ width: "100%" }} onChange={(value) => {
                  setNext(value);
                  setError(null);
                }} />
            </Form.Item>
            <Space>
              <ConfirmButton type="primary" label={t("billing.expirySave")} title={t("billing.expiryConfirm")}
                description={oldDate && nextDate && t("billing.expiryDates", { old: oldDate, next: nextDate })}
                disabled={saving || !next || oldDate === nextDate} onConfirm={save} />
              <Button autoInsertSpace={false} disabled={saving} onClick={() => {
                setOriginal(null);
                setError(null);
              }}>{t("common.cancel")}</Button>
            </Space>
          </Form>
        ) : endsAt && subscriptionId != null && expiry.data?.editable !== false && !expiry.isError && (
          <Button autoInsertSpace={false} disabled={saving || expiry.isFetching} onClick={() => {
            setOriginal({ endsAt, subscriptionId });
            setNext(bangkokDateTime(endsAt));
            setError(null);
          }}>{t("billing.expiryEdit")}</Button>
        )}
      </Space>
    </Card>
  );
}

function SubscriptionForm({ id }: { id: number }) {
  const t = useT();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [plan, setPlan] = useState<string | undefined>();
  const [period, setPeriod] = useState("month");
  const [startsAt, setStartsAt] = useState<Dayjs | null>(null);
  const [endsAt, setEndsAt] = useState<Dayjs | null>(null);
  const [error, setError] = useState<unknown>(null);

  /** Runs after the confirmation (FR-SYS-073); ConfirmButton keeps it to one at a time. */
  async function save() {
    const missing = requireFields({ plan_code: plan ?? "" });
    if (missing) return setError(missing);
    setError(null);
    const body: SubscriptionBody = { plan_code: plan!, period };
    if (startsAt) body.starts_at = toBangkokIso(startsAt);
    if (endsAt) body.ends_at = toBangkokIso(endsAt);
    try {
      await organizations.setSubscription(id, body);
      void message.success(t("billing.saved"));
    } catch (e) {
      setError(e);
    } finally {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: orgKeys.subscriptions(id) }),
        queryClient.invalidateQueries({ queryKey: orgKeys.subscriptionExpiry(id) }),
      ]);
    }
  }

  const item = (field: string) => {
    const text = fieldErrorText(error, field, t);
    return { validateStatus: text ? ("error" as const) : undefined, help: text };
  };

  return (
    <Card title={t("billing.set")}>
      <Form layout="vertical" style={{ maxWidth: 480 }}>
        <Form.Item label={t("billing.plan")} htmlFor="sub-plan" {...item("plan_code")}>
          <Select
            id="sub-plan"
            value={plan}
            onChange={setPlan}
            options={Object.entries(PLAN_NAMES).map(([value, label]) => ({ value, label }))}
          />
        </Form.Item>
        <Form.Item label={t("billing.period")} htmlFor="sub-period" {...item("period")}>
          <Select
            id="sub-period"
            value={period}
            onChange={setPeriod}
            options={[
              { value: "month", label: t("period.month") },
              { value: "year", label: t("period.year") },
            ]}
          />
        </Form.Item>
        <Form.Item label={t("planApprove.startsAt")} {...item("starts_at")}>
          <DatePicker showTime value={startsAt} onChange={setStartsAt} style={{ width: "100%" }} />
        </Form.Item>
        <Form.Item label={t("planApprove.endsAt")} extra={t("planApprove.hint")} {...item("ends_at")}>
          <DatePicker showTime value={endsAt} onChange={setEndsAt} style={{ width: "100%" }} />
        </Form.Item>
        <Space direction="vertical" style={{ width: "100%" }}>
          <ErrorText error={formLevel(error)} />
          <ConfirmButton type="primary" label={t("billing.save")} title={t("billing.confirmSave")} onConfirm={save} />
        </Space>
      </Form>
    </Card>
  );
}

function History({ id }: { id: number }) {
  const t = useT();
  const list = useQuery({ queryKey: orgKeys.subscriptions(id), queryFn: () => organizations.subscriptions(id) });
  const columns: ColumnsType<Subscription> = [
    { title: t("billing.plan"), key: "plan", render: (_, s) => PLAN_NAMES[s.plan_code] ?? s.plan_code },
    { title: t("billing.period"), key: "period", render: (_, s) => t(`period.${s.period}`) },
    { title: t("col.startsAt"), key: "starts", render: (_, s) => formatTime(s.starts_at) },
    { title: t("col.endsAt"), key: "ends", render: (_, s) => formatTime(s.ends_at) },
    { title: t("col.source"), key: "source", render: (_, s) => t(`source.${s.source}`) },
    {
      title: t("billing.expiryHistory"), key: "expiryChanges", render: (_, s) => s.expiry_changes.map((change) => (
        <div key={change.audit_log_id}>{t("billing.expiryDates", {
          old: bangkokDateTime(change.old_ends_at).format(BANGKOK_DATE_TIME),
          next: bangkokDateTime(change.new_ends_at).format(BANGKOK_DATE_TIME),
        })}</div>
      )),
    },
  ];
  return (
    <Card title={t("billing.history")}>
      <ErrorText error={list.error} />
      <Table<Subscription>
        data-testid="subscription-history"
        rowKey="id"
        loading={list.isPending}
        dataSource={list.data ?? []}
        columns={columns}
        scroll={{ x: true }}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
      />
    </Card>
  );
}

function Reservations({ id }: { id: number }) {
  const t = useT();
  const list = useQuery({ queryKey: orgKeys.reservations(id), queryFn: () => organizations.reservations(id) });
  const columns: ColumnsType<Reservation> = [
    { title: t("col.reference"), dataIndex: "reference" },
    { title: t("col.pages"), dataIndex: "pages" },
    { title: t("col.fromFree"), dataIndex: "from_free" },
    { title: t("col.fromMonthly"), dataIndex: "from_monthly" },
    { title: t("col.month"), key: "month", render: (_, r) => r.month.slice(0, 7) },
    { title: t("col.reservedAt"), key: "reserved", render: (_, r) => formatTime(r.reserved_at) },
    { title: t("col.releasedAt"), key: "released", render: (_, r) => formatTime(r.released_at) },
  ];
  return (
    <Card title={t("billing.reservations")}>
      <ErrorText error={list.error} />
      <Table<Reservation>
        data-testid="reservations"
        rowKey="id"
        loading={list.isPending}
        dataSource={list.data ?? []}
        columns={columns}
        scroll={{ x: true }}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
      />
    </Card>
  );
}
