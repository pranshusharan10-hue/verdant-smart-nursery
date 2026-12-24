import { defineConfig, devices } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

const baseURL = process.env.QA_BASE_URL ?? "http://127.0.0.1:25173";
const localChrome =
  process.env.PLAYWRIGHT_EXECUTABLE_PATH ??
  (process.platform === "win32" && process.env.LOCALAPPDATA
    ? path.join(process.env.LOCALAPPDATA, "ms-playwright", "chromium-1217", "chrome-win64", "chrome.exe")
    : undefined);

const launchOptions =
  localChrome && fs.existsSync(localChrome) ? { executablePath: localChrome } : {};

export default defineConfig({
  testDir: "./tests",
  outputDir: "./artifacts/test-results",
  captureGitInfo: { commit: false, diff: false },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: {
    timeout: 12_000,
  },
  reporter: [
    ["list"],
    ["html", { outputFolder: "./artifacts/playwright-report", open: "never" }],
    ["json", { outputFile: "./artifacts/results.json" }],
  ],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    actionTimeout: 12_000,
    navigationTimeout: 20_000,
  },
  projects: [
    {
      name: "chromium-desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
        launchOptions,
      },
    },
    {
      name: "firefox-critical",
      grep: /@quick/,
      use: {
        ...devices["Desktop Firefox"],
        viewport: { width: 1440, height: 900 },
      },
    },
    {
      name: "webkit-critical",
      grep: /@quick/,
      use: {
        ...devices["Desktop Safari"],
        viewport: { width: 1440, height: 900 },
      },
    },
  ],
});
