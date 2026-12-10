/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";

// Monolith build (CONTRACT §2): `npm run build` emits frontend/dist; scripts/build_frontend.sh copies it into
// app/static, which FastAPI serves (assets + SPA catch-all). The dev server (:5195) proxies /api to the backend on
// :8850 — override with VITE_API_PORT.
const API = `http://127.0.0.1:${process.env.VITE_API_PORT || "8850"}`;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 1500 },
  server: { port: 5195, strictPort: true, proxy: { "/api": { target: API, changeOrigin: false } } },
  preview: { port: 5196, strictPort: true, proxy: { "/api": { target: API, changeOrigin: false } } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    testTimeout: 15000,
    css: false,
  },
});
