// Любая цифра на экране — кнопка: по нажатию справа открывается, из каких операций она сложилась.

import { createContext, useContext, type ReactNode } from "react";
import type { DrillQuery } from "./api";

interface DrillApi {
  open: (q: DrillQuery) => void;
  active: DrillQuery | null;
}

export const DrillContext = createContext<DrillApi>({ open: () => {}, active: null });

export function sameQuery(a: DrillQuery | null, b: DrillQuery): boolean {
  return (
    !!a &&
    a.metric === b.metric &&
    a.product_id === b.product_id &&
    a.marketplace === b.marketplace &&
    a.kind === b.kind
  );
}

export function DrillNum({
  q,
  children,
  className = "",
  label,
}: {
  q: DrillQuery;
  children: ReactNode;
  className?: string;
  label?: string;
}) {
  const { open, active } = useContext(DrillContext);
  const on = sameQuery(active, q);
  return (
    <button
      type="button"
      className={`drill-num ${on ? "on" : ""} ${className}`}
      onClick={() => open(q)}
      aria-pressed={on}
      title={label ?? "Из чего сложилась цифра"}
    >
      {children}
    </button>
  );
}
