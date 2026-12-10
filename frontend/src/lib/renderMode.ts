// Render modes for screenshots and deterministic GIF capture (CONTRACT §10):
//   ?shot=1    final state: every step active, no infinite loops, static dots
//   ?render=1  all SMIL / WAAPI paused; window.__dtRender = { durationMs, seek(ms) } drives the timeline
//   ?chrome=0  canvas only, full viewport (no navbar / sidebar)
//   ?scene=<id>&step=<n>  deep link (n is 1-based)
import { useMemo } from "react";
import { useLocation } from "react-router-dom";

export interface RenderFlags {
  shot: boolean;
  render: boolean;
  chrome: boolean;
  scene: string | null;
  /** 0-based step index, or null when the URL does not pin a step. */
  step: number | null;
  /** shot or render: no entrance animations, no transitions, nothing that waits on wall-clock time. */
  still: boolean;
}

const on = (v: string | null) => v === "1" || v === "true" || v === "yes";

export function parseRenderFlags(search: string): RenderFlags {
  const p = new URLSearchParams(search);
  const shot = on(p.get("shot"));
  const render = on(p.get("render"));
  const stepRaw = p.get("step");
  const n = stepRaw !== null && /^\d+$/.test(stepRaw) ? Number(stepRaw) : NaN;
  return {
    shot,
    render,
    chrome: p.get("chrome") !== "0",
    scene: p.get("scene") || null,
    step: Number.isFinite(n) && n >= 1 ? n - 1 : null,
    still: shot || render,
  };
}

export function useRenderFlags(): RenderFlags {
  const { search } = useLocation();
  return useMemo(() => parseRenderFlags(search), [search]);
}

/** Static check for components outside the router (entrance animations): true under ?shot=1 or ?render=1. */
export function isStillMode(): boolean {
  if (typeof window === "undefined") return false;
  const f = parseRenderFlags(window.location.search);
  return f.still;
}
