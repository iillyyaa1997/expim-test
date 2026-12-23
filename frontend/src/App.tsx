import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  api,
  type Change,
  type Drill,
  type DrillQuery,
  type Meta,
  type Operations,
  type SaleOp,
  type Summary,
  type WriteResult,
} from "./api";
import { Bridge } from "./components/Bridge";
import { ReceiptDialog, ReturnDialog, SaleDialog } from "./components/Dialogs";
import { DrillDrawer } from "./components/DrillDrawer";
import { OperationsPanel } from "./components/OperationsPanel";
import { Figures, Headline, Warnings } from "./components/Overview";
import { ExpensesPanel, MarketplaceTable, ProductTable, StockPanel } from "./components/Panels";
import { TopBar } from "./components/TopBar";
import { DrillContext } from "./drill";
import { monthName, periodContains, periodPhrase, periodRange, rub, todayIso, type Period } from "./format";

// Открытая детализация хранится в адресе (#drill=profit:1:ozon), чтобы ссылкой можно было поделиться
function readHash(): DrillQuery | null {
  const m = window.location.hash.match(/^#drill=(profit|revenue|cogs|expenses|stock)(?::(\d*))?(?::(ozon|wb)?)?(?::(commission|logistics|ads|other))?$/);
  if (!m) return null;
  return {
    metric: m[1] as DrillQuery["metric"],
    product_id: m[2] ? Number(m[2]) : undefined,
    marketplace: (m[3] as DrillQuery["marketplace"]) || undefined,
    kind: (m[4] as DrillQuery["kind"]) || undefined,
  };
}

function writeHash(q: DrillQuery | null) {
  const hash = q ? `#drill=${q.metric}:${q.product_id ?? ""}:${q.marketplace ?? ""}:${q.kind ?? ""}`.replace(/:+$/, "") : "";
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}${hash}`);
}

type DialogState = { kind: "receipt" } | { kind: "sale" } | { kind: "return"; sale: SaleOp } | null;

interface Toast {
  text: string;
  lines: string[];
  note?: string;
  action?: { label: string; run: () => void };
  error?: boolean;
}

const CHANGE_LABELS: Record<Change["key"], string> = {
  revenue: "выручка",
  cogs: "себестоимость",
  expenses: "расходы",
  profit: "прибыль",
  stock: "остатки",
};

function changeLines(changes: Change[]): string[] {
  return changes.map((c) => `${CHANGE_LABELS[c.key]} ${rub(c.before)} → ${rub(c.after)} ₽`);
}

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [period, setPeriod] = useState<Period | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [ops, setOps] = useState<Operations | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [drillQ, setDrillQ] = useState<DrillQuery | null>(readHash);
  const [drill, setDrill] = useState<Drill | null>(null);
  const [drillLoading, setDrillLoading] = useState(false);
  const [drillError, setDrillError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const [version, setVersion] = useState(0); // растёт после каждой записи — всё перечитывается

  useEffect(() => {
    api
      .meta()
      .then((m) => {
        setMeta(m);
        // последний месяц с данными, но не будущий: одна операция «на потом» не должна менять главный экран
        const now = todayIso().slice(0, 7);
        const month = m.months.find((x) => x <= now) ?? m.months[0];
        setPeriod((p) => p ?? (month ? { kind: "month", month } : { kind: "all" }));
      })
      .catch((e: unknown) => setLoadError(e instanceof ApiError ? e.message : "Не удалось загрузить данные"));
  }, [version]);

  const range = useMemo(() => (period ? periodRange(period) : null), [period]);

  useEffect(() => {
    if (!range) return;
    let alive = true;
    Promise.all([api.summary(range), api.operations(range)])
      .then(([s, o]) => {
        if (!alive) return;
        setSummary(s);
        setOps(o);
        setLoadError(null);
      })
      .catch((e: unknown) => alive && setLoadError(e instanceof ApiError ? e.message : "Не удалось загрузить данные"));
    return () => {
      alive = false;
    };
  }, [range, version]);

  useEffect(() => {
    if (!range || !drillQ) return;
    let alive = true;
    setDrillLoading(true);
    setDrillError(null);
    api
      .drill(range, drillQ)
      .then((d) => alive && setDrill(d))
      .catch((e: unknown) => alive && setDrillError(e instanceof ApiError ? e.message : "Не удалось загрузить детали"))
      .finally(() => alive && setDrillLoading(false));
    return () => {
      alive = false;
    };
  }, [range, drillQ, version]);

  useEffect(() => {
    if (!toast || toast.error) return;
    const t = setTimeout(() => setToast(null), 9000);
    return () => clearTimeout(t);
  }, [toast]);

  const openDrill = useCallback((q: DrillQuery) => {
    setDrillQ(q);
    writeHash(q);
  }, []);
  const closeDrill = useCallback(() => {
    setDrillQ(null);
    setDrill(null);
    writeHash(null);
  }, []);
  // Ссылку на цифру могут вставить и в уже открытую вкладку
  useEffect(() => {
    const onHash = () => setDrillQ(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const drillApi = useMemo(() => ({ open: openDrill, active: drillQ }), [openDrill, drillQ]);

  const afterWrite = (res: WriteResult, text: string, date?: string) => {
    setVersion((v) => v + 1);
    const lines = changeLines(res.changes);
    let action: Toast["action"];
    let note: string | undefined;
    if (date && period && !periodContains(period, date)) {
      const month = date.slice(0, 7);
      action = { label: `Показать ${monthName(month).toLowerCase()}`, run: () => setPeriod({ kind: "month", month }) };
      note = "Операция не входит в выбранный период";
    }
    setToast({ text, lines, note, action });
  };

  const save = (call: (b: object) => Promise<WriteResult>, text: string) => async (body: object) => {
    const res = await call(body);
    setDialog(null);
    afterWrite(res, text, (body as { date?: string }).date);
  };

  const runAction = async (fn: () => Promise<WriteResult>, text: (r: WriteResult) => string) => {
    try {
      const res = await fn();
      afterWrite(res, text(res));
    } catch (e) {
      setToast({ text: e instanceof ApiError ? e.message : "Не получилось", lines: [], error: true });
    }
  };

  if (loadError && !summary) {
    return (
      <div className="fatal">
        <h1>Не получается открыть отчёт</h1>
        <p>{loadError}</p>
        <button className="btn" onClick={() => setVersion((v) => v + 1)}>
          Попробовать ещё раз
        </button>
      </div>
    );
  }
  if (!meta || !period || !summary || !ops) return <div className="loading">Загружаю отчёт…</div>;

  return (
    <DrillContext.Provider value={drillApi}>
      <TopBar
        months={meta.months}
        period={period}
        onPeriod={setPeriod}
        onAddReceipt={() => setDialog({ kind: "receipt" })}
        onAddSale={() => setDialog({ kind: "sale" })}
        onImport={(d) =>
          runAction(
            () => api.importData(d),
            (r) => {
              const i = (r as WriteResult<{ added: number; updated: number; unchanged: number }>).result;
              const what = d === "current" ? "Данные Ozon и WB загружены" : "Исправления Ozon загружены";
              return `${what}: новых записей ${i.added}, изменённых ${i.updated}, без изменений ${i.unchanged}`;
            },
          )
        }
        onReset={() => {
          if (window.confirm("Удалить всё добавленное и вернуть данные из задания?"))
            runAction(api.reset, () => "Вернул данные из задания");
        }}
      />
      <div className={`layout ${drillQ ? "with-drawer" : ""}`}>
        <main>
          <Headline summary={summary} period={period} />
          <Warnings summary={summary} />
          <Figures summary={summary} period={period} />
          <div className="two">
            <Bridge summary={summary} />
            <ExpensesPanel summary={summary} />
          </div>
          <ProductTable summary={summary} />
          <div className="two-eq">
            <MarketplaceTable summary={summary} />
            <StockPanel summary={summary} />
          </div>
          <OperationsPanel
            ops={ops}
            onReturn={(sale) => setDialog({ kind: "return", sale })}
            onDelete={(kind, id, what) => {
              if (window.confirm(`Удалить ${what}? Цифры пересчитаются`))
                runAction(() => api.remove(kind, id), () => `Удалил ${what}`);
            }}
          />
        </main>
        {drillQ && (
          <DrillDrawer
            drill={drill}
            loading={drillLoading}
            error={drillError}
            periodLabel={periodPhrase(period).toLowerCase()}
            onClose={closeDrill}
          />
        )}
      </div>

      {dialog?.kind === "receipt" && (
        <ReceiptDialog products={meta.products} onClose={() => setDialog(null)} onSave={save(api.addReceipt, "Поступление добавлено")} />
      )}
      {dialog?.kind === "sale" && (
        <SaleDialog products={meta.products} onClose={() => setDialog(null)} onSave={save(api.addSale, "Продажа добавлена")} />
      )}
      {dialog?.kind === "return" && (
        <ReturnDialog sale={dialog.sale} onClose={() => setDialog(null)} onSave={save(api.addReturn, "Возврат оформлен")} />
      )}

      {toast && (
        <div className={`toast ${toast.error ? "error" : ""}`} role="status" aria-live="polite">
          <b>{toast.text}</b>
          {!toast.error && (
            <span>{toast.lines.length ? `Пересчитано за всё время: ${toast.lines.join(", ")}` : "Цифры не изменились"}</span>
          )}
          {toast.note && <span>{toast.note}</span>}
          <div className="toast-actions">
            {toast.action && (
              <button
                type="button"
                className="link"
                onClick={() => {
                  toast.action?.run();
                  setToast(null);
                }}
              >
                {toast.action.label}
              </button>
            )}
            <button type="button" className="link" onClick={() => setToast(null)}>
              Закрыть
            </button>
          </div>
        </div>
      )}
    </DrillContext.Provider>
  );
}
