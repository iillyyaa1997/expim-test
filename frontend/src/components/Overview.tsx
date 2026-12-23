import type { Summary } from "../api";
import { DrillNum } from "../drill";
import { day, loadedAt, pct, periodPhrase, rubSign, todayIso, type Period } from "../format";

export function Headline({ summary, period }: { summary: Summary; period: Period }) {
  const t = summary.totals;
  const loss = t.profit < 0;
  const fresh = summary.last_import ? `Данные площадок загружены ${loadedAt(summary.last_import.at)}` : "";
  return (
    <div className="headline-block">
      <h1 className="headline">
        {periodPhrase(period)} {loss ? "потеряли" : "заработали"}{" "}
        <DrillNum q={{ metric: "profit" }} className={`big ${loss ? "neg" : ""}`}>
          {rubSign(Math.abs(t.profit))}
        </DrillNum>
      </h1>
      <p className="sub">
        {t.revenue > 0
          ? `Маржа ${pct(t.margin)} от выручки`
          : t.revenue < 0
            ? "В этом периоде возвратов больше, чем продаж"
            : "Продаж в этом периоде нет"}
        {fresh && <span className="fresh">{fresh}</span>}
      </p>
    </div>
  );
}

export function Figures({ summary, period }: { summary: Summary; period: Period }) {
  const t = summary.totals;
  const asOf = period.kind === "all" || summary.stock.as_of >= todayIso() ? "сейчас" : `на ${day(summary.stock.as_of, true)}`;
  return (
    <div className="figs">
      <Figure q="revenue" value={t.revenue} label="Выручка" />
      <Figure q="cogs" value={t.cogs} label="Себестоимость по FIFO" />
      <Figure q="expenses" value={t.expenses} label="Расходы площадок" />
      <Figure q="stock" value={summary.stock.value} label={`Деньги в остатках ${asOf}`} />
    </div>
  );
}

function Figure({ q, value, label }: { q: "revenue" | "cogs" | "expenses" | "stock"; value: number; label: string }) {
  return (
    <div className="fig">
      <DrillNum q={{ metric: q }} className="v">
        {rubSign(value)}
      </DrillNum>
      <div className="l">{label}</div>
    </div>
  );
}

export function Warnings({ summary }: { summary: Summary }) {
  if (!summary.warnings.length) return null;
  return (
    <ul className="warnings" aria-label="Что требует внимания">
      {summary.warnings.map((w, i) => (
        <li key={i} className={w.level}>
          {w.text}
        </li>
      ))}
    </ul>
  );
}
