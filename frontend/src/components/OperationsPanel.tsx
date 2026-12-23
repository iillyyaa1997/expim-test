// Поступления, продажи, возвраты и расходы за период. Добавленное вручную можно удалить;
// данные площадок — нет: их меняет площадка при следующей загрузке.

import { useState, type ReactNode } from "react";
import type { Operations, SaleOp, Source } from "../api";
import { MP_NAMES, day, rub } from "../format";

type Tab = "sales" | "receipts" | "returns" | "expenses";

const SOURCE: Record<Source, string> = { manual: "вручную", purchases: "учёт закупок", ozon: "Ozon", wb: "WB" };

export function OperationsPanel({
  ops,
  onReturn,
  onDelete,
}: {
  ops: Operations;
  onReturn: (sale: SaleOp) => void;
  onDelete: (kind: "receipt" | "sale" | "return", id: number, what: string) => void;
}) {
  const [tab, setTab] = useState<Tab>("sales");
  const tabs: [Tab, string, number][] = [
    ["sales", "Продажи", ops.sales.length],
    ["receipts", "Поступления", ops.receipts.length],
    ["returns", "Возвраты", ops.returns.length],
    ["expenses", "Расходы", ops.expenses.length],
  ];
  return (
    <section className="panel" aria-labelledby="ops-h">
      <div className="section-h">
        <h2 id="ops-h">Операции за период</h2>
        <div className="tabs" role="tablist">
          {tabs.map(([key, label, n]) => (
            <button key={key} role="tab" type="button" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>
              {label} <span className="muted">{n}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="table-wrap">
        {tab === "sales" && (
          <Table empty={!ops.sales.length} head={["Дата", "Площадка", "Товар", "Кол-во", "Цена", "Выручка", "Себестоимость", "Начислено по продаже", "Документ", ""]}>
            {ops.sales.map((s) => (
              <tr key={s.id}>
                <td>{day(s.date)}</td>
                <td className="l">
                  <span className="mp">
                    <span className={`dot ${s.marketplace}`} />
                    {MP_NAMES[s.marketplace]}
                  </span>
                </td>
                <td className="l">{s.product}</td>
                <td>
                  {s.qty}
                  {s.returned > 0 && <span className="muted small"> −{s.returned} возвр.</span>}
                </td>
                <td>{rub(s.unit_price)}</td>
                <td>{rub(s.revenue)}</td>
                <td>{s.cogs === null ? "—" : rub(s.cogs)}{s.qty_without_cost > 0 && <span className="flag"> ?</span>}</td>
                <td>{rub(s.expenses)}</td>
                <td className="l">
                  <Doc doc={s.doc_no} source={s.source} />
                </td>
                <td className="act">
                  {s.source === "manual" && s.returned < s.qty && (
                    <button type="button" className="link" onClick={() => onReturn(s)}>
                      Возврат
                    </button>
                  )}
                  {s.source === "manual" && (
                    <button type="button" className="link danger" onClick={() => onDelete("sale", s.id, `продажу ${day(s.date)}`)}>
                      Удалить
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
        {tab === "receipts" && (
          <Table empty={!ops.receipts.length} head={["Дата", "Товар", "Кол-во", "Цена закупки", "Сумма", "Документ", ""]}>
            {ops.receipts.map((r) => (
              <tr key={r.id}>
                <td>{day(r.date)}</td>
                <td className="l">{r.product}</td>
                <td>{r.qty}</td>
                <td>{rub(r.unit_cost)}</td>
                <td>{rub(r.total)}</td>
                <td className="l">
                  <Doc doc={r.doc_no} source={r.source} />
                </td>
                <td className="act">
                  {r.source === "manual" && (
                    <button type="button" className="link danger" onClick={() => onDelete("receipt", r.id, `поступление ${day(r.date)}`)}>
                      Удалить
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
        {tab === "returns" && (
          <Table empty={!ops.returns.length} head={["Дата", "Площадка", "Товар", "Кол-во", "Вернули покупателю", "Вернулось на склад", "По продаже", "Документ", ""]}>
            {ops.returns.map((r) => (
              <tr key={r.id}>
                <td>{day(r.date)}</td>
                <td className="l">{MP_NAMES[r.marketplace]}</td>
                <td className="l">{r.product}</td>
                <td>{r.qty}</td>
                <td>{rub(r.refund)}</td>
                <td>{r.cost_back === null ? "—" : rub(r.cost_back)}</td>
                <td>{day(r.sale_date)}</td>
                <td className="l">
                  <Doc doc={r.doc_no} source={r.source} />
                </td>
                <td className="act">
                  {r.source === "manual" && (
                    <button type="button" className="link danger" onClick={() => onDelete("return", r.id, `возврат ${day(r.date)}`)}>
                      Удалить
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
        {tab === "expenses" && (
          <Table empty={!ops.expenses.length} head={["Дата", "Площадка", "Товар", "Статья", "Сумма", "По продаже", "Документ"]}>
            {ops.expenses.map((e) => (
              <tr key={e.id}>
                <td>{day(e.date)}</td>
                <td className="l">{MP_NAMES[e.marketplace]}</td>
                <td className="l">{e.product}</td>
                <td className="l">{e.kind_label}</td>
                <td>{rub(e.amount)}</td>
                <td>{e.sale_date ? day(e.sale_date) : "—"}</td>
                <td className="l">
                  <Doc doc={e.doc_no} source={e.source} />
                </td>
              </tr>
            ))}
          </Table>
        )}
      </div>
    </section>
  );
}

function Doc({ doc, source }: { doc: string | null; source: Source }) {
  return (
    <span className="doc">
      {doc && <span className="tag">{doc}</span>} <span className="muted small">{SOURCE[source]}</span>
    </span>
  );
}

function Table({ head, empty, children }: { head: string[]; empty: boolean; children: ReactNode }) {
  if (empty) return <p className="muted">В этом периоде таких операций нет</p>;
  return (
    <table className="ops-table">
      <thead>
        <tr>
          {head.map((h, i) => (
            <th key={i} className={["Площадка", "Товар", "Документ", "Статья"].includes(h) ? "l" : ""}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}
