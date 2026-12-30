import { DashboardGate } from "../dashboards/DashboardFrame";
import { OverviewDashboard } from "../dashboards/OverviewDashboard";
import { ExpenseDashboard, SalesDashboard } from "../dashboards/SideDashboard";

/** The invoice and receipt dashboards (FR-REPORT-024, 033..039), loaded when opened. */
export const OverviewPage = () => <DashboardGate>{(tenant, canExport) => <OverviewDashboard tenant={tenant} canExport={canExport} />}</DashboardGate>;
export const ExpensePage = () => <DashboardGate>{(tenant, canExport) => <ExpenseDashboard tenant={tenant} canExport={canExport} />}</DashboardGate>;
export const SalesPage = () => <DashboardGate>{(tenant, canExport) => <SalesDashboard tenant={tenant} canExport={canExport} />}</DashboardGate>;
