const { expect } = require("@playwright/test");

const FAILURE_BASE_URL =
  process.env.E2E_FAILURE_BASE_URL ||
  `http://127.0.0.1:${process.env.E2E_FAILURE_PORT || 8051}`;

const ACTIVE_POLL_TIMEOUT = 20_000;

async function openFreshChat(page) {
  await page.goto("/");
  await expect(page.locator("#composer-input")).toBeVisible();
  await page.locator("#new-chat-button").click();
  await expect(page.locator("#conversation-title")).toHaveText("New chat");
  await expect(page.locator("#composer-input")).toBeEnabled();
}

async function sendMessage(page, text) {
  const composer = page.locator("#composer-input");
  await expect(composer).toBeEnabled();
  await composer.fill(text);

  const responsePromise = page.waitForResponse((response) => {
    const pathname = new URL(response.url()).pathname;
    return (
      response.request().method() === "POST" &&
      pathname.endsWith("/messages")
    );
  });
  await page.locator("#send-button").click();
  const response = await responsePromise;
  expect(response.status()).toBe(202);
  return response.json();
}

async function sendInstruction(page, text) {
  const composer = page.locator("#composer-input");
  await expect(composer).toBeEnabled();
  await composer.fill(text);
  await expect(page.locator("#send-button")).toHaveText("Update response");
  await expect(page.locator("#send-button")).toBeEnabled();

  const responsePromise = page.waitForResponse((response) => {
    const pathname = new URL(response.url()).pathname;
    return (
      response.request().method() === "POST" &&
      pathname.endsWith("/instructions")
    );
  });
  await page.locator("#send-button").click();
  const response = await responsePromise;
  expect(response.status()).toBe(202);
  return response.json();
}

async function fetchJson(page, path) {
  return page.evaluate(async (requestPath) => {
    const response = await fetch(requestPath);
    if (!response.ok) {
      throw new Error(`GET ${requestPath} returned HTTP ${response.status}`);
    }
    return response.json();
  }, path);
}

async function getTaskSnapshot(page, taskId) {
  return fetchJson(page, `/api/tasks/${encodeURIComponent(taskId)}`);
}

async function getConversationDetail(page, conversationId) {
  return fetchJson(
    page,
    `/api/conversations/${encodeURIComponent(conversationId)}`,
  );
}

async function waitForTaskStatus(page, taskId, expectedStatus) {
  await expect
    .poll(
      async () => {
        const snapshot = await getTaskSnapshot(page, taskId);
        return snapshot.task.status;
      },
      {
        timeout: ACTIVE_POLL_TIMEOUT,
        message: `task ${taskId} did not reach ${expectedStatus}`,
      },
    )
    .toBe(expectedStatus);
  return getTaskSnapshot(page, taskId);
}

async function waitForLiveText(page, minimumLength = 1) {
  const live = page.locator(".message-assistant.message-live .message-body");
  await expect(live).toBeVisible();
  await expect
    .poll(async () => (await live.innerText()).trim().length)
    .toBeGreaterThanOrEqual(minimumLength);
  return live;
}

async function waitForTerminalUi(page) {
  await expect(page.locator("#stop-button")).toBeHidden();
  await expect(page.locator(".message-assistant.message-live")).toHaveCount(0);
  await expect
    .poll(async () => page.locator(".message-assistant .message-body").count())
    .toBeGreaterThan(0);
}

async function finalAssistantBody(page) {
  const bodies = page.locator(".message-assistant .message-body");
  await expect
    .poll(async () => bodies.count(), { timeout: ACTIVE_POLL_TIMEOUT })
    .toBeGreaterThan(0);
  return bodies.last();
}

function conversationItem(page, title) {
  return page.locator(".conversation-item").filter({
    has: page.locator(".conversation-item-title", { hasText: title }),
  });
}

async function sidebarTitles(page) {
  return page.locator(".conversation-item-title").allTextContents();
}

async function expectNoHorizontalOverflow(page) {
  const metrics = await page.evaluate(() => ({
    documentScrollWidth: document.documentElement.scrollWidth,
    documentClientWidth: document.documentElement.clientWidth,
    bodyScrollWidth: document.body.scrollWidth,
    bodyClientWidth: document.body.clientWidth,
  }));
  expect(metrics.documentScrollWidth).toBeLessThanOrEqual(
    metrics.documentClientWidth + 1,
  );
  expect(metrics.bodyScrollWidth).toBeLessThanOrEqual(
    metrics.bodyClientWidth + 1,
  );
}

module.exports = {
  FAILURE_BASE_URL,
  conversationItem,
  expectNoHorizontalOverflow,
  fetchJson,
  finalAssistantBody,
  getConversationDetail,
  getTaskSnapshot,
  openFreshChat,
  sendInstruction,
  sendMessage,
  sidebarTitles,
  waitForLiveText,
  waitForTaskStatus,
  waitForTerminalUi,
};
