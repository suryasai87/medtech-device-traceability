// Monthly trend by product (one measure per chart — never a second y-axis). "All" colours every product by its fixed
// slot; picking a product switches to the emphasis form: that product in its colour with an end label, the rest grey.
import { CartesianGrid, Line, LineChart, Tooltip, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, GRID, TOOLTIP, chartAnim, shortMonth, useChartColors, fmtMonth } from "@/components/domain";
import { toNum } from "@/lib/format";
import type { Row } from "@/lib/types";

export function TrendChart({ data, products, highlight, format, axisFormat, testId, label, domain }: {
  data: Row[]; products: string[]; highlight: string; format: (v: number) => string; axisFormat: (v: number) => string;
  testId: string; label: string; domain?: [number | "auto" | "dataMin", number | "auto" | "dataMax"];
}) {
  const c = useChartColors();
  const anim = chartAnim();
  const last = data.length - 1;
  const order = highlight === "all" ? products : [...products.filter((p) => p !== highlight), highlight];
  return (
    <ChartFrame height={240} testId={testId} label={label}>
      {(w) => (
        <LineChart width={w} height={240} data={data} margin={{ top: 10, right: highlight === "all" ? 12 : 56, left: 0, bottom: 0 }}>
          <CartesianGrid {...GRID} vertical={false} />
          <XAxis dataKey="month" tickFormatter={shortMonth} {...AXIS} minTickGap={18} />
          <YAxis {...AXIS} width={52} tickFormatter={axisFormat} domain={domain ?? ["auto", "auto"]}
            allowDataOverflow={typeof domain?.[1] === "number"} />
          <Tooltip {...TOOLTIP} labelFormatter={(l) => fmtMonth(String(l))}
            formatter={(v, name) => [toNum(v) !== undefined ? format(toNum(v) as number) : "—", String(name)]}
            itemSorter={(item) => -(toNum(item.value) ?? 0)} />
          {order.map((p) => {
            const on = highlight === "all" || highlight === p;
            const color = on ? c.product(p) : c.muted;
            return (
              <Line key={p} dataKey={p} name={p} stroke={color} strokeWidth={on ? 2 : 1.25} strokeOpacity={on ? 1 : 0.7}
                dot={false} activeDot={{ r: 4, stroke: c.surface, strokeWidth: 2 }} isAnimationActive={anim} animationDuration={600} connectNulls
                strokeLinecap="round" strokeLinejoin="round"
                label={highlight === p ? (props: { x?: number | string; y?: number | string; index?: number; value?: unknown }) => {
                  if (props.index !== last) return <g key={`l${p}${props.index}`} />;
                  const n = toNum(props.value);
                  return (
                    <text key={`l${p}`} x={Number(props.x) + 6} y={Number(props.y) + 4} fontSize={11} fontWeight={600} fill="hsl(var(--foreground))" data-testid={`${testId}-end-label`}>
                      {n !== undefined ? format(n) : ""}
                    </text>
                  );
                } : undefined} />
            );
          })}
        </LineChart>
      )}
    </ChartFrame>
  );
}
