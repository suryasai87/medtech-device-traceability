// Animated dots-between-boxes flow diagram (how-it-works-flow skill; the Databricks "Unity AI Gateway" GIF look).
// Nodes are glass cards; edges are bezier lanes with a translucent base stroke, a travelling dashed stroke
// (`.flow-dash`, keyframe in index.css) and N dots riding the path via SVG <animateMotion><mpath/>.
// Additions over the skill's component: background zones (boundaries such as "outside Databricks"), node chips,
// a wide "band" node variant, scale-to-fit (the canvas shrinks to its container, never below `minScale`, and scrolls
// horizontally after that), and a still mode (reduced motion / screenshots: no entrance, no travelling dots).
import { motion, useReducedMotion } from "framer-motion";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useRenderFlags } from "@/lib/renderMode";

export interface FlowNode {
  id: string;
  x: number;
  y: number;
  w?: number;
  h?: number;
  step?: number;
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  /** css colour, e.g. "hsl(var(--primary))" */
  accent?: string;
  /** Small tags under the subtitle (technologies, table names). */
  chips?: string[];
  /** "outside" = a system of record outside the platform boundary (dashed border). */
  variant?: "default" | "outside";
}

export interface FlowEdge {
  from: string;
  to: string;
  fromSide?: "right" | "bottom" | "top" | "left";
  toSide?: "left" | "top" | "bottom" | "right";
  color?: string;
  dashed?: boolean;
  label?: string;
  dots?: number;
}

export interface FlowZone {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
  color?: string;
  dashed?: boolean;
}

const DEFAULT_W = 190;
const DEFAULT_H = 92;

function anchor(n: FlowNode, side: string): [number, number] {
  const w = n.w ?? DEFAULT_W;
  const h = n.h ?? DEFAULT_H;
  switch (side) {
    case "right":
      return [n.x + w, n.y + h / 2];
    case "left":
      return [n.x, n.y + h / 2];
    case "top":
      return [n.x + w / 2, n.y];
    case "bottom":
    default:
      return [n.x + w / 2, n.y + h];
  }
}

export function bezier(p1: [number, number], p2: [number, number], vertical: boolean): string {
  const [x1, y1] = p1;
  const [x2, y2] = p2;
  if (vertical) {
    const dy = (y2 - y1) * 0.5;
    return `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`;
  }
  const dx = (x2 - x1) * 0.5;
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

/** Edge geometry (exported for tests): edges whose endpoints are missing are dropped, never thrown on. */
export function edgePaths(nodes: FlowNode[], edges: FlowEdge[]) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  return edges.flatMap((e, i) => {
    const from = byId.get(e.from);
    const to = byId.get(e.to);
    if (!from || !to) return [];
    const fromSide = e.fromSide ?? "right";
    const toSide = e.toSide ?? "left";
    const p1 = anchor(from, fromSide);
    const p2 = anchor(to, toSide);
    const vertical = fromSide === "bottom" || fromSide === "top" || toSide === "top" || toSide === "bottom";
    return [{ id: `${e.from}-${e.to}-${i}`, d: bezier(p1, p2, vertical), e, mid: [(p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2] as [number, number] }];
  });
}

/** Scale that fits `width` into the container (1 = natural size). */
function useFitScale(width: number, minScale: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const measure = () => {
      const avail = el.clientWidth;
      if (avail > 0) setScale(Math.max(minScale, Math.min(1, avail / width)));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, [width, minScale]);
  return { ref, scale };
}

export default function FlowDiagram({ nodes, edges, zones = [], width = 1120, height = 600, minScale = 0.72, label }: {
  nodes: FlowNode[];
  edges: FlowEdge[];
  zones?: FlowZone[];
  width?: number;
  height?: number;
  minScale?: number;
  /** Accessible summary of the whole diagram. */
  label?: string;
}) {
  const reduced = useReducedMotion();
  const flags = useRenderFlags();
  const still = !!reduced || flags.still;
  const { ref, scale } = useFitScale(width, minScale);
  const paths = edgePaths(nodes, edges);

  return (
    <div ref={ref} className="overflow-x-auto" data-testid="flow-diagram" data-still={still ? "1" : "0"}>
      <div style={{ width: width * scale, height: height * scale }} className="relative mx-auto">
        <div role="group" aria-label={label} className={still ? "flow-still" : undefined}
          style={{ width, height, transform: scale === 1 ? undefined : `scale(${scale})`, transformOrigin: "top left", position: "absolute", left: 0, top: 0 }}>
          {/* zones (boundaries) */}
          {zones.map((z) => {
            const c = z.color ?? "hsl(var(--border))";
            return (
              <div key={z.id} data-testid={`flow-zone-${z.id}`} className="absolute rounded-2xl"
                style={{ left: z.x, top: z.y, width: z.w, height: z.h, border: `1.5px ${z.dashed ? "dashed" : "solid"} color-mix(in srgb, ${c} 55%, transparent)`,
                  background: `color-mix(in srgb, ${c} 5%, transparent)` }}>
                <div className="absolute left-3 top-2 text-[10.5px] font-bold uppercase tracking-[0.12em]" style={{ color: c }}>{z.label}</div>
              </div>
            );
          })}

          <svg width={width} height={height} className="absolute inset-0" style={{ overflow: "visible" }} aria-hidden="true">
            <defs>
              {paths.map((p) => (
                <path key={`def-${p.id}`} id={`flow-path-${p.id}`} d={p.d} fill="none" />
              ))}
            </defs>
            {paths.map((p) => {
              const color = p.e.color ?? "hsl(var(--primary))";
              return (
                <g key={`edge-${p.id}`} data-testid={`flow-edge-${p.e.from}-${p.e.to}`}>
                  <path d={p.d} fill="none" stroke={color} strokeOpacity={0.22} strokeWidth={2.5} />
                  <path d={p.d} fill="none" stroke={color} strokeOpacity={0.9} strokeWidth={2.5} strokeLinecap="round"
                    strokeDasharray={p.e.dashed ? "2 10" : "10 240"} className="flow-dash" />
                  {!still && Array.from({ length: Math.max(0, Math.min(3, p.e.dots ?? 2)) }).map((_, di) => (
                    <circle key={di} r={4} fill={color}>
                      <animateMotion dur={`${3.2 + di * 0.6}s`} begin={`${di * 1.2}s`} repeatCount="indefinite" keyPoints="0;1" keyTimes="0;1" calcMode="linear">
                        <mpath href={`#flow-path-${p.id}`} />
                      </animateMotion>
                    </circle>
                  ))}
                </g>
              );
            })}
          </svg>

          {/* edge labels */}
          {paths.map((p) => p.e.label && (
            <div key={`lbl-${p.id}`} className="absolute -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded-full border border-border bg-background/90 px-2 py-0.5 text-[10px] font-semibold text-muted-foreground"
              style={{ left: p.mid[0], top: p.mid[1] }}>
              {p.e.label}
            </div>
          ))}

          {/* nodes */}
          {nodes.map((n, i) => {
            const accent = n.accent ?? "hsl(var(--primary))";
            const outside = n.variant === "outside";
            return (
              <motion.div key={n.id} data-testid={`flow-node-${n.id}`}
                initial={still ? false : { opacity: 0, scale: 0.94, y: 8 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                transition={{ delay: still ? 0 : 0.1 + i * 0.05, duration: 0.4, ease: "easeOut" }}
                whileHover={still ? undefined : { y: -3 }}
                className="glass absolute flex flex-col gap-1 overflow-hidden rounded-xl p-2.5 shadow-lg"
                style={{ left: n.x, top: n.y, width: n.w ?? DEFAULT_W, height: n.h ?? DEFAULT_H,
                  borderColor: `color-mix(in srgb, ${accent} ${outside ? 60 : 45}%, transparent)`, borderStyle: outside ? "dashed" : "solid" }}>
                <div className="flex items-center gap-2">
                  {n.icon && (
                    <div className="grid h-7 w-7 shrink-0 place-items-center rounded-md" style={{ background: `color-mix(in srgb, ${accent} 18%, transparent)`, color: accent }}>
                      {n.icon}
                    </div>
                  )}
                  <div className="min-w-0 text-[13px] font-bold leading-tight">{n.title}</div>
                  {n.step != null && (
                    <div className="ml-auto grid h-5 w-5 shrink-0 place-items-center rounded-full text-[10px] font-extrabold" style={{ background: accent, color: "hsl(var(--background))" }}>
                      {n.step}
                    </div>
                  )}
                </div>
                {n.subtitle && <div className="font-mono text-[10.5px] leading-snug text-muted-foreground">{n.subtitle}</div>}
                {n.chips && n.chips.length > 0 && (
                  <div className="mt-auto flex flex-wrap gap-1">
                    {n.chips.map((c) => (
                      <span key={c} className="rounded-full border px-1.5 py-px text-[9.5px] font-semibold leading-tight text-foreground/85"
                        style={{ borderColor: `color-mix(in srgb, ${accent} 40%, transparent)`, background: `color-mix(in srgb, ${accent} 10%, transparent)` }}>{c}</span>
                    ))}
                  </div>
                )}
              </motion.div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
