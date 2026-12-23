// Формы: поступление, продажа с расходами, возврат. Проверку правил учёта делает сервер,
// его ответ («не хватает товара…») показывается прямо в форме.

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, type Mp, type Product, type SaleOp } from "../api";
import { MP_NAMES, day, rubSign, todayIso } from "../format";

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal();
  }, []);
  return (
    <dialog ref={ref} className="modal" onClose={onClose} onCancel={onClose} aria-labelledby="modal-h">
      <div className="modal-head">
        <h2 id="modal-h">{title}</h2>
        <button type="button" className="close" onClick={onClose} aria-label="Закрыть">
          ×
        </button>
      </div>
      {children}
    </dialog>
  );
}

function useSubmit(action: () => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не получилось сохранить");
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, submit };
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

/** «1 500,50» -> «1500.50»: пробелы и запятую в числах люди вводят постоянно. */
function clean(v: string): string {
  return v.replace(/\s/g, "").replace(",", ".");
}

function money(v: string): number {
  return Number(clean(v));
}

export function ReceiptDialog({
  products,
  onSave,
  onClose,
}: {
  products: Product[];
  onSave: (body: object) => Promise<void>;
  onClose: () => void;
}) {
  const [productId, setProductId] = useState(products[0]?.id ?? 0);
  const [date, setDate] = useState(todayIso());
  const [qty, setQty] = useState("1");
  const [cost, setCost] = useState("");
  const [doc, setDoc] = useState("");
  const { busy, error, submit } = useSubmit(() =>
    onSave({ product_id: productId, date, qty: Number(qty), unit_cost: clean(cost), doc_no: doc || null }),
  );
  const total = Number(qty) * money(cost);
  return (
    <Modal title="Добавить поступление" onClose={onClose}>
      <form onSubmit={submit} className="form">
        <Field label="Товар">
          <select value={productId} onChange={(e) => setProductId(Number(e.target.value))}>
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <div className="row2">
          <Field label="Дата">
            <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Количество, шт">
            <input type="number" required min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
        </div>
        <div className="row2">
          <Field label="Цена закупки за штуку, ₽">
            <input inputMode="decimal" required value={cost} onChange={(e) => setCost(e.target.value)} placeholder="1000" />
          </Field>
          <Field label="Номер накладной">
            <input value={doc} onChange={(e) => setDoc(e.target.value)} placeholder="необязательно" maxLength={64} />
          </Field>
        </div>
        <p className="muted small">
          {Number.isFinite(total) && total > 0 ? `Партия на ${rubSign(Math.round(total * 100))}. ` : ""}
          Если дата в прошлом, себестоимость более поздних продаж пересчитается по FIFO
        </p>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button className="btn primary" disabled={busy}>
            {busy ? "Сохраняю…" : "Добавить поступление"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function SaleDialog({
  products,
  onSave,
  onClose,
}: {
  products: Product[];
  onSave: (body: object) => Promise<void>;
  onClose: () => void;
}) {
  const [mp, setMp] = useState<Mp>("ozon");
  const [productId, setProductId] = useState(products[0]?.id ?? 0);
  const [date, setDate] = useState(todayIso());
  const [qty, setQty] = useState("1");
  const [price, setPrice] = useState("");
  const [commission, setCommission] = useState("");
  const [logistics, setLogistics] = useState("");
  const [ads, setAds] = useState("");
  const [doc, setDoc] = useState("");
  const opt = (v: string) => (v.trim() ? clean(v) : null);
  const { busy, error, submit } = useSubmit(() =>
    onSave({
      marketplace: mp,
      product_id: productId,
      date,
      qty: Number(qty),
      unit_price: clean(price),
      commission: opt(commission),
      logistics: opt(logistics),
      ads: opt(ads),
      doc_no: doc || null,
    }),
  );
  const revenue = Number(qty) * money(price);
  const spent = [commission, logistics, ads].reduce((s, v) => s + (v.trim() ? money(v) : 0), 0);
  return (
    <Modal title="Добавить продажу" onClose={onClose}>
      <form onSubmit={submit} className="form">
        <div className="field">
          <span className="field-label">Площадка</span>
          <div className="seg" role="radiogroup" aria-label="Площадка">
            {(["ozon", "wb"] as Mp[]).map((m) => (
              <button type="button" key={m} role="radio" aria-checked={mp === m} className={mp === m ? "on" : ""} onClick={() => setMp(m)}>
                <span className={`dot ${m}`} /> {MP_NAMES[m]}
              </button>
            ))}
          </div>
        </div>
        <Field label="Товар">
          <select value={productId} onChange={(e) => setProductId(Number(e.target.value))}>
            {products.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <div className="row3">
          <Field label="Дата">
            <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Количество, шт">
            <input type="number" required min={1} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
          <Field label="Цена за штуку, ₽">
            <input inputMode="decimal" required value={price} onChange={(e) => setPrice(e.target.value)} placeholder="1500" />
          </Field>
        </div>
        <fieldset className="fs">
          <legend>Расходы площадки по этой продаже, если уже известны</legend>
          <div className="row3">
            <Field label="Комиссия, ₽">
              <input inputMode="decimal" value={commission} onChange={(e) => setCommission(e.target.value)} placeholder="0" />
            </Field>
            <Field label="Логистика, ₽">
              <input inputMode="decimal" value={logistics} onChange={(e) => setLogistics(e.target.value)} placeholder="0" />
            </Field>
            <Field label="Реклама, ₽">
              <input inputMode="decimal" value={ads} onChange={(e) => setAds(e.target.value)} placeholder="0" />
            </Field>
          </div>
        </fieldset>
        <Field label="Номер заказа">
          <input value={doc} onChange={(e) => setDoc(e.target.value)} placeholder="необязательно" maxLength={64} />
        </Field>
        <p className="muted small">
          {Number.isFinite(revenue) && revenue > 0
            ? `Выручка ${rubSign(Math.round(revenue * 100))}${spent > 0 ? `, расходы ${rubSign(Math.round(spent * 100))}` : ""}. `
            : ""}
          Себестоимость посчитается по FIFO из партий на складе на дату продажи
        </p>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button className="btn primary" disabled={busy}>
            {busy ? "Сохраняю…" : "Добавить продажу"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ReturnDialog({
  sale,
  onSave,
  onClose,
}: {
  sale: SaleOp;
  onSave: (body: object) => Promise<void>;
  onClose: () => void;
}) {
  const left = sale.qty - sale.returned;
  const [date, setDate] = useState(todayIso() < sale.date ? sale.date : todayIso());
  const [qty, setQty] = useState("1");
  const { busy, error, submit } = useSubmit(() => onSave({ sale_id: sale.id, date, qty: Number(qty) }));
  return (
    <Modal title="Оформить возврат" onClose={onClose}>
      <form onSubmit={submit} className="form">
        <p>
          Продажа {day(sale.date, true)} на {MP_NAMES[sale.marketplace]}: «{sale.product}», {sale.qty} шт по {rubSign(sale.unit_price)}
          {sale.returned > 0 && `, уже вернули ${sale.returned} шт`}
        </p>
        <div className="row2">
          <Field label="Дата возврата">
            <input type="date" required min={sale.date} value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Количество, шт" hint={`не больше ${left}`}>
            <input type="number" required min={1} max={left} step={1} value={qty} onChange={(e) => setQty(e.target.value)} />
          </Field>
        </div>
        <p className="muted small">
          Выручка уменьшится на цену продажи, а товар вернётся на склад в ту же партию и по той же цене, по которой списан
        </p>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="btn" onClick={onClose}>
            Отмена
          </button>
          <button className="btn primary" disabled={busy}>
            {busy ? "Сохраняю…" : "Оформить возврат"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
