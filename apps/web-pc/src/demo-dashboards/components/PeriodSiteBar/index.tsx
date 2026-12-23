import { Button, DatePicker, Select } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useState } from "react";

import { useT } from "../../../i18n";
import { useLanguage } from "../../../stores/language";
import type { SiteFilter } from "../../aggregate";
import { dayOf, isoOf, ymdOf } from "../../dates";
import { formatDay, formatMonth } from "../../format";
import { SITE_FILTERS, siteName } from "../../labels";
import { presetsFor, resolvePeriod, type PeriodPreset } from "../../period";

export interface PeriodSiteBarProps {
  preset: PeriodPreset;
  today: number;
  start: number;
  site: SiteFilter;
  onPreset: (preset: PeriodPreset) => void;
  onSite: (site: SiteFilter) => void;
}

const keyOf = (p: PeriodPreset) => (p.kind === "month" ? `m:${p.year}-${p.month}` : p.kind);
const toDay = (d: Dayjs) => dayOf(d.year(), d.month() + 1, d.date());

/** The period (presets or a custom range) and site of the dashboards (FR-SYS-207). */
export function PeriodSiteBar({ preset, today, start, site, onPreset, onSite }: PeriodSiteBarProps) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const period = resolvePeriod(preset, today, start);
  const [custom, setCustom] = useState<[Dayjs, Dayjs] | null>(null);
  const [editing, setEditing] = useState(preset.kind === "custom");
  const [ty, tm] = ymdOf(today);
  const label = (p: PeriodPreset) => {
    if (p.kind === "month") {
      const month = formatMonth(p.year, p.month, lang);
      return p.year === ty && p.month === tm ? t("demo.period.toDate", { month }) : month;
    }
    return p.kind === "last3" ? t("demo.period.last3") : p.kind === "ytd" ? t("demo.period.ytd") : t("demo.period.custom");
  };
  const presets = presetsFor(today);
  const options = [
    ...presets.map((p) => ({ value: keyOf(p), label: label(p) })),
    { value: "custom", label: t("demo.period.custom") },
  ];
  const choose = (key: string) => {
    if (key === "custom") {
      setEditing(true);
      setCustom([dayjs(isoOf(period.from)), dayjs(isoOf(period.to))]);
      return;
    }
    setEditing(false);
    onPreset(presets.find((p) => keyOf(p) === key)!);
  };
  return (
    <div className="pc-demo-bar">
      <label className="pc-demo-bar__field">
        <span>{t("demo.period.label")}</span>
        <Select
          className="pc-demo-bar__period"
          aria-label={t("demo.period.label")}
          value={editing ? "custom" : keyOf(preset)}
          options={options}
          onChange={choose}
          popupMatchSelectWidth={false}
        />
      </label>
      {editing && (
        <span className="pc-demo-bar__custom">
          <DatePicker.RangePicker
            aria-label={t("demo.period.custom")}
            value={custom}
            allowClear={false}
            disabledDate={(d) => toDay(d) < start || toDay(d) > today}
            onChange={(v) => setCustom(v && v[0] && v[1] ? [v[0], v[1]] : null)}
          />
          <Button
            type="primary"
            disabled={!custom}
            onClick={() => custom && onPreset({ kind: "custom", from: toDay(custom[0]), to: toDay(custom[1]) })}
          >
            {t("demo.period.apply")}
          </Button>
        </span>
      )}
      <span className="pc-demo-bar__range num" data-testid="demo-range">{formatDay(period.from, lang)} – {formatDay(period.to, lang)}</span>
      <label className="pc-demo-bar__field">
        <span>{t("demo.site.label")}</span>
        <Select
          className="pc-demo-bar__site"
          aria-label={t("demo.site.label")}
          value={site}
          options={SITE_FILTERS.map((s) => ({ value: s, label: siteName(t, s) }))}
          onChange={onSite}
          popupMatchSelectWidth={false}
        />
      </label>
    </div>
  );
}
