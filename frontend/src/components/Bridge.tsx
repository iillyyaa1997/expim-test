// «Как из выручки получилась прибыль»: выручка, минус себестоимость, минус каждая статья расходов.

import type { DrillQuery, Summary } from "../api";
import { DrillNum } from "../drill";
import { rub } from "../format";

interface Step {
  name: string;
  amount: number; // на сколько меняет прибыль (выручка +, расходы −)
  q: DrillQuery;
  kind: "rev" | "cogs" | "exp" | "profit";
}

export function Bridge({ summary }: { summary: Summary }) {
  const t = summary.totals;
  const steps: Step[] = [
    { name: "Выручка", amount: t.revenue, q: { metric: "revenue" }, kind: "rev" },
    { name: "Себестоимость", amount: -t.cogs, q: { metric: "cogs" }, kind: "cogs" },
    ...summary.expense_kinds.map(
      (e): Step => ({ name: e.label, amount: -e.amount, q: { metric: "expenses", kind: e.kind }, kind: "exp" }),
    ),
  ];

  // Положение полосок: от предыдущего итога до нового; шкала — от минимума до максимума итогов и нуля
  let running = 0;
  const bars = steps.map((s) => {
    const start = running;
    running += s.amount;
    return { ...s, start, end: running };
  });
  const points = [0, ...bars.flatMap((b) => [b.start, b.end])];
  const lo = Math.min(...points);
  const hi = Math.max(...points);
  const span = hi - lo || 1;
  const pos = (a: number, b: number) => ({
    left: `${((Math.min(a, b) - lo) / span) * 100}%`,
    width: `${Math.max((Math.abs(b - a) / span) * 100, 0.4)}%`,
  });

  return (
    <section className="panel" aria-labelledby="bridge-h">
      <div className="section-h">
        <h2 id="bridge-h">Как из выручки получилась прибыль</h2>
      </div>
      {t.revenue === 0 && t.expenses === 0 && t.cogs === 0 ? (
        <p className="muted">В этом периоде нет продаж и расходов</p>
      ) : (
        <div className="bridge">
          {bars.map((b) => (
            <Row key={b.name} name={b.name} strong={b.kind === "rev"} q={b.q} amount={b.amount} cls={b.kind} style={pos(b.start, b.end)} />
          ))}
          <div className="rule" />
          <Row name="Прибыль" strong q={{ metric: "profit" }} amount={t.profit} cls={t.profit < 0 ? "loss" : "profit"} style={pos(0, t.profit)} />
        </div>
      )}
    </section>
  );
}

function Row({
  name,
  strong,
  q,
  amount,
  cls,
  style,
}: {
  name: string;
  strong?: boolean;
  q: DrillQuery;
  amount: number;
  cls: string;
  style: { left: string; width: string };
}) {
  return (
    <>
      <div className={`name ${strong ? "strong" : ""}`}>{name}</div>
      <div className="track" aria-hidden="true">
        <div className={`bar ${cls}`} style={style} />
      </div>
      <div className="amt">
        <DrillNum q={q} className={cls === "profit" ? "pos" : cls === "loss" ? "neg" : ""}>
          {amount < 0 && cls !== "loss" ? "−" : ""}
          {rub(cls === "loss" ? amount : Math.abs(amount))}
        </DrillNum>
      </div>
    </>
  );
}
