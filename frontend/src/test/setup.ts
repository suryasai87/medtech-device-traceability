import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { sourceStore } from "@/lib/api";
import { restoreGlobals } from "./globals";

// jsdom gaps that framer-motion, recharts' ResponsiveContainer, the shell, the arch stage and xyflow touch.
if (!window.matchMedia) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (q: string) => ({
      matches: false, media: q, onchange: null,
      addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false,
    }),
  });
}
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
const g = globalThis as unknown as Record<string, unknown>;
g.ResizeObserver = g.ResizeObserver ?? RO;
g.IntersectionObserver = g.IntersectionObserver ?? RO;
Element.prototype.scrollTo = Element.prototype.scrollTo ?? function () {};
Element.prototype.scrollIntoView = Element.prototype.scrollIntoView ?? function () {};
// xyflow (the data-model explorer canvas) reads the viewport zoom from DOMMatrixReadOnly.
if (typeof g.DOMMatrixReadOnly !== "function") {
  g.DOMMatrixReadOnly = class { m11 = 1; m22 = 1; m41 = 0; m42 = 0; constructor(_t?: string) { void _t; } };
}

beforeEach(() => {
  try {
    localStorage.clear();
  } catch {
    /* ignore */
  }
  sourceStore.reset();
  document.documentElement.className = "dark";
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  restoreGlobals();
  vi.useRealTimers();
});
