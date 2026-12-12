const { test, expect } = require("@playwright/test");

const { AUTH_BASE_URL, AUTH_TOKEN } = require("../auth-config");
const { sendMessage, waitForTaskStatus } = require("./helpers");

test("K. signs in, uses the authenticated API, and signs out", async ({
  page,
}) => {
  await page.goto(`${AUTH_BASE_URL}/`);
  await expect(page.locator("#auth-overlay")).toBeVisible();
  await expect(page.locator("#app-shell")).toBeHidden();

  await page.locator("#auth-token").fill("wrong-token-0123456789abcdef");
  await page.locator("#login-button").click();
  await expect(page.locator("#login-error")).toContainText(
    "not accepted",
  );

  await page.locator("#auth-token").fill(AUTH_TOKEN);
  await page.locator("#login-button").click();
  await expect(page.locator("#auth-overlay")).toBeHidden();
  await expect(page.locator("#app-shell")).toBeVisible();
  await expect(page.locator("#account-label")).toContainText("e2e-owner");

  const created = await sendMessage(page, "E2E auth: create a private task.");
  const snapshot = await waitForTaskStatus(
    page,
    created.task_id,
    "COMPLETED",
  );
  expect(snapshot.task.committed_answer).toContain("E2E auth");

  await page.reload();
  await expect(page.locator("#auth-overlay")).toBeHidden();
  await expect(page.locator("#app-shell")).toBeVisible();

  await page.locator("#logout-button").click();
  await expect(page.locator("#auth-overlay")).toBeVisible();
  await expect(page.locator("#app-shell")).toBeHidden();
});
