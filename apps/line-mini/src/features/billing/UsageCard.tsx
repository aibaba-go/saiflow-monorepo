
import { BrandLoading } from "../../components/BrandLoading";
import { ErrorText } from "../../components/ErrorText";
import { useT, type MessageKey } from "../../i18n";
import { formatBangkokDate, formatCount } from "../../utils/format";
import { useCurrentTenant } from "../tenants/useCurrentTenant";
import { useUsage } from "./useUsage";
import { Card } from "../../components/ui/card";

export const planName = (code: string, t: (k: MessageKey) => string): string =>
  t(`plan.${code}` as MessageKey);

/** Plan, validity, this month's scans and the free quota of the current tenant (FR-SYS-053). */
export function UsageCard() {
  const t = useT();
  const { tenant } = useCurrentTenant();
  const usage = useUsage();
  if (usage.isPending) return <BrandLoading variant="inline" label={t("common.loading")} />;
  if (usage.isError) return <ErrorText error={usage.error} />;
  const { plan, active, month, free, final_ends_at } = usage.data;
  const endsAt = active ? final_ends_at : plan?.ends_at;
  return (
    <Card title={t("usage.title")}>
      <div className="usage__plan">
        {plan ? planName(plan.code, t) : t("usage.noPlan")}
        {endsAt && (
          <span className="usage__validity">
            {" · "}
            {t(active ? "usage.validUntil" : "usage.expiredOn", { date: formatBangkokDate(endsAt) })}
          </span>
        )}
      </div>
      <div className="usage__count">
        {formatCount(month.remaining)} / {formatCount(month.quota)}
      </div>
      <div className="usage__hint">{t("usage.remainingHint")}</div>
      {tenant?.kind !== "guest" && (
        <div className="usage__free">
          {t("usage.free", { n: formatCount(free.remaining) })}
          {free.paused && ` · ${t("usage.paused")}`}
          {free.expires_at && ` · ${t("usage.freeExpires", { date: formatBangkokDate(free.expires_at) })}`}
        </div>
      )}
    </Card>
  );
}
