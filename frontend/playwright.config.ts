import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";
export default defineConfig({
  testDir: "./e2e",
  timeout: 30000,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:8766",
    channel: "msedge",
    headless: true,
    viewport: { width: 1440, height: 1000 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      ".venv\\Scripts\\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8766 --no-access-log",
    cwd: "..",
    url: "http://127.0.0.1:8766/api/session",
    reuseExistingServer: false,
    env: { NOVEL_DATA_DIR: resolve(import.meta.dirname, "../.local/e2e-data") },
  },
  reporter: [["list"], ["json", { outputFile: "../.local/e2e-results.json" }]],
});
