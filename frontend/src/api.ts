// Типы ответов API и запросы к нему. Деньги приходят в копейках.

export type Kop = number;
export type Mp = "ozon" | "wb";
export type Kind = "commission" | "logistics" | "ads" | "other";
export type Metric = "profit" | "revenue" | "cogs" | "expenses" | "stock";

export interface Totals {
  revenue: Kop;
  cogs: Kop;
  commission: Kop;
  logistics: Kop;
  ads: Kop;
  other: Kop;
  expenses: Kop;
  profit: Kop;
  qty: number;
  qty_without_cost: number;
  margin: number | null;
}

export interface PairRow extends Totals {
  product_id: number;
  product: string;
  marketplace: Mp;
  marketplace_name: string;
}

export interface ProductRow extends Totals {
  product_id: number;
  product: string;
  rows: PairRow[];
}

export interface MarketplaceRow extends Totals {
  marketplace: Mp;
  name: string;
  expense_share: number | null;
}

export interface ExpenseKind {
  kind: Kind;
  label: string;
  amount: Kop;
  share: number | null;
}

export interface StockLot {
  receipt_id: number;
  date: string;
  doc_no: string | null;
  received: number;
  unit_cost: Kop;
  remaining: number;
  value: Kop;
}

export interface StockProduct {
  product_id: number;
  product: string;
  qty: number;
  value: Kop;
  lots: StockLot[];
}

export interface Stock {
  as_of: string;
  qty: number;
  value: Kop;
  products: StockProduct[];
}

export interface Reconciliation {
  as_of: string;
  purchased: Kop;
  cogs: Kop;
  stock: Kop;
  ok: boolean;
}

export interface Warning {
  level: "error" | "warning";
  text: string;
}

export interface ImportInfo {
  at: string;
  dataset: string;
  added: number;
  updated: number;
  unchanged: number;
  unmapped: number;
  warnings: string[];
}

export interface Summary {
  period: { from: string; to: string };
  totals: Totals;
  products: ProductRow[];
  marketplaces: MarketplaceRow[];
  expense_kinds: ExpenseKind[];
  stock: Stock;
  reconciliation: Reconciliation;
  warnings: Warning[];
  last_import: ImportInfo | null;
}

export interface Product {
  id: number;
  sku: string;
  name: string;
}

export interface Meta {
  months: string[];
  first_date: string | null;
  last_date: string | null;
  products: Product[];
  marketplaces: { code: Mp; name: string }[];
  last_import: ImportInfo | null;
}

export interface DrillLine {
  date: string;
  label: string;
  doc: string;
  qty: number | null;
  price: Kop | null;
  amount: Kop | null;
  note: string | null;
  kind: "sale" | "return" | "lot" | "expense";
}

export interface Drill {
  metric: Metric;
  title: string;
  value: Kop;
  subtitle: string;
  groups: { title: string; lines: DrillLine[]; total: Kop }[];
  formula: string | null;
  notes: string[];
  check: boolean;
}

export interface DrillQuery {
  metric: Metric;
  product_id?: number;
  marketplace?: Mp;
  kind?: Kind;
}

export type Source = "manual" | "purchases" | "ozon" | "wb";

export interface ReceiptOp {
  id: number;
  date: string;
  product: string;
  qty: number;
  unit_cost: Kop;
  total: Kop;
  doc_no: string | null;
  source: Source;
}

export interface SaleOp {
  id: number;
  date: string;
  marketplace: Mp;
  product: string;
  qty: number;
  unit_price: Kop;
  revenue: Kop;
  cogs: Kop | null;
  qty_without_cost: number;
  expenses: Kop;
  returned: number;
  doc_no: string | null;
  source: Source;
}

export interface ReturnOp {
  id: number;
  date: string;
  qty: number;
  doc_no: string | null;
  source: Source;
  sale_date: string;
  marketplace: Mp;
  product: string;
  refund: Kop;
  cost_back: Kop | null;
}

export interface ExpenseOp {
  id: number;
  date: string;
  marketplace: Mp;
  product: string;
  kind: Kind;
  kind_label: string;
  amount: Kop;
  doc_no: string | null;
  source: Source;
  sale_date: string | null;
}

export interface Operations {
  receipts: ReceiptOp[];
  sales: SaleOp[];
  returns: ReturnOp[];
  expenses: ExpenseOp[];
}

export interface Change {
  key: "revenue" | "cogs" | "expenses" | "profit" | "stock";
  before: Kop;
  after: Kop;
}

export interface WriteResult<T = unknown> {
  result: T;
  changes: Change[];
}

export interface ImportResult {
  dataset: string;
  added: number;
  updated: number;
  unchanged: number;
  unmapped: number;
  warnings: string[];
}

export interface Range {
  from?: string;
  to?: string;
}

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new ApiError("Сервер не отвечает. Проверьте, что приложение запущено");
  }
  if (!res.ok) {
    let detail = `Ошибка сервера (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* ответ без JSON — оставляем общий текст */
    }
    throw new ApiError(detail);
  }
  return res.json() as Promise<T>;
}

function query(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined) q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  meta: () => request<Meta>("/api/meta"),
  summary: (r: Range) => request<Summary>(`/api/summary${query({ from: r.from, to: r.to })}`),
  operations: (r: Range) => request<Operations>(`/api/operations${query({ from: r.from, to: r.to })}`),
  drill: (r: Range, d: DrillQuery) =>
    request<Drill>(`/api/drill${query({ from: r.from, to: r.to, ...d })}`),
  addReceipt: (body: object) =>
    request<WriteResult<{ id: number }>>("/api/receipts", { method: "POST", body: JSON.stringify(body) }),
  addSale: (body: object) =>
    request<WriteResult<{ id: number }>>("/api/sales", { method: "POST", body: JSON.stringify(body) }),
  addReturn: (body: object) =>
    request<WriteResult<{ id: number }>>("/api/returns", { method: "POST", body: JSON.stringify(body) }),
  remove: (kind: "receipt" | "sale" | "return", id: number) =>
    request<WriteResult<null>>(`/api/operations/${kind}/${id}`, { method: "DELETE" }),
  importData: (dataset: "current" | "updated") =>
    request<WriteResult<ImportResult>>("/api/import", { method: "POST", body: JSON.stringify({ dataset }) }),
  reset: () => request<WriteResult<null>>("/api/reset", { method: "POST" }),
};
