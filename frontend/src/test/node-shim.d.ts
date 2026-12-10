// Minimal typings for the node:fs calls used by the static-guard / content tests (keeps @types/node out of the toolchain).
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
  export function readdirSync(path: string, options?: { recursive?: boolean }): string[];
  export function existsSync(path: string): boolean;
  export function statSync(path: string): { isFile(): boolean; isDirectory(): boolean };
}
