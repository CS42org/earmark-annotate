import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const out = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env.APM_WEB_OUT;

export default defineConfig({
  plugins: [react()],
  build: { outDir: out || "dist", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { port: 5199, proxy: { "/api": { target: "http://127.0.0.1:4242" } } },
});
