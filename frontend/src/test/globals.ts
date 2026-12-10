// Swap a global (fetch, Image, …) for one test. The original is restored after every test by `restoreGlobals()`
// (called from setup.ts afterEach), so a replaced global never leaks into the next test.
const originals = new Map<string, PropertyDescriptor | undefined>();

export function replaceGlobal(name: string, value: unknown): void {
  const g = globalThis as Record<string, unknown>;
  if (!originals.has(name)) originals.set(name, Object.getOwnPropertyDescriptor(g, name));
  Object.defineProperty(g, name, { value, configurable: true, writable: true, enumerable: true });
}

export function restoreGlobals(): void {
  const g = globalThis as Record<string, unknown>;
  originals.forEach((desc, name) => {
    if (desc) Object.defineProperty(g, name, desc);
    else delete g[name];
  });
  originals.clear();
}
