import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

const backend = `http://127.0.0.1:${process.env.NOVEL_DEV_BACKEND_PORT || 8765}`;

export default defineConfig({
  plugins: [react()],
  server: {
    cors: false,
    fs: { allow: [fileURLToPath(new URL(".", import.meta.url))] },
    proxy: { "/api": backend, "/openapi.json": backend },
  },
  build: { target: "es2022" },
});
