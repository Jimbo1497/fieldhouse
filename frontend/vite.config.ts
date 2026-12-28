import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === "snapshot" ? [viteSingleFile()] : [])],
  build: mode === "snapshot" ? { target: "es2022", outDir: "dist-snapshot", assetsInlineLimit: 1e8 } : { target: "es2022" },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
}));
