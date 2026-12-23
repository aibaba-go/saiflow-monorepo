/** English texts of the mock-data demo dashboards (demo-dashboards-web-pc, FR-SYS-201–210);
 * spread into en.ts. th/zh mirror the keys (i18n.test.ts). */
export const demoDashboardsEn = {
  "nav.demoOverview": "Overview",
  "nav.demoExpense": "Expense",
  "nav.demoSales": "Sales",
  "demo.overview.title": "General Dashboard",
  "demo.overview.desc": "Overview of your business documents and AI insights",
  "demo.expense.title": "Expense Dashboard",
  "demo.expense.desc": "Purchasing, spend control and supplier management with OCR and AI",
  "demo.sales.title": "Sales Dashboard",
  "demo.sales.desc": "Monitor sales, customers, receivables and revenue with OCR and AI",
  "demo.badge": "Demo data",
} as const;

export type DemoDashboardsKey = keyof typeof demoDashboardsEn;
