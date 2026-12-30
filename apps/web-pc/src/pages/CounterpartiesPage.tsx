import { useQueryClient } from "@tanstack/react-query";
import { App, Button, Checkbox, Form, Input, Modal, Result, Segmented, Select, Space, Table, Tag } from "antd";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorText } from "../components/ErrorText";
import { Page } from "../components/Page";
import {
  counterpartyKey,
  createCounterparty,
  deleteCounterparty,
  mergeCounterparty,
  saveCounterparty,
  useCounterparties,
  type Counterparty,
} from "../counterparties/api";
import { DashboardGate } from "../dashboards/DashboardFrame";
import { dashboardKeys } from "../dashboards/api";
import { useSubmit } from "../hooks/useSubmit";
import { useT } from "../i18n";
import { ApiError, errorMessage } from "../services/errors";
import { can } from "../tenants/permissions";
import type { CurrentTenant } from "../tenants/useCurrentTenant";

const PAGE = 20;
type Role = "supplier" | "customer";

/** Add or change one company; `null` = a new one. */
function EditDialog({ party, onClose, onSaved }: { party: Counterparty | null; onClose: () => void; onSaved: () => void }) {
  const t = useT();
  const [name, setName] = useState(party?.name ?? "");
  const [taxId, setTaxId] = useState(party?.tax_id ?? "");
  const [roles, setRoles] = useState<Role[]>(party ? [...(party.is_supplier ? ["supplier" as const] : []), ...(party.is_customer ? ["customer" as const] : [])] : []);
  const [names, setNames] = useState<string[]>(party?.other_names ?? []);
  const [taxIds, setTaxIds] = useState<string[]>(party?.other_tax_ids ?? []);
  const [error, setError] = useState<unknown>(null);
  const save = useSubmit(async () => {
    const bad = [
      ...(name.trim() ? [] : ["name"]),
      ...(!taxId.trim() || /^\d{13}$/.test(taxId.trim()) ? [] : ["tax_id"]),
      ...(roles.length ? [] : ["is_supplier"]),
    ];
    setError(bad.length ? new ApiError(422, "validation_error", bad) : null);
    if (bad.length) return;
    const body = {
      name: name.trim(), tax_id: taxId.trim() || null, is_supplier: roles.includes("supplier"), is_customer: roles.includes("customer"),
      other_names: names, other_tax_ids: taxIds,
    };
    try {
      await (party ? saveCounterparty(party.id, body) : createCounterparty(body));
      onSaved();
    } catch (e) {
      setError(e);
    }
  });
  const problem = (field: string) => {
    if (!(error instanceof ApiError) || !error.fields.includes(field)) return {};
    const text =
      error.code === "counterparty_tax_id_taken" ? t("cp.taxTaken", { name: String(error.details?.name ?? "") })
      : field === "name" ? t("field.required")
      : field === "is_supplier" ? t("cp.needRole")
      : t("cp.badTaxId");
    return { validateStatus: "error" as const, help: text };
  };
  return (
    <Modal open title={t(party ? "cp.edit" : "cp.add")} okText={t("common.save")} cancelText={t("common.cancel")} confirmLoading={save.pending} onOk={() => void save.run()} onCancel={onClose} destroyOnHidden>
      <Form layout="vertical">
        <Form.Item label={t("cp.name")} htmlFor="cp-name" {...problem("name")}>
          <Input id="cp-name" value={name} maxLength={300} onChange={(e) => setName(e.target.value)} />
        </Form.Item>
        <Form.Item label={t("cp.taxId")} htmlFor="cp-tax" extra={t("cp.taxIdHint")} {...problem("tax_id")}>
          <Input id="cp-tax" value={taxId} inputMode="numeric" maxLength={20} onChange={(e) => setTaxId(e.target.value)} />
        </Form.Item>
        <Form.Item label={t("cp.roles")} {...problem("is_supplier")}>
          <Checkbox.Group<Role> value={roles} onChange={setRoles} options={[{ value: "supplier", label: t("cp.supplier") }, { value: "customer", label: t("cp.customer") }]} />
        </Form.Item>
        <Form.Item label={t("cp.otherNames")} extra={t("cp.otherNamesHint")} {...problem("other_names")}>
          <Select mode="tags" open={false} suffixIcon={null} aria-label={t("cp.otherNames")} value={names} onChange={setNames} />
        </Form.Item>
        {taxIds.length > 0 && (
          <Form.Item label={t("cp.otherTaxIds")} extra={t("cp.otherTaxIdsHint")} {...problem("other_tax_ids")}>
            <Select mode="multiple" open={false} suffixIcon={null} aria-label={t("cp.otherTaxIds")} value={taxIds} onChange={setTaxIds} />
          </Form.Item>
        )}
        {!(error instanceof ApiError && error.fields.length) && <ErrorText error={error} />}
      </Form>
    </Modal>
  );
}

/** Put another entry into this one; asks before it happens, since it cannot be undone. */
function MergeDialog({ tenant, into, onClose, onMerged }: { tenant: number; into: Counterparty; onClose: () => void; onMerged: () => void }) {
  const t = useT();
  const [q, setQ] = useState("");
  const [source, setSource] = useState<Counterparty | null>(null);
  const [error, setError] = useState<unknown>(null);
  const found = useCounterparties(tenant, { q, page: 1, page_size: 20 });
  const items = (found.data?.items ?? []).filter((p) => p.id !== into.id);
  const merge = useSubmit(async () => {
    if (!source) return;
    setError(null);
    try {
      await mergeCounterparty(into.id, source.id);
      onMerged();
    } catch (e) {
      setError(e);
    }
  });
  return (
    <Modal open title={t("cp.mergeTitle", { name: into.name })} okText={t("cp.merge")} cancelText={t("common.cancel")} okButtonProps={{ danger: true, disabled: !source }} confirmLoading={merge.pending} onOk={() => void merge.run()} onCancel={onClose} destroyOnHidden>
      <Space direction="vertical" style={{ width: "100%" }}>
        <Select<number>
          showSearch
          filterOption={false}
          onSearch={setQ}
          style={{ width: "100%" }}
          aria-label={t("cp.mergeWhich")}
          placeholder={t("cp.mergeWhich")}
          value={source?.id}
          loading={found.isFetching}
          onChange={(id) => setSource(items.find((p) => p.id === id) ?? null)}
          options={items.map((p) => ({ value: p.id, label: p.tax_id ? `${p.name} · ${p.tax_id}` : p.name }))}
        />
        {source && <p>{t("cp.mergeBody", { source: source.name, n: source.documents, target: into.name })}</p>}
        <ErrorText error={error} />
      </Space>
    </Modal>
  );
}

function Directory({ tenant }: { tenant: CurrentTenant }) {
  const t = useT();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const id = tenant.tenant_id;
  const [params] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [role, setRole] = useState<Role | "all">("all");
  const [missing, setMissing] = useState(false);
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Counterparty | "new" | null>(null);
  const [merging, setMerging] = useState<Counterparty | null>(null);
  const query = useCounterparties(id, { q, ...(role === "all" ? {} : { role }), ...(missing ? { without_tax_id: true } : {}), page, page_size: PAGE });
  const total = query.data?.total;
  useEffect(() => {
    // the last company of the last page was merged or deleted
    if (total !== undefined && !query.isPlaceholderData && page > 1 && (page - 1) * PAGE >= total) setPage(Math.max(Math.ceil(total / PAGE), 1));
  }, [total, query.isPlaceholderData, page]);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: counterpartyKey(id) });
    void queryClient.invalidateQueries({ queryKey: dashboardKeys.all(id) });
  };
  const done = (text: Parameters<typeof t>[0]) => {
    setEditing(null);
    setMerging(null);
    refresh();
    void message.success(t(text));
  };
  const edit = !!query.data?.can_edit;
  return (
    <Page
      name="counterparties"
      title={t("nav.counterparties")}
      description={t("cp.desc")}
      extra={edit && <Button type="primary" onClick={() => setEditing("new")}>{t("cp.add")}</Button>}
    >
      <section className="pc-panel" aria-label={t("nav.counterparties")}>
        <div className="pc-panel__body" style={{ paddingTop: 20 }}>
          <Space wrap style={{ marginBottom: 12 }}>
            <Input.Search allowClear aria-label={t("cp.search")} placeholder={t("cp.search")} defaultValue={q} onSearch={(v) => { setQ(v.trim()); setPage(1); }} style={{ width: 280 }} />
            <Segmented<Role | "all"> value={role} onChange={(v) => { setRole(v); setPage(1); }} options={[{ value: "all", label: t("cp.all") }, { value: "supplier", label: t("cp.suppliers") }, { value: "customer", label: t("cp.customers") }]} />
            <Checkbox checked={missing} onChange={(e) => { setMissing(e.target.checked); setPage(1); }}>{t("cp.withoutTaxId")}</Checkbox>
          </Space>
          {query.isError ? (
            <Space direction="vertical"><ErrorText error={query.error} /><Button onClick={() => void query.refetch()}>{t("common.retry")}</Button></Space>
          ) : (
            <Table<Counterparty>
              rowKey="id"
              loading={query.isPending || query.isPlaceholderData}
              dataSource={query.data?.items ?? []}
              scroll={{ x: 900 }}
              locale={{ emptyText: t("cp.empty") }}
              pagination={{ current: page, pageSize: PAGE, total: query.data?.total ?? 0, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage }}
              columns={[
                { key: "name", title: t("cp.name"), render: (_, p) => <><strong>{p.name}</strong>{p.other_names.length > 0 && <small style={{ display: "block", color: "var(--pc-muted)" }}>{t("cp.also", { names: p.other_names.join(", ") })}</small>}</> },
                { key: "tax", title: t("cp.taxId"), render: (_, p) => (p.tax_id ? <span className="num">{p.tax_id}</span> : <Tag color="warning">{t("cp.noTaxId")}</Tag>) },
                { key: "roles", title: t("cp.roles"), render: (_, p) => <>{p.is_supplier && <Tag>{t("cp.supplier")}</Tag>}{p.is_customer && <Tag color="blue">{t("cp.customer")}</Tag>}</> },
                { key: "docs", title: t("dash.col.documents"), align: "right", render: (_, p) => <span className="num">{p.documents.toLocaleString("en-US")}</span> },
                ...(edit ? [{
                  key: "actions", title: t("cp.actions"), render: (_: unknown, p: Counterparty) => (
                    <Space>
                      <Button size="small" onClick={() => setEditing(p)}>{t("common.edit")}</Button>
                      <Button size="small" onClick={() => setMerging(p)}>{t("cp.mergeAction")}</Button>
                      {p.documents === 0 && (
                        <ConfirmButton size="small" danger label={t("cp.delete")} title={t("cp.deleteTitle", { name: p.name })} onConfirm={async () => {
                          try {
                            await deleteCounterparty(p.id);
                            done("cp.deleted");
                          } catch (e) {
                            void message.error(errorMessage(e, t));
                            refresh();
                          }
                        }} />
                      )}
                    </Space>
                  ),
                }] : []),
              ]}
            />
          )}
        </div>
      </section>
      {editing && <EditDialog party={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => done("cp.saved")} />}
      {merging && <MergeDialog tenant={id} into={merging} onClose={() => setMerging(null)} onMerged={() => done("cp.merged")} />}
    </Page>
  );
}

/** /counterparties: for those who may see the dashboards and all data. */
export function CounterpartiesPage() {
  const t = useT();
  return (
    <DashboardGate>
      {(tenant) => (can(tenant, "data_browse") ? <Directory tenant={tenant} /> : <Result status="404" title={t("common.notFound")} />)}
    </DashboardGate>
  );
}
