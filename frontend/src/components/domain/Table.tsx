// Column-configured table for domain rows: sticky header, right-aligned tabular numbers, an optional row action, a
// "showing N of M" footer and a caption for screen readers. Every chart on a domain page has a table twin built on it.
import type { ReactNode } from "react";
import { cx } from "@/components/ui";

/** Native select for card actions / filter rows: sized to its content (inputCls is full width for form fields). */
export const selectCls = "w-auto max-w-[22rem] rounded-lg border border-input bg-background px-2.5 py-1.5 text-ui-sm text-foreground focus:border-ring";

export interface Col<T> {
  key: string;
  header: ReactNode;
  render: (r: T, i: number) => ReactNode;
  align?: "left" | "right";
  className?: string;
}

export function SimpleTable<T>({ rows, cols, rowKey, caption, max = 200, maxHeight = 420, testId, rowTestId, onRowClick, rowClass, dense }: {
  rows: T[]; cols: Col<T>[]; rowKey: (r: T, i: number) => string; caption: string; max?: number; maxHeight?: number;
  testId?: string; rowTestId?: (r: T, i: number) => string | undefined; onRowClick?: (r: T) => void;
  rowClass?: (r: T) => string | false | undefined; dense?: boolean;
}) {
  const shown = rows.slice(0, max);
  return (
    <div className="scroll-y overflow-x-auto rounded-lg border border-border" style={{ maxHeight }} data-testid={testId}>
      <table className="w-full border-collapse text-left text-ui-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-[1] bg-muted text-ui-xs uppercase tracking-wide text-muted-foreground">
          <tr>
            {cols.map((c) => (
              <th key={c.key} scope="col" className={cx("whitespace-nowrap px-3 py-2 font-semibold", c.align === "right" && "text-right")}>{c.header}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((r, i) => (
            <tr key={rowKey(r, i)} data-testid={rowTestId?.(r, i)}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              className={cx("border-t border-border", onRowClick && "cursor-pointer hover:bg-accent/60", rowClass?.(r))}>
              {cols.map((c) => (
                <td key={c.key} className={cx("px-3", dense ? "py-1" : "py-1.5", c.align === "right" && "num whitespace-nowrap text-right", c.className)}>
                  {c.render(r, i)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > max && <div className="px-3 py-2 text-ui-xs text-muted-foreground">Showing {max} of {rows.length} rows.</div>}
    </div>
  );
}
