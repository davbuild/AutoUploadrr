import { defineConfig } from "@playwright/test";

// The suite drives a running AutoUploadrr (a throwaway container, see e2e/README.md): E2E_URL, E2E_EMAIL and E2E_PASSWORD say where and who.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_URL ?? "http://127.0.0.1:8000",
    trace: "retain-on-failure",
    locale: "es-ES",
  },
});
