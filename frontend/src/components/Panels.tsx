import type { MarketplaceRow, Summary, Totals } from "../api";
import { DrillNum } from "../drill";
import { MP_NAMES, pct, rub, rubSign } from "../format";

const KIND_SHADE: Record<string, string> = {
  commission: "var(--exp)",
  ads: "var(--exp-2)",
  logistics: "var(--exp-3)",
  other: "var(--exp-4)",
};

export function ExpensesPanel({ summary }: { summary: Summary }) {
  const { expense_kinds: kinds, totals } = summary;
  const costly = costliest(summary.marketplaces);
  return (
    <section className="panel" aria-labelledby="exp-h">
      <div className="section-h">
        <h2 id="exp-h">Где расходы</h2>
        <DrillNum q={{ metric: "expenses" }} className="muted">
          {rubSign(totals.expenses)}
        </DrillNum>
      </div>
      {kinds.length === 0 ? (
        <p className="muted">Расходов в этом периоде нет</p>
      ) : (
        <>
          <div className="share" aria-hidden="true">
            {kinds
              .filter((k) => k.amount > 0)
              .map((k) => (
                <i key={k.kind} style={{ flexGrow: k.amount, background: KIND_SHADE[k.kind] }} />
              ))}
          </div>
          <div className="legend">
            {kinds.map((k) => (
              <div className="legend-row" key={k.kind}>
                <span className="k">
                  <span className="sw" style={{ background: KIND_SHADE[k.kind] }} />
                  {k.label}
                </span>
                <DrillNum q={{ metric: "expenses", kind: k.kind }}>{rubSign(k.amount)}</DrillNum>
                <span className="muted">{pct(k.share)}</span>
              </div>
            ))}
          </div>
          {costly && <p className="insight">{costly}</p>}
        </>
      )}
    </section>
  );
}

function costliest(rows: MarketplaceRow[]): string | null {
  const withSales = rows.filter((r) => r.revenue > 0 && r.expense_share !== null);
  if (withSales.length < 2) return null;
  const sorted = [...withSales].sort((a, b) => (b.expense_share ?? 0) - (a.expense_share ?? 0));
  const [top, ...rest] = sorted;
  if (top.expense_share === rest[0].expense_share) return "Расходы на площадках одинаковые относительно выручки";
  const others = rest.map((r) => `на ${r.name} ${pct(r.expense_share)}`).join(", ");
  return `Дороже всего обходится ${top.name}: расходы ${pct(top.expense_share)} от выручки, ${others}`;
}

function MarginBar({ margin }: { margin: number | null }) {
  const w = margin === null ? 0 : Math.max(0, Math.min(100, margin * 2));
  return (
    <div className="margin-cell">
      <span className={margin !== null && margin < 0 ? "neg" : ""}>{pct(margin)}</span>
      <span className="mbar" aria-hidden="true">
        <i style={{ width: `${w}%` }} />
      </span>
    </div>
  );
}

function Cells({ t, product_id, marketplace }: { t: Totals; product_id?: number; marketplace?: "ozon" | "wb" }) {
  const q = { product_id, marketplace };
  return (
    <>
      <td>{t.qty < 0 ? `возврат ${-t.qty} шт` : `${t.qty} шт`}</td>
      <td>
        <DrillNum q={{ metric: "revenue", ...q }}>{rub(t.revenue)}</DrillNum>
      </td>
      <td>
        <DrillNum q={{ metric: "cogs", ...q }}>{rub(t.cogs)}</DrillNum>
        {t.qty_without_cost > 0 && (
          <span className="flag" title="Часть товара продана без поступления: себестоимость неизвестна">
            {" "}
            ?
          </span>
        )}
      </td>
      <td>
        <DrillNum q={{ metric: "expenses", ...q }}>{rub(t.expenses)}</DrillNum>
      </td>
      <td>
        <DrillNum q={{ metric: "profit", ...q }} className={t.profit < 0 ? "neg" : "pos"}>
          {rub(t.profit)}
        </DrillNum>
      </td>
      <td>
        <MarginBar margin={t.margin} />
      </td>
    </>
  );
}

export function ProductTable({ summary }: { summary: Summary }) {
  return (
    <section className="panel" aria-labelledby="prod-h">
      <div className="section-h">
        <h2 id="prod-h">Товары и площадки</h2>
        <span className="muted">Нажмите на цифру, чтобы увидеть операции</span>
      </div>
      {summary.products.length === 0 ? (
        <p className="muted">В этом периоде нет продаж</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Товар и площадка</th>
                <th>Продано</th>
                <th>Выручка</th>
                <th>Себестоимость</th>
                <th>Расходы</th>
                <th>Прибыль</th>
                <th>Маржа</th>
              </tr>
            </thead>
            <tbody>
              {summary.products.map((p) => [
                <tr key={p.product_id} className="group">
                  <th scope="row">{p.product}</th>
                  <Cells t={p} product_id={p.product_id} />
                </tr>,
                ...p.rows.map((r) => (
                  <tr key={`${p.product_id}-${r.marketplace}`} className="sub">
                    <th scope="row">
                      <span className="mp">
                        <span className={`dot ${r.marketplace}`} />
                        {MP_NAMES[r.marketplace]}
                      </span>
                    </th>
                    <Cells t={r} product_id={p.product_id} marketplace={r.marketplace} />
                  </tr>
                )),
              ])}
              <tr className="total">
                <th scope="row">Итого</th>
                <Cells t={summary.totals} />
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function MarketplaceTable({ summary }: { summary: Summary }) {
  return (
    <section className="panel" aria-labelledby="mp-h">
      <div className="section-h">
        <h2 id="mp-h">По площадкам</h2>
      </div>
      {summary.marketplaces.length === 0 ? (
        <p className="muted">В этом периоде нет продаж</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Площадка</th>
                <th>Выручка</th>
                <th>Расходы</th>
                <th>Прибыль</th>
                <th>Маржа</th>
              </tr>
            </thead>
            <tbody>
              {summary.marketplaces.map((m) => (
                <tr key={m.marketplace}>
                  <th scope="row">
                    <span className="mp">
                      <span className={`dot ${m.marketplace}`} />
                      {m.name}
                    </span>
                  </th>
                  <td>
                    <DrillNum q={{ metric: "revenue", marketplace: m.marketplace }}>{rub(m.revenue)}</DrillNum>
                  </td>
                  <td>
                    <DrillNum q={{ metric: "expenses", marketplace: m.marketplace }}>{rub(m.expenses)}</DrillNum>
                    <span className="muted small"> {pct(m.expense_share)}</span>
                  </td>
                  <td>
                    <DrillNum q={{ metric: "profit", marketplace: m.marketplace }} className={m.profit < 0 ? "neg" : "pos"}>
                      {rub(m.profit)}
                    </DrillNum>
                  </td>
                  <td>{pct(m.margin)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function StockPanel({ summary }: { summary: Summary }) {
  const { stock, reconciliation: rec } = summary;
  const items = stock.products.filter((p) => p.qty > 0);
  return (
    <section className="panel" aria-labelledby="stock-h">
      <div className="section-h">
        <h2 id="stock-h">Деньги в остатках</h2>
        <DrillNum q={{ metric: "stock" }} className="muted">
          {rubSign(stock.value)}
        </DrillNum>
      </div>
      {items.length === 0 ? (
        <p className="muted">Склад пуст</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Товар</th>
                <th>Осталось</th>
                <th>По цене партий</th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.product_id}>
                  <th scope="row">
                    {p.product}
                    <div className="muted small">
                      {p.lots.map((l) => `${l.remaining} шт по ${rub(l.unit_cost)}`).join(", ")}
                    </div>
                  </th>
                  <td>{p.qty} шт</td>
                  <td>
                    <DrillNum q={{ metric: "stock", product_id: p.product_id }}>{rub(p.value)}</DrillNum>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className={`check ${rec.ok ? "" : "bad"}`}>
        {rec.ok ? "Сходится: " : "Не сходится: "}
        закуплено {rub(rec.purchased)} = продано по себестоимости {rub(rec.cogs)} + в остатках {rub(rec.stock)}
      </p>
    </section>
  );
}
