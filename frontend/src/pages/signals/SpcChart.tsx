// SPC control chart: daily subgroup mean (2 px line), centre line, ±3σ control limits (dashed: thresholds), spec
// limits LSL / USL (critical, dashed), Western Electric rule violations marked (≥ 8 px markers with a surface ring)
// and the first violation as a labelled vertical rule. One measure, one axis.
import { CartesianGrid, ComposedChart, Line, ReferenceLine, Tooltip, XAxis, YAxis } from "recharts";
import { AXIS, ChartFrame, GRID, Swatches, TOOLTIP, chartAnim, fmtDay, fmtNum, shortDay, useChartColors } from "@/components/domain";
import type { SpcPoint } from "./model";

export function SpcChart({ points, uom, firstViolation }: { points: SpcPoint[]; uom: string; firstViolation?: string }) {
  const c = useChartColors();
  const anim = chartAnim();
  const p0 = points.find((p) => p.cl !== undefined) ?? points[0];
  const violations = points.filter((p) => p.any).length;
  return (
    <div>
      <Swatches items={[
        { label: `daily mean (${uom})`, color: c.series[0], kind: "line" },
        { label: "centre line", color: c.muted, kind: "line" },
        { label: "control limits ±3σ", color: c.muted, kind: "dash" },
        { label: "spec limits LSL / USL", color: c.status.critical, kind: "dash" },
        { label: `rule violation (${violations})`, color: c.status.critical, kind: "dot" },
      ]} />
      <ChartFrame height={300} testId="spc-chart" label={`Control chart, ${violations} rule violations`}>
        {(w) => (
          <ComposedChart width={w} height={300} data={points} margin={{ top: 18, right: 56, left: 0, bottom: 0 }}>
            <CartesianGrid {...GRID} vertical={false} />
            <XAxis dataKey="date" tickFormatter={shortDay} {...AXIS} minTickGap={26} />
            <YAxis {...AXIS} width={52} domain={["auto", "auto"]} tickFormatter={(v: number) => fmtNum(v, 0)} />
            <Tooltip {...TOOLTIP} labelFormatter={(l) => fmtDay(String(l))}
              formatter={(v, name) => [`${fmtNum(v, 2)} ${uom}`, String(name)]} />
            {p0?.usl !== undefined && <ReferenceLine y={p0.usl} ifOverflow="extendDomain" stroke={c.status.critical} strokeDasharray="5 4" label={{ value: `USL ${fmtNum(p0.usl, 1)}`, position: "right", fill: "hsl(var(--muted-foreground))", fontSize: 10 }} />}
            {p0?.lsl !== undefined && <ReferenceLine y={p0.lsl} ifOverflow="extendDomain" stroke={c.status.critical} strokeDasharray="5 4" label={{ value: `LSL ${fmtNum(p0.lsl, 1)}`, position: "right", fill: "hsl(var(--muted-foreground))", fontSize: 10 }} />}
            {firstViolation && (
              <ReferenceLine x={firstViolation} stroke={c.status.critical} strokeWidth={1.5}
                label={{ value: "first violation", position: "insideTopLeft", fill: "hsl(var(--foreground))", fontSize: 10, fontWeight: 600 }} />
            )}
            <Line dataKey="ucl" name="UCL" stroke={c.muted} strokeDasharray="4 3" strokeWidth={1.25} dot={false} activeDot={false} isAnimationActive={false} />
            <Line dataKey="lcl" name="LCL" stroke={c.muted} strokeDasharray="4 3" strokeWidth={1.25} dot={false} activeDot={false} isAnimationActive={false} />
            <Line dataKey="cl" name="Centre line" stroke={c.muted} strokeWidth={1} dot={false} activeDot={false} isAnimationActive={false} />
            <Line dataKey="mean" name="Daily mean" stroke={c.series[0]} strokeWidth={2} isAnimationActive={anim} animationDuration={600}
              strokeLinecap="round" strokeLinejoin="round" activeDot={{ r: 4, stroke: c.surface, strokeWidth: 2 }}
              dot={(p: { cx?: number; cy?: number; index?: number; payload?: SpcPoint }) => {
                const pt = p.payload;
                if (!pt?.any || p.cx === undefined || p.cy === undefined) return <g key={`d${p.index}`} />;
                const rules = [pt.r1 && "1", pt.r2 && "2", pt.r3 && "3"].filter(Boolean).join(",");
                return (
                  <circle key={`d${p.index}`} cx={p.cx} cy={p.cy} r={4} fill={c.status.critical} stroke={c.surface} strokeWidth={2}
                    data-testid="spc-violation" data-date={pt.date} data-rules={rules}>
                    <title>{`${fmtDay(pt.date)}: Western Electric rule ${rules || "?"} violated`}</title>
                  </circle>
                );
              }} />
          </ComposedChart>
        )}
      </ChartFrame>
      <p className="mt-1 text-ui-2xs text-muted-foreground">
        Rules: 1 = a point beyond 3σ · 2 = nine points in a row on one side of the centre line · 3 = six points in a row trending. Limits come from the first 90 days of the series.
      </p>
    </div>
  );
}
