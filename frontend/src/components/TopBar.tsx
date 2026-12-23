import { useEffect, useRef, useState } from "react";
import { monthName, type Period } from "../format";

export function TopBar({
  months,
  period,
  onPeriod,
  onAddReceipt,
  onAddSale,
  onImport,
  onReset,
}: {
  months: string[];
  period: Period;
  onPeriod: (p: Period) => void;
  onAddReceipt: () => void;
  onAddSale: () => void;
  onImport: (dataset: "current" | "updated") => void;
  onReset: () => void;
}) {
  return (
    <header className="top">
      <div className="brand">
        EXPIM <span>управленческий учёт</span>
      </div>
      <PeriodPicker months={months} period={period} onPeriod={onPeriod} />
      <div className="spacer" />
      <DataMenu onImport={onImport} onReset={onReset} />
      <button type="button" className="btn" onClick={onAddReceipt}>
        Добавить поступление
      </button>
      <button type="button" className="btn primary" onClick={onAddSale}>
        Добавить продажу
      </button>
      <ThemeToggle />
    </header>
  );
}

function PeriodPicker({ months, period, onPeriod }: { months: string[]; period: Period; onPeriod: (p: Period) => void }) {
  const shown = months.slice(0, 3);
  const [custom, setCustom] = useState(period.kind === "custom");
  const [from, setFrom] = useState(period.kind === "custom" ? period.from : `${months[0] ?? ""}-01`);
  const [to, setTo] = useState(period.kind === "custom" ? period.to : `${months[0] ?? ""}-31`);
  const isMonth = (m: string) => period.kind === "month" && period.month === m;
  return (
    <div className="period-wrap">
      <div className="period" role="group" aria-label="Период">
        {shown.map((m) => (
          <button
            key={m}
            type="button"
            className={isMonth(m) && !custom ? "on" : ""}
            aria-pressed={isMonth(m) && !custom}
            onClick={() => {
              setCustom(false);
              onPeriod({ kind: "month", month: m });
            }}
          >
            {monthName(m)}
          </button>
        ))}
        <button
          type="button"
          className={period.kind === "all" && !custom ? "on" : ""}
          aria-pressed={period.kind === "all" && !custom}
          onClick={() => {
            setCustom(false);
            onPeriod({ kind: "all" });
          }}
        >
          Всё время
        </button>
        <button type="button" className={custom ? "on" : ""} aria-pressed={custom} onClick={() => setCustom(true)}>
          Свой период
        </button>
      </div>
      {custom && (
        <form
          className="custom-range"
          onSubmit={(e) => {
            e.preventDefault();
            if (from && to && from <= to) onPeriod({ kind: "custom", from, to });
          }}
        >
          <label>
            с <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />
          </label>
          <label>
            по <input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} required />
          </label>
          <button className="btn small">Показать</button>
        </form>
      )}
    </div>
  );
}

function DataMenu({ onImport, onReset }: { onImport: (d: "current" | "updated") => void; onReset: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const pick = (fn: () => void) => () => {
    setOpen(false);
    fn();
  };
  return (
    <div className="menu-wrap" ref={ref}>
      <button type="button" className="btn" aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen(!open)}>
        Данные площадок
      </button>
      {open && (
        <div className="menu" role="menu">
          <button role="menuitem" type="button" onClick={pick(() => onImport("current"))}>
            <b>Загрузить данные Ozon и WB</b>
            <span>Можно нажимать сколько угодно раз: уже загруженное не задвоится</span>
          </button>
          <button role="menuitem" type="button" onClick={pick(() => onImport("updated"))}>
            <b>Загрузить исправления Ozon задним числом</b>
            <span>Ozon пересчитал комиссию за 05.12 и прислал возврат 09.12</span>
          </button>
          <button role="menuitem" type="button" onClick={pick(onReset)}>
            <b>Вернуть данные из задания</b>
            <span>Удалит всё добавленное и загрузит исходные данные заново</span>
          </button>
        </div>
      )}
    </div>
  );
}

function ThemeToggle() {
  const [dark, setDark] = useState(document.documentElement.dataset.theme === "dark");
  return (
    <button
      type="button"
      className="btn icon"
      aria-label={dark ? "Светлая тема" : "Тёмная тема"}
      title={dark ? "Светлая тема" : "Тёмная тема"}
      onClick={() => {
        const next = !dark;
        setDark(next);
        if (next) document.documentElement.dataset.theme = "dark";
        else delete document.documentElement.dataset.theme;
        localStorage.setItem("theme", next ? "dark" : "light");
      }}
    >
      {dark ? "☀" : "☾"}
    </button>
  );
}
