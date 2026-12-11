const { test, expect } = require("@playwright/test");

const {
  FAILURE_BASE_URL,
  conversationItem,
  expectNoHorizontalOverflow,
  finalAssistantBody,
  getConversationDetail,
  openFreshChat,
  sendInstruction,
  sendMessage,
  sidebarTitles,
  waitForLiveText,
  waitForTaskStatus,
  waitForTerminalUi,
} = require("./helpers");

const PROMPTS = {
  creation: "E2E creation: first conversation turn.",
  streaming: "E2E streaming: show a deterministic answer.",
  multiTurnFirst: "E2E multi-turn: remember the name Ada Lovelace.",
  multiTurnSecond: "E2E multi-turn: which name did I mention earlier?",
  instruction:
    "E2E instruction: describe a product launch plan in detail for a small team.",
  instructionUpdate: "Use a calm tone and add a short summary.",
  stop: "E2E stop: write a long explanation of event-driven architecture.",
  stopRecovery: "E2E stop recovery: continue after stopping the previous turn.",
  activeRefresh:
    "E2E refresh-active: describe a long migration checklist for a small service.",
  completedRefresh:
    "E2E refresh-complete: return a short deterministic answer.",
  sidebarA: "E2E sidebar A: alpha conversation.",
  sidebarB: "E2E sidebar B: beta conversation.",
  sidebarC: "E2E sidebar C: gamma conversation.",
  failure: "E2E failure: show a safe provider error.",
  failureRecovery: "E2E failure recovery: try again safely.",
  mobile: "E2E mobile: confirm the composer works.",
};

test("A. creates a conversation and shows it in the sidebar", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator("#empty-state")).toBeVisible();
  await expect(page.locator("#conversation-list-empty")).toBeVisible();

  const created = await sendMessage(page, PROMPTS.creation);
  const item = conversationItem(page, PROMPTS.creation);

  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.creation,
  );
  await expect(item).toBeVisible();
  await expect(item.locator(".conversation-item-title")).toHaveText(
    PROMPTS.creation,
  );
  await expect(item).toHaveClass(/is-active/);

  const snapshot = await waitForTaskStatus(
    page,
    created.task_id,
    "COMPLETED",
  );
  expect(snapshot.task.committed_answer).toContain(PROMPTS.creation);

  const detail = await getConversationDetail(page, created.conversation_id);
  expect(detail.messages.map((message) => message.role)).toEqual([
    "user",
    "assistant",
  ]);
  expect(detail.messages[0].content).toBe(PROMPTS.creation);
});

test("B. renders progressive tokens, completes, and displays the answer", async ({
  page,
}) => {
  await openFreshChat(page);
  const created = await sendMessage(page, PROMPTS.streaming);

  const live = await waitForLiveText(page, 10);
  const firstLength = (await live.innerText()).trim().length;
  await expect
    .poll(async () => (await live.innerText()).trim().length)
    .toBeGreaterThan(firstLength);
  await expect(page.locator("#stop-button")).toBeVisible();

  const snapshot = await waitForTaskStatus(
    page,
    created.task_id,
    "COMPLETED",
  );
  expect(snapshot.task.committed_answer).toContain(PROMPTS.streaming);
  expect(snapshot.generation.status).toBe("COMPLETED");

  await waitForTerminalUi(page);
  const body = await finalAssistantBody(page);
  await expect(body).toContainText(PROMPTS.streaming);
  await expect(body).toContainText(
    "This is a deterministic mock answer streamed in chunks.",
  );
});

test("C. keeps multi-turn order and reopens the same conversation", async ({
  page,
}) => {
  await openFreshChat(page);
  const first = await sendMessage(page, PROMPTS.multiTurnFirst);
  await waitForTaskStatus(page, first.task_id, "COMPLETED");
  await waitForTerminalUi(page);

  await sendMessage(page, PROMPTS.multiTurnSecond);
  await waitForTerminalUi(page);

  const detail = await getConversationDetail(page, first.conversation_id);
  expect(detail.messages.map((message) => message.role)).toEqual([
    "user",
    "assistant",
    "user",
    "assistant",
  ]);
  expect(detail.messages[0].content).toBe(PROMPTS.multiTurnFirst);
  expect(detail.messages[2].content).toBe(PROMPTS.multiTurnSecond);

  const userBodies = page.locator(".message-user .message-body");
  const assistantBodies = page.locator(".message-assistant .message-body");
  await expect(userBodies).toHaveCount(2);
  await expect(userBodies.nth(0)).toHaveText(PROMPTS.multiTurnFirst);
  await expect(userBodies.nth(1)).toHaveText(PROMPTS.multiTurnSecond);
  await expect(assistantBodies).toHaveCount(2);
  await expect(assistantBodies.nth(0)).toContainText(PROMPTS.multiTurnFirst);
  await expect(assistantBodies.nth(1)).toContainText(PROMPTS.multiTurnSecond);

  await page.locator("#new-chat-button").click();
  await expect(page.locator("#empty-state")).toBeVisible();
  await conversationItem(page, PROMPTS.multiTurnFirst).click();
  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.multiTurnFirst,
  );
  await expect(userBodies).toHaveCount(2);
  await expect(userBodies.nth(0)).toHaveText(PROMPTS.multiTurnFirst);
  await expect(userBodies.nth(1)).toHaveText(PROMPTS.multiTurnSecond);
  await expect(assistantBodies).toHaveCount(2);
  await expect(assistantBodies.nth(0)).toContainText(PROMPTS.multiTurnFirst);
  await expect(assistantBodies.nth(1)).toContainText(PROMPTS.multiTurnSecond);
});

test("D. replaces a live generation with the latest instruction", async ({
  page,
}) => {
  await openFreshChat(page);
  const created = await sendMessage(page, PROMPTS.instruction);

  await waitForLiveText(page, 20);
  await expect(page.locator("#send-button")).toHaveText("Update response");
  await expect(page.locator("#stop-button")).toBeVisible();

  const accepted = await sendInstruction(page, PROMPTS.instructionUpdate);
  expect(accepted.sequence_no).toBe(1);
  await expect(
    page
      .locator(".instruction-update .instruction-text")
      .filter({ hasText: PROMPTS.instructionUpdate }),
  ).toBeVisible();

  const snapshot = await waitForTaskStatus(
    page,
    created.task_id,
    "COMPLETED",
  );
  expect(snapshot.instructions).toHaveLength(1);
  expect(snapshot.instructions[0].content).toBe(PROMPTS.instructionUpdate);
  expect(snapshot.generation.version).toBe(2);

  const completedEvents = snapshot.events.filter(
    (event) => event.type === "generation_completed",
  );
  const cancelledEvents = snapshot.events.filter(
    (event) => event.type === "generation_cancelled",
  );
  expect(completedEvents).toHaveLength(1);
  expect(completedEvents[0].generation_version).toBe(2);
  expect(cancelledEvents).toHaveLength(1);
  expect(cancelledEvents[0].generation_version).toBe(1);
  const eventTypes = snapshot.events.map((event) => event.type);
  expect(eventTypes).toContain("instruction_accepted");
  expect(eventTypes).toContain("generation_started");

  await waitForTerminalUi(page);
  const body = await finalAssistantBody(page);
  await expect(body).toContainText(PROMPTS.instructionUpdate);
  await expect(body).toContainText(
    "Previous draft considered as reference material.",
  );

  const detail = await getConversationDetail(page, created.conversation_id);
  const assistantMessages = detail.messages.filter(
    (message) => message.role === "assistant",
  );
  expect(assistantMessages).toHaveLength(1);
  expect(assistantMessages[0].content).toContain(PROMPTS.instructionUpdate);
});

test("E. stops an active generation and accepts another message", async ({
  page,
}) => {
  await openFreshChat(page);
  const created = await sendMessage(page, PROMPTS.stop);

  await waitForLiveText(page, 10);
  await expect(page.locator("#stop-button")).toBeVisible();
  await page.locator("#stop-button").click();
  await expect(
    page
      .locator(".toast-message")
      .filter({ hasText: "Response stopped." }),
  ).toBeVisible();

  const snapshot = await waitForTaskStatus(page, created.task_id, "STOPPED");
  expect(snapshot.working_draft.length).toBeGreaterThan(0);
  expect(snapshot.working_draft_generation_version).toBe(1);
  expect(snapshot.task.committed_answer).toBeNull();
  expect(snapshot.working_draft_generation_status).toBe("CANCELLED");
  const eventTypes = snapshot.events.map((event) => event.type);
  expect(eventTypes).toContain("generation_cancelled");
  expect(eventTypes).toContain("task_stopped");

  await expect(page.locator(".message-assistant.message-live")).toHaveCount(0);
  await expect(page.locator("#stop-button")).toBeHidden();

  const stoppedDetail = await getConversationDetail(
    page,
    created.conversation_id,
  );
  expect(stoppedDetail.messages.map((message) => message.role)).toEqual([
    "user",
  ]);
  expect(stoppedDetail.messages[0].content).toBe(PROMPTS.stop);

  const second = await sendMessage(page, PROMPTS.stopRecovery);
  await waitForTaskStatus(page, second.task_id, "COMPLETED");
  await waitForTerminalUi(page);
  await expect(await finalAssistantBody(page)).toContainText(
    PROMPTS.stopRecovery,
  );

  const detail = await getConversationDetail(page, created.conversation_id);
  expect(detail.messages.map((message) => message.role)).toEqual([
    "user",
    "user",
    "assistant",
  ]);
  expect(detail.messages[2].content).toContain(PROMPTS.stopRecovery);
});

test("F1. restores an active generation after refresh", async ({ page }) => {
  await openFreshChat(page);
  const created = await sendMessage(page, PROMPTS.activeRefresh);

  await waitForLiveText(page, 20);
  await page.reload();

  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.activeRefresh,
  );
  await expect(page.locator("#stop-button")).toBeVisible();

  const activeDetail = await getConversationDetail(
    page,
    created.conversation_id,
  );
  expect(activeDetail.active_task_id).toBe(created.task_id);
  expect(activeDetail.active_task).not.toBeNull();
  expect(activeDetail.active_task.task.id).toBe(created.task_id);
  expect(activeDetail.active_task.task.status).toBe("GENERATING");

  const restoredLive = await waitForLiveText(page, 1);
  await expect(restoredLive).toContainText(PROMPTS.activeRefresh);

  await waitForTaskStatus(page, created.task_id, "COMPLETED");
  await waitForTerminalUi(page);
  await expect(await finalAssistantBody(page)).toContainText(
    PROMPTS.activeRefresh,
  );

  const detail = await getConversationDetail(page, created.conversation_id);
  expect(detail.messages.map((message) => message.role)).toEqual([
    "user",
    "assistant",
  ]);
});

test("F2. restores completed history after refresh", async ({ page }) => {
  await openFreshChat(page);
  const created = await sendMessage(page, PROMPTS.completedRefresh);
  await waitForTaskStatus(page, created.task_id, "COMPLETED");
  await waitForTerminalUi(page);

  await page.reload();
  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.completedRefresh,
  );
  await expect(page.locator(".message-user .message-body")).toHaveText(
    PROMPTS.completedRefresh,
  );
  await expect(await finalAssistantBody(page)).toContainText(
    PROMPTS.completedRefresh,
  );

  const detail = await getConversationDetail(page, created.conversation_id);
  expect(detail.messages.map((message) => message.role)).toEqual([
    "user",
    "assistant",
  ]);
});

test("G. orders sidebar conversations and navigates between them", async ({
  page,
}) => {
  await openFreshChat(page);

  for (const prompt of [
    PROMPTS.sidebarA,
    PROMPTS.sidebarB,
    PROMPTS.sidebarC,
  ]) {
    const created = await sendMessage(page, prompt);
    await waitForTaskStatus(page, created.task_id, "COMPLETED");
    await waitForTerminalUi(page);
    await page.locator("#new-chat-button").click();
    await expect(page.locator("#empty-state")).toBeVisible();
  }

  const titles = await sidebarTitles(page);
  const alphaIndex = titles.indexOf(PROMPTS.sidebarA);
  const betaIndex = titles.indexOf(PROMPTS.sidebarB);
  const gammaIndex = titles.indexOf(PROMPTS.sidebarC);
  expect(alphaIndex).toBeGreaterThanOrEqual(0);
  expect(betaIndex).toBeGreaterThanOrEqual(0);
  expect(gammaIndex).toBeGreaterThanOrEqual(0);
  expect(gammaIndex).toBeLessThan(betaIndex);
  expect(betaIndex).toBeLessThan(alphaIndex);

  const assistantBodies = page.locator(".message-assistant .message-body");

  await conversationItem(page, PROMPTS.sidebarA).click();
  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.sidebarA,
  );
  await expect(page.locator(".message-user .message-body")).toHaveText(
    PROMPTS.sidebarA,
  );
  await expect(assistantBodies).toHaveCount(1);
  await expect(assistantBodies).toContainText(PROMPTS.sidebarA);

  await conversationItem(page, PROMPTS.sidebarC).click();
  await expect(page.locator("#conversation-title")).toHaveText(
    PROMPTS.sidebarC,
  );
  await expect(page.locator(".message-user .message-body")).toHaveText(
    PROMPTS.sidebarC,
  );
  await expect(assistantBodies).toHaveCount(1);
  await expect(assistantBodies).toContainText(PROMPTS.sidebarC);
});

test.describe("provider failure", () => {
  test.use({ baseURL: FAILURE_BASE_URL });

  test("H. shows a safe error and recovers on the next turn", async ({
    page,
  }) => {
    await openFreshChat(page);

    const failed = await sendMessage(page, PROMPTS.failure);
    const failureToast = page
      .locator(".toast", { hasText: "The mock provider failed on purpose." })
      .first();
    await expect(failureToast).toBeVisible();
    const snapshot = await waitForTaskStatus(page, failed.task_id, "FAILED");
    expect(snapshot.generation.error_code).toBe("mock_failure");
    expect(snapshot.generation.error_message).toContain(
      "The mock provider failed on purpose.",
    );
    expect(snapshot.working_draft.length).toBeGreaterThan(0);
    expect(snapshot.task.committed_answer).toBeNull();

    await failureToast.locator(".toast-dismiss").click();
    await expect(
      page.locator(".toast", {
        hasText: "The mock provider failed on purpose.",
      }),
    ).toHaveCount(0);
    await expect(page.locator(".message-assistant .message-body")).toHaveCount(0);
    await expect(page.locator("#composer-input")).toBeEnabled();
    await expect(page.locator("#stop-button")).toBeHidden();

    const failedDetail = await getConversationDetail(
      page,
      failed.conversation_id,
    );
    expect(failedDetail.messages.map((message) => message.role)).toEqual([
      "user",
    ]);
    expect(failedDetail.messages[0].content).toBe(PROMPTS.failure);

    const retried = await sendMessage(page, PROMPTS.failureRecovery);
    const recovered = await waitForTaskStatus(
      page,
      retried.task_id,
      "COMPLETED",
    );
    expect(recovered.task.committed_answer).toContain(PROMPTS.failureRecovery);

    await waitForTerminalUi(page);
    await expect(await finalAssistantBody(page)).toContainText(
      PROMPTS.failureRecovery,
    );

    const retriedDetail = await getConversationDetail(
      page,
      failed.conversation_id,
    );
    expect(retriedDetail.messages.map((message) => message.role)).toEqual([
      "user",
      "user",
      "assistant",
    ]);
    expect(retriedDetail.messages[0].content).toBe(PROMPTS.failure);
    expect(retriedDetail.messages[1].content).toBe(PROMPTS.failureRecovery);
    expect(retriedDetail.messages[2].content).toContain(
      PROMPTS.failureRecovery,
    );
  });
});

test("I. desktop layout has a visible sidebar and no horizontal overflow", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");

  await expect(page.locator("#sidebar")).toBeVisible();
  await expect(page.locator("#sidebar-close-button")).toBeHidden();
  await expect(page.locator("#sidebar-backdrop")).toBeHidden();
  await expect(page.locator("#composer-input")).toBeVisible();
  await expectNoHorizontalOverflow(page);

  const box = await page.locator("#sidebar").boundingBox();
  expect(box).not.toBeNull();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x).toBeLessThanOrEqual(1);
  expect(box.width).toBeGreaterThan(200);
});

test.describe("mobile layout", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("J. opens and closes the mobile drawer without overflow", async ({
    page,
  }) => {
    await page.goto("/");
    const toggle = page.locator("#sidebar-toggle");
    await expect(toggle).toBeVisible();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#app-shell")).not.toHaveClass(/sidebar-open/);
    await expectNoHorizontalOverflow(page);

    await toggle.click();
    await expect(page.locator("#app-shell")).toHaveClass(/sidebar-open/);
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#sidebar-close-button")).toBeVisible();
    await expect(page.locator("#sidebar-backdrop")).toBeVisible();
    await expect
      .poll(async () => {
        const box = await page.locator("#sidebar").boundingBox();
        return box ? box.x : -999;
      })
      .toBeGreaterThanOrEqual(-1);
    const box = await page.locator("#sidebar").boundingBox();
    expect(box).not.toBeNull();
    expect(box.x + box.width).toBeLessThanOrEqual(391);
    await expectNoHorizontalOverflow(page);

    await page.locator("#sidebar-close-button").click();
    await expect(page.locator("#app-shell")).not.toHaveClass(/sidebar-open/);
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#sidebar-backdrop")).toBeHidden();
    await expectNoHorizontalOverflow(page);

    const created = await sendMessage(page, PROMPTS.mobile);
    await waitForTaskStatus(page, created.task_id, "COMPLETED");
    await waitForTerminalUi(page);
    await expect(await finalAssistantBody(page)).toContainText(PROMPTS.mobile);
    await expectNoHorizontalOverflow(page);
  });
});
