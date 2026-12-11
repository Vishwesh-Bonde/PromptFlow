const { defineConfig, devices } = require("@playwright/test");

const port = Number(process.env.E2E_PORT || 8050);

module.exports = defineConfig({
  testDir: "./e2e/tests",
  globalSetup: "./e2e/global-setup.js",
  fullyParallel: false,
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 900 },
      },
    },
  ],
});
