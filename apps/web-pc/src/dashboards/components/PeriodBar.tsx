import { Button, DatePicker, Select } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useState } from "react";

import { useT } from "../../i18n";
import { useLanguage } from "../../stores/language";
import { isoOf, ymdOf } from "../dates";
import { formatMonth, formatRange } from "../format";
import { presetsFor, resolvePeriod, type PeriodPreset } from "../period";

const ISO = "YYYY-MM-DD";
const keyOf = (p: PeriodPreset) => (p.kind === "month" ? `m:${p.year}-${p.month}` : p.kind);

/** The period of all three dashboards: presets or a custom range (FR-REPORT-037). */
export function PeriodBar({ preset, today, onPreset }: { preset: PeriodPreset; today: number; onPreset: (p: PeriodPreset) => void }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const period = resolvePeriod(preset, today);
  const [custom, setCustom] = useState<[Dayjs, Dayjs] | null>(preset.kind === "custom" ? [dayjs(preset.from), dayjs(preset.to)] : null);
  const [editing, setEditing] = useState(preset.kind === "custom");
  const [ty, tm] = ymdOf(today);
  const label = (p: PeriodPreset) => {
    if (p.kind === "month") {
      const month = formatMonth(p.year, p.month, lang);
      return p.year === ty && p.month === tm ? t("dash.period.toDate", { month }) : month;
    }
    return t(p.kind === "last3" ? "dash.period.last3" : p.kind === "ytd" ? "dash.period.ytd" : "dash.period.custom");
  };
  const presets = presetsFor(today);
  const choose = (key: string) => {
    if (key === "custom") {
      setEditing(true);
      setCustom([dayjs(period.from), dayjs(period.to)]);
      return;
    }
    setEditing(false);
    onPreset(presets.find((p) => keyOf(p) === key)!);
  };
  return (
    <div className="pc-dash-bar">
      <label className="pc-dash-bar__field">
        <span>{t("dash.period.label")}</span>
        <Select
          className="pc-dash-bar__period"
          aria-label={t("dash.period.label")}
          value={editing ? "custom" : keyOf(preset)}
          options={[...presets.map((p) => ({ value: keyOf(p), label: label(p) })), { value: "custom", label: t("dash.period.custom") }]}
          onChange={choose}
          popupMatchSelectWidth={false}
        />
      </label>
      {editing && (
        <span className="pc-dash-bar__custom">
          <DatePicker.RangePicker
            aria-label={t("dash.period.custom")}
            value={custom}
            allowClear={false}
            disabledDate={(d) => d.isAfter(dayjs(isoOf(today)), "day") || d.year() < 2000}
            onChange={(v) => setCustom(v && v[0] && v[1] ? [v[0], v[1]] : null)}
          />
          <Button type="primary" disabled={!custom} onClick={() => custom && onPreset({ kind: "custom", from: custom[0].format(ISO), to: custom[1].format(ISO) })}>
            {t("dash.period.apply")}
          </Button>
        </span>
      )}
      <span className="pc-dash-bar__range num" data-testid="dash-range">{formatRange(period.from, period.to, lang)}</span>
    </div>
  );
}
