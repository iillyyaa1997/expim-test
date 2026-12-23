// Форматирование для экрана: рубли, проценты, даты, период.

import type { Kop, Mp, Range } from "./api";

const rubFmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

/** Копейки -> «1 610» (без знака рубля). */
export function rub(kop: Kop): string {
  const text = rubFmt.format(Math.abs(kop) / 100);
  return kop < 0 ? `−${text}` : text;
}

/** Копейки -> «1 610 ₽». */
export function rubSign(kop: Kop): string {
  return `${rub(kop)} ₽`;
}

export function pct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value.toFixed(1).replace(".", ",")}%`;
}

/** «2026-12-05» -> «05.12» или «05.12.2026». */
export function day(iso: string, withYear = false): string {
  const [y, m, d] = iso.split("-");
  return withYear ? `${d}.${m}.${y}` : `${d}.${m}`;
}

export const MP_NAMES: Record<Mp, string> = { ozon: "Ozon", wb: "WB" };

const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
const MONTHS_IN = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре", "октябре", "ноябре", "декабре"];

export type Period = { kind: "month"; month: string } | { kind: "all" } | { kind: "custom"; from: string; to: string };

export function monthName(month: string): string {
  const [y, m] = month.split("-");
  const name = MONTHS[Number(m) - 1];
  return `${name[0].toUpperCase()}${name.slice(1)} ${y}`;
}

export function periodRange(p: Period): Range {
  if (p.kind === "all") return {};
  if (p.kind === "custom") return { from: p.from, to: p.to };
  const [y, m] = p.month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${p.month}-01`, to: `${p.month}-${String(last).padStart(2, "0")}` };
}

/** Начало заголовка: «В декабре 2026», «За всё время», «С 01.12.2026 по 07.12.2026». */
export function periodPhrase(p: Period): string {
  if (p.kind === "all") return "За всё время";
  if (p.kind === "custom") return `С ${day(p.from, true)} по ${day(p.to, true)}`;
  const [y, m] = p.month.split("-");
  return `В ${MONTHS_IN[Number(m) - 1]} ${y}`;
}

export function periodContains(p: Period, iso: string): boolean {
  const r = periodRange(p);
  return (!r.from || iso >= r.from) && (!r.to || iso <= r.to);
}

export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Время загрузки из ISO в UTC -> «23.12 в 01:52» по местному времени. */
export function loadedAt(iso: string): string {
  const d = new Date(iso);
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${dd}.${mm} в ${hh}:${mi}`;
}
