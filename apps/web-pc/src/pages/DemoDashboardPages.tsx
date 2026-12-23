import { CategoryDashboard } from "../demo-dashboards/CategoryDashboard";
import { OverviewDashboard } from "../demo-dashboards/OverviewDashboard";

/** The three mock-data dashboards (FR-SYS-201–210), routed only while the switch is on. */
export const DemoOverviewPage = () => <OverviewDashboard />;
export const DemoExpensePage = () => <CategoryDashboard view="expense" />;
export const DemoSalesPage = () => <CategoryDashboard view="sales" />;
