import { defineConfig, devices } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const dataDir = join(tmpdir(), `datatwin-e2e-${process.pid}`);
const projectRoot = fileURLToPath(new URL("..", import.meta.url));
// Playwright re-evaluates parts of the config in worker processes. Deriving the
// ports from process.pid makes workers point at a different server than the
// one started by webServer, so use a stable local port with an override for
// parallel developer checkouts.
const apiPort = Number(process.env.DATATWIN_E2E_API_PORT ?? "27892");
const webPort = apiPort + 1;
const webOrigin = `http://127.0.0.1:${webPort}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  timeout: 30_000,
  expect: { timeout: 8_000 },
  reporter: "list",
  use: {
    baseURL: webOrigin,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command: `python -m uvicorn datatwin.main:app --app-dir backend/src --host 127.0.0.1 --port ${apiPort}`,
      cwd: projectRoot,
      url: `http://127.0.0.1:${apiPort}/api/v1/ready`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        DATATWIN_DATA_DIR: dataDir,
        DATATWIN_MODE: "local",
        DATATWIN_ALLOWED_HOSTS: "127.0.0.1,localhost",
        DATATWIN_ALLOWED_ORIGINS: `${webOrigin},http://localhost:${webPort},http://127.0.0.1:${apiPort},http://localhost:${apiPort}`,
      },
    },
    {
      command: `npm --prefix frontend run dev -- --host 127.0.0.1 --port ${webPort}`,
      cwd: projectRoot,
      url: webOrigin,
      reuseExistingServer: false,
      timeout: 120_000,
      env: { DATATWIN_API_PORT: String(apiPort) },
    },
  ],
});
