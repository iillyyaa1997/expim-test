// Правая панель «из чего сложилась цифра»: операции по группам, формула и пояснения FIFO.

import { useEffect, useRef } from "react";
import type { Drill } from "../api";
import { day, rub, rubSign } from "../format";

export function DrillDrawer({
  drill,
  loading,
  error,
  periodLabel,
  onClose,
}: {
  drill: Drill | null;
  loading: boolean;
  error: string | null;
  periodLabel: string;
  onClose: () => void;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside className="drawer" role="dialog" aria-modal="false" aria-label="Из чего сложилась цифра">
      <button ref={closeRef} type="button" className="close" onClick={onClose} aria-label="Закрыть">
        ×
      </button>
      {error && <p className="error-text">{error}</p>}
      {!drill && loading && <p className="muted">Загружаю…</p>}
      {drill && (
        <div className={loading ? "dim" : ""}>
          <div className="kicker">
            {drill.title}, {periodLabel}
          </div>
          <div className="val">
            {rubSign(drill.value)}
            {drill.subtitle && <small>{drill.subtitle}</small>}
          </div>
          {drill.groups.length === 0 && <p className="muted">Операций нет</p>}
          <table className="ops">
            {drill.groups.map((g) => (
              <tbody key={g.title}>
                <tr className="grp">
                  <th colSpan={2}>{g.title}</th>
                  <th className="grp-total">{rub(g.total)}</th>
                </tr>
                {g.lines.map((l, i) => (
                  <tr key={i}>
                    <td>
                      {l.kind !== "lot" && <span className="date">{day(l.date)}</span>} {l.label}
                      {(l.doc || l.note) && (
                        <div className="meta">
                          {l.doc && <span className="tag">{l.doc}</span>}
                          {l.note && <span>{l.note}</span>}
                        </div>
                      )}
                    </td>
                    <td className="calc">{l.qty !== null && l.price !== null ? `${l.qty} × ${rub(l.price)}` : ""}</td>
                    <td className="amount">{l.amount === null ? "нет цены" : rub(l.amount)}</td>
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
          {drill.formula && (
            <p className="formula">
              Прибыль = выручка − себестоимость − расходы: <b>{drill.formula}</b>
            </p>
          )}
          {drill.notes.length > 0 && (
            <ul className="notes">
              {drill.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
          <p className={`check ${drill.check ? "" : "bad"}`}>
            {drill.check ? "Сумма строк совпадает с цифрой на экране" : "Сумма строк не совпадает с цифрой — ошибка расчёта"}
          </p>
        </div>
      )}
    </aside>
  );
}
