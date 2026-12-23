import { Tag } from "antd";

import { useT } from "../../../i18n";
import { payState } from "../../aggregate";
import { payName, poName, statusName } from "../../labels";
import type { DemoDoc, DemoStatus, PayState, PoStatus } from "../../types";

const WF: Record<DemoStatus, string> = { COMPLETED: "success", PROCESSING: "warning", REVIEW: "purple" };
const PO: Record<PoStatus, string> = { COMPLETED: "success", PARTIAL: "warning", OVERDUE: "error", OPEN: "default" };
const PAY: Record<PayState, string> = { PAID: "success", UNPAID: "processing", LATE: "error" };

/** The workflow status (processing / in review / completed), always with its text. */
export function WorkflowTag({ doc }: { doc: DemoDoc }) {
  const t = useT();
  return <Tag className="pc-demo-tag" color={WF[doc.status]} data-status={doc.status}>{statusName(t, doc.status)}</Tag>;
}

/** The business status of a transaction row: a PO's fulfilment, a sales invoice's payment on
 * day `refDay`, otherwise the workflow status (FR-SYS-206). */
export function BusinessTag({ doc, refDay }: { doc: DemoDoc; refDay: number }) {
  const t = useT();
  if (doc.poStatus) return <Tag className="pc-demo-tag" color={PO[doc.poStatus]} data-status={doc.poStatus}>{poName(t, doc.poStatus)}</Tag>;
  if (doc.paidDay !== undefined) {
    const s = payState(doc, refDay);
    return <Tag className="pc-demo-tag" color={PAY[s]} data-status={s}>{payName(t, s)}</Tag>;
  }
  return <WorkflowTag doc={doc} />;
}
