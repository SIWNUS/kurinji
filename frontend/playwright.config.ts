import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e", timeout: 60_000, expect: { timeout: 10_000 }, workers: 3, retries: 0, fullyParallel: true, reporter: [["list"]],
  use: { actionTimeout: 15_000, baseURL: process.env.E2E_URL ?? "http://127.0.0.1:4183", locale: "en-IN", timezoneId: "Asia/Kolkata", viewport: { width: 1280, height: 860 }, trace: "retain-on-failure", permissions: [], launchOptions: { args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] } },
});
