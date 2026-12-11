import { Radio, Space } from "antd";

import { useT } from "../../i18n";
import type { Owner } from "../../services/templates";
import { OwnerSelect } from "../TemplatesPage";

export type TenantChoice = { all: boolean; owner: Owner | null };

export function tenantIdOf(choice: TenantChoice): number | null | undefined {
  return choice.all ? null : choice.owner?.tenant_id;
}

export function TenantPicker({ id, value = { all: true, owner: null }, onChange }: { id?: string; value?: TenantChoice; onChange?: (choice: TenantChoice) => void }) {
  const t = useT();
  return <Space direction="vertical" style={{ width: "100%" }}>
    <Radio.Group aria-label={t("sync.tenant")} value={value.all} onChange={event => onChange?.({ ...value, all: event.target.value })}>
      <Radio value={true}>{t("sync.allTenants")}</Radio>
      <Radio value={false}>{t("sync.specificTenant")}</Radio>
    </Radio.Group>
    {!value.all && <OwnerSelect id={id} value={value.owner} onChange={owner => onChange?.({ ...value, owner })} />}
  </Space>;
}
