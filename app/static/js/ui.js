import {
  ApiError,
  createClientInstructionId,
  createConversation,
  getAuthStatus,
  getConversation,
  getHealth,
  getTaskSnapshot,
  listConversations,
  login as apiLogin,
  logout as apiLogout,
  postInstruction,
  sendConversationMessage,
  setCsrfToken,
  stopTask,
} from "./api.js";
import { connectTaskEvents } from "./events.js";
import { render } from "./render.js";
import {
  canSendInstruction,
  canSubmitComposer,
  currentTask,
  isGenerationRunning,
  isStoppingNow,
  isTerminalStatus,
  loadStoredConversationId,
  pushNotification,
  removeNotification,
  resetConversationView,
  resetDraftBuffer,
  setConversationDetail,
  setSnapshot,
  state,
  storeConversationId,
  upsertConversationSummary,
} from "./state.js";

let refs = null;
let activeEventStream = null;
let connectedTaskId = null;
let snapshotRequest = null;
let conversationRequest = null;
let hasConnectedOnce = false;
const toastTimers = new Map();
let authState = {
  required: false,
  authenticated: true,
  userId: null,
};

function getRefs() {
  return {
    appShell: document.getElementById("app-shell"),
    sidebar: document.getElementById("sidebar"),
    sidebarToggle: document.getElementById("sidebar-toggle"),
    sidebarCloseButton: document.getElementById("sidebar-close-button"),
    sidebarBackdrop: document.getElementById("sidebar-backdrop"),
    newChatButton: document.getElementById("new-chat-button"),
    conversationList: document.getElementById("conversation-list"),
    conversationListEmpty: document.getElementById("conversation-list-empty"),
    aboutButton: document.getElementById("about-button"),
    aboutDialog: document.getElementById("about-dialog"),
    authOverlay: document.getElementById("auth-overlay"),
    loginForm: document.getElementById("login-form"),
    authToken: document.getElementById("auth-token"),
    loginError: document.getElementById("login-error"),
    loginButton: document.getElementById("login-button"),
    logoutButton: document.getElementById("logout-button"),
    accountLabel: document.getElementById("account-label"),
    providerBadge: document.getElementById("provider-badge"),
    conversationTitle: document.getElementById("conversation-title"),
    modelLabel: document.getElementById("model-label"),
    connectionStatus: document.getElementById("connection-status"),
    connectionText: document.getElementById("connection-text"),
    noticeRegion: document.getElementById("notice-region"),
    chatScroll: document.getElementById("chat-scroll"),
    emptyState: document.getElementById("empty-state"),
    examplePrompts: document.getElementById("example-prompts"),
    messageList: document.getElementById("message-list"),
    liveStatus: document.getElementById("live-status"),
    liveStatusText: document.getElementById("live-status-text"),
    composerForm: document.getElementById("composer-form"),
    composerInput: document.getElementById("composer-input"),
    sendButton: document.getElementById("send-button"),
    stopButton: document.getElementById("stop-button"),
    toastRegion: document.getElementById("toast-region"),
  };
}

/* ------------------------------------------------------------------ *
 * Small UI helpers                                                     *
 * ------------------------------------------------------------------ */

function notify(level, message) {
  const entry = pushNotification(level, message);
  render(refs);
  const ttl = level === "error" ? 9000 : 6000;
  const timer = window.setTimeout(() => {
    removeNotification(entry.id);
    toastTimers.delete(entry.id);
    render(refs);
  }, ttl);
  toastTimers.set(entry.id, timer);
}

function dismissToast(id) {
  const timer = toastTimers.get(id);
  if (timer) {
    window.clearTimeout(timer);
    toastTimers.delete(id);
  }
  removeNotification(id);
  render(refs);
}

function setConnection(connection) {
  state.connection = connection;
  render(refs);
}

function closeEventStream() {
  if (activeEventStream) {
    activeEventStream.close();
    activeEventStream = null;
  }
  connectedTaskId = null;
  hasConnectedOnce = false;
}

function isNearChatBottom() {
  const element = refs?.chatScroll;
  if (!element) {
    return true;
  }
  return element.scrollHeight - element.scrollTop - element.clientHeight < 140;
}

function scrollChatToBottom() {
  const element = refs?.chatScroll;
  if (element) {
    element.scrollTop = element.scrollHeight;
  }
}

function renderAndMaybeScroll(forceScroll = false) {
  render(refs);
  if (forceScroll) {
    scrollChatToBottom();
  }
}

function autoResizeComposer() {
  const input = refs?.composerInput;
  if (!input) {
    return;
  }
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 200)}px`;
}

function focusComposer() {
  refs?.composerInput?.focus();
}

function setSidebarOpen(open) {
  state.sidebarOpen = open;
  render(refs);
  if (open) {
    refs?.sidebarCloseButton?.focus();
  } else {
    refs?.sidebarToggle?.focus();
  }
}

/* ------------------------------------------------------------------ *
 * Authentication                                                       *
 * ------------------------------------------------------------------ */

function applyAuthStatus(status) {
  authState = {
    required: Boolean(status?.auth_required),
    authenticated: Boolean(status?.authenticated),
    userId: status?.user_id || null,
  };
  setCsrfToken(status?.csrf_token || "");
  if (refs?.accountLabel) {
    refs.accountLabel.hidden = !authState.required;
    refs.accountLabel.textContent = authState.userId
      ? `Signed in as ${authState.userId}`
      : "";
  }
  if (refs?.logoutButton) {
    refs.logoutButton.hidden = !authState.required;
  }
}

function showLogin(message = "") {
  closeEventStream();
  if (refs?.authOverlay) {
    refs.authOverlay.hidden = false;
  }
  if (refs?.appShell) {
    refs.appShell.hidden = true;
  }
  if (refs?.loginError) {
    refs.loginError.textContent = message;
  }
  if (refs?.loginButton) {
    refs.loginButton.disabled = false;
  }
  window.setTimeout(() => refs?.authToken?.focus(), 0);
}

function hideLogin() {
  if (refs?.authOverlay) {
    refs.authOverlay.hidden = true;
  }
  if (refs?.appShell) {
    refs.appShell.hidden = false;
  }
  if (refs?.authToken) {
    refs.authToken.value = "";
  }
}

async function ensureAuthenticated() {
  try {
    const status = await getAuthStatus();
    applyAuthStatus(status);
    if (authState.required && !authState.authenticated) {
      showLogin();
      return false;
    }
    hideLogin();
    return true;
  } catch {
    // Let the normal bootstrap path report an unreachable server.
    hideLogin();
    return true;
  }
}

async function handleLogin(event) {
  event.preventDefault();
  const token = refs?.authToken?.value || "";
  if (!token) {
    if (refs?.loginError) {
      refs.loginError.textContent = "Enter the access token.";
    }
    return;
  }
  if (refs?.loginButton) {
    refs.loginButton.disabled = true;
    refs.loginButton.textContent = "Signing in…";
  }
  if (refs?.loginError) {
    refs.loginError.textContent = "";
  }
  try {
    const status = await apiLogin(token);
    applyAuthStatus(status);
    hideLogin();
    await bootstrap();
  } catch (error) {
    if (refs?.loginError) {
      refs.loginError.textContent =
        error instanceof ApiError && error.status === 401
          ? "That access token was not accepted."
          : error instanceof Error
            ? error.message
            : "Could not sign in.";
    }
  } finally {
    if (refs?.loginButton) {
      refs.loginButton.disabled = false;
      refs.loginButton.textContent = "Sign in";
    }
  }
}

async function handleLogout() {
  try {
    await apiLogout();
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) {
      notify(
        "warn",
        error instanceof Error ? error.message : "Could not sign out cleanly.",
      );
    }
  } finally {
    setCsrfToken("");
    authState = { required: true, authenticated: false, userId: null };
    closeEventStream();
    resetConversationView();
    state.conversations = [];
    render(refs);
    showLogin("You have been signed out.");
  }
}

function handleUnauthorized() {
  if (authState.required && !refs?.authOverlay?.hidden) {
    return;
  }
  setCsrfToken("");
  authState = { required: true, authenticated: false, userId: null };
  showLogin("Your session expired. Sign in again.");
}


/* ------------------------------------------------------------------ *
 * Conversation loading                                                 *
 * ------------------------------------------------------------------ */

async function loadConversations({ silent = false } = {}) {
  try {
    const conversations = await listConversations();
    state.conversations = Array.isArray(conversations) ? conversations : [];
    render(refs);
  } catch (error) {
    if (!silent) {
      notify(
        "warn",
        error instanceof Error
          ? error.message
          : "Could not load conversations.",
      );
    }
  }
}

async function openConversation(conversationId, { silent = false } = {}) {
  if (!conversationId) {
    return;
  }
  closeEventStream();
  state.isLoadingConversation = true;
  state.conversationId = conversationId;
  state.conversation = null;
  state.messages = [];
  state.pendingUserText = "";
  state.activeTaskId = null;
  state.snapshot = null;
  state.newTaskAdvisory = null;
  state.isStopping = false;
  resetDraftBuffer(null, "");
  storeConversationId(conversationId);
  setConnection("connecting");
  render(refs);

  try {
    const detail = await getConversation(conversationId);
    if (state.conversationId !== conversationId) {
      return;
    }
    setConversationDetail(detail);
    state.isLoadingConversation = false;
    state.lastError = null;
    renderAndMaybeScroll(true);

    if (detail.active_task_id) {
      connectEventsForTask(detail.active_task_id);
    } else {
      setConnection("disconnected");
    }
  } catch (error) {
    if (state.conversationId !== conversationId) {
      return;
    }
    state.isLoadingConversation = false;
    if (error instanceof ApiError && error.status === 404) {
      resetConversationView();
      state.connection = "disconnected";
      render(refs);
      notify("warn", "That conversation was not found. Starting fresh.");
      await loadConversations({ silent: true });
    } else {
      setConnection("error");
      if (!silent) {
        notify(
          "error",
          error instanceof Error
            ? error.message
            : "Could not load the conversation.",
        );
      }
    }
  }
}

async function refreshConversation({ silent = false } = {}) {
  const conversationId = state.conversationId;
  if (!conversationId) {
    return null;
  }
  if (conversationRequest) {
    return conversationRequest;
  }

  conversationRequest = (async () => {
    try {
      const detail = await getConversation(conversationId);
      if (state.conversationId !== conversationId) {
        return null;
      }
      setConversationDetail(detail);
      render(refs);

      if (detail.active_task_id) {
        if (detail.active_task_id !== connectedTaskId) {
          connectEventsForTask(detail.active_task_id);
        }
      } else if (connectedTaskId) {
        closeEventStream();
        setConnection("disconnected");
      } else if (state.connection === "checking") {
        setConnection("disconnected");
      }
      return detail;
    } catch (error) {
      if (state.conversationId !== conversationId) {
        return null;
      }
      if (error instanceof ApiError && error.status === 404) {
        closeEventStream();
        resetConversationView();
        setConnection("disconnected");
        notify("warn", "That conversation was not found. Starting fresh.");
        await loadConversations({ silent: true });
        return null;
      }
      if (!silent) {
        notify(
          "error",
          error instanceof Error
            ? error.message
            : "Could not refresh the conversation.",
        );
      }
      return null;
    } finally {
      conversationRequest = null;
    }
  })();

  return conversationRequest;
}

async function startNewChat() {
  closeEventStream();
  resetConversationView();
  state.sidebarOpen = false;
  if (refs.composerInput) {
    refs.composerInput.value = "";
    autoResizeComposer();
  }
  state.connection = "disconnected";
  render(refs);
  focusComposer();
}

async function ensureConversation() {
  if (state.conversationId) {
    return state.conversationId;
  }
  state.isCreatingConversation = true;
  render(refs);
  try {
    const conversation = await createConversation();
    upsertConversationSummary(conversation);
    storeConversationId(conversation.id);
    state.conversation = conversation;
    state.messages = [];
    render(refs);
    return conversation.id;
  } finally {
    state.isCreatingConversation = false;
  }
}

/* ------------------------------------------------------------------ *
 * Task reconciliation and SSE                                          *
 * ------------------------------------------------------------------ */

async function reconcileActiveTask(taskId, { silent = false } = {}) {
  if (!taskId || taskId !== state.activeTaskId) {
    return null;
  }
  if (snapshotRequest) {
    return snapshotRequest;
  }

  snapshotRequest = (async () => {
    try {
      const snapshot = await getTaskSnapshot(taskId);
      if (taskId !== state.activeTaskId) {
        return null;
      }
      setSnapshot(snapshot);
      state.isAwaitingSnapshot = false;
      if (isTerminalStatus(snapshot.task.status)) {
        state.isStopping = false;
      }
      render(refs);
      if (isTerminalStatus(snapshot.task.status)) {
        void refreshConversation({ silent: true });
      }
      return snapshot;
    } catch (error) {
      if (taskId !== state.activeTaskId) {
        return null;
      }
      if (error instanceof ApiError && error.status === 404) {
        state.activeTaskId = null;
        state.snapshot = null;
        resetDraftBuffer(null, "");
        closeEventStream();
        setConnection("disconnected");
        notify("warn", "The active response is no longer available.");
        void refreshConversation({ silent: true });
        return null;
      }
      if (!silent) {
        notify(
          "error",
          error instanceof Error
            ? error.message
            : "Could not refresh the response state.",
        );
      }
      return null;
    } finally {
      snapshotRequest = null;
    }
  })();

  return snapshotRequest;
}

function handleSnapshotEvent(data) {
  const taskId = data?.task?.id;
  if (!taskId || taskId !== state.activeTaskId) {
    return;
  }
  setSnapshot(data);
  state.isAwaitingSnapshot = false;
  if (isTerminalStatus(data.task.status)) {
    state.isStopping = false;
  }
  renderAndMaybeScroll(true);
  if (isTerminalStatus(data.task.status)) {
    void refreshConversation({ silent: true });
  }
}

function handleTokenDelta(data) {
  const version = data?.generation_version;
  const text = data?.text;
  const offset = data?.offset;

  if (
    typeof version !== "number" ||
    typeof text !== "string" ||
    typeof offset !== "number"
  ) {
    void reconcileActiveTask(state.activeTaskId, { silent: true });
    return;
  }

  if (state.sse.generationVersion !== version) {
    void reconcileActiveTask(state.activeTaskId, { silent: true });
    return;
  }

  if (offset !== state.sse.draftText.length) {
    void reconcileActiveTask(state.activeTaskId, { silent: true });
    return;
  }

  const stickToBottom = isNearChatBottom();
  state.sse.draftText += text;
  if (state.snapshot) {
    state.snapshot.working_draft = state.sse.draftText;
    state.snapshot.working_draft_generation_version = version;
  }
  render(refs);
  if (stickToBottom) {
    scrollChatToBottom();
  }
}

function messageForStreamEvent(type, data) {
  switch (type) {
    case "instruction_accepted":
      return { level: "info", message: "Instruction accepted. Updating the response…" };
    case "generation_invalidated":
      return { level: "info", message: "Preparing an updated response…" };
    case "generation_restarted":
      return { level: "info", message: "Replacement response started." };
    case "draft_preserved":
      return { level: "info", message: "The previous partial draft was preserved." };
    case "generation_completed":
      return { level: "success", message: "Response complete." };
    case "generation_failed":
      return {
        level: "error",
        message:
          typeof data?.error_message === "string"
            ? data.error_message
            : "The response failed.",
      };
    case "generation_cancelled":
      return { level: "info", message: "Previous response cancelled." };
    case "task_stopped":
      return { level: "info", message: "Response stopped." };
    case "error":
      return {
        level: "error",
        message:
          typeof data?.message === "string"
            ? data.message
            : "A streaming error was reported.",
      };
    default:
      return null;
  }
}

function handleStreamEvent(event) {
  if (event.type === "snapshot") {
    handleSnapshotEvent(event.data);
    return;
  }

  const taskId = event.data?.task_id;
  if (taskId && taskId !== state.activeTaskId) {
    return;
  }

  if (event.type === "token_delta") {
    handleTokenDelta(event.data);
    return;
  }

  if (event.type === "checkpoint") {
    return;
  }

  if (event.type === "resync_required") {
    notify("warn", "Live updates were out of sync. Refreshing…");
    void reconcileActiveTask(state.activeTaskId, { silent: true });
    return;
  }

  const message = messageForStreamEvent(event.type, event.data);
  if (message) {
    notify(message.level, message.message);
  }

  const terminal = [
    "generation_completed",
    "generation_failed",
    "task_stopped",
    "generation_cancelled",
  ].includes(event.type);
  if (terminal) {
    state.isStopping = false;
  }

  void reconcileActiveTask(state.activeTaskId, { silent: true });
  if (terminal) {
    void refreshConversation({ silent: true });
  }
  render(refs);
}

function connectEventsForTask(taskId) {
  if (!taskId) {
    return;
  }
  if (connectedTaskId === taskId && activeEventStream) {
    return;
  }
  closeEventStream();
  connectedTaskId = taskId;
  hasConnectedOnce = false;
  setConnection("connecting");

  activeEventStream = connectTaskEvents({
    taskId,
    onOpen: () => {
      const reconnected = hasConnectedOnce;
      hasConnectedOnce = true;
      setConnection("connected");
      if (reconnected) {
        notify("info", "Reconnected. Synchronizing the response…");
        void reconcileActiveTask(taskId, { silent: true });
        void refreshConversation({ silent: true });
      }
    },
    onError: ({ closed } = {}) => {
      if (taskId !== state.activeTaskId) {
        return;
      }
      if (closed) {
        setConnection("error");
        notify(
          "error",
          "The live connection closed. Refresh the page to reconnect.",
        );
        return;
      }
      setConnection("reconnecting");
    },
    onEvent: (event) => {
      handleStreamEvent(event);
    },
  });
}

/* ------------------------------------------------------------------ *
 * Sending messages, instructions, and stopping                         *
 * ------------------------------------------------------------------ */

async function sendNewMessage(text) {
  let conversationId;
  try {
    conversationId = await ensureConversation();
  } catch (error) {
    notify(
      "error",
      error instanceof Error
        ? error.message
        : "Could not start a conversation.",
    );
    return;
  }

  state.isSendingMessage = true;
  state.isAwaitingSnapshot = true;
  state.pendingUserText = text;
  state.newTaskAdvisory = null;
  state.isStopping = false;
  render(refs);
  scrollChatToBottom();

  try {
    const result = await sendConversationMessage(conversationId, text);
    if (state.conversationId !== conversationId) {
      return;
    }
    state.activeTaskId = result.task_id;
    state.snapshot = null;
    resetDraftBuffer(null, "");

    const detail = await getConversation(conversationId);
    if (state.conversationId !== conversationId) {
      return;
    }
    setConversationDetail(detail);
    state.isAwaitingSnapshot = false;
    renderAndMaybeScroll(true);

    if (detail.active_task_id) {
      connectEventsForTask(detail.active_task_id);
    } else {
      setConnection("disconnected");
    }
    void loadConversations({ silent: true });
  } catch (error) {
    state.isAwaitingSnapshot = false;
    state.pendingUserText = "";
    if (refs.composerInput && !refs.composerInput.value.trim()) {
      refs.composerInput.value = text;
      autoResizeComposer();
    }
    if (error instanceof ApiError && error.status === 409) {
      notify("warn", error.message);
      void refreshConversation({ silent: true });
    } else if (error instanceof ApiError && error.status === 404) {
      resetConversationView();
      state.connection = "disconnected";
      notify("warn", "That conversation was not found. Starting fresh.");
    } else {
      notify(
        "error",
        error instanceof Error ? error.message : "Could not send the message.",
      );
    }
  } finally {
    state.isSendingMessage = false;
    state.pendingUserText = "";
    render(refs);
    focusComposer();
  }
}

async function sendInstruction(text) {
  const task = currentTask();
  if (!task || !canSendInstruction()) {
    return;
  }

  const clientInstructionId = createClientInstructionId();
  state.isSendingInstruction = true;
  state.newTaskAdvisory = null;
  if (refs.composerInput) {
    refs.composerInput.value = "";
    autoResizeComposer();
  }
  render(refs);

  try {
    const result = await postInstruction(
      task.id,
      text,
      clientInstructionId,
    );
    if (task.id !== state.activeTaskId) {
      return;
    }

    if (result.duplicate) {
      notify("info", "That instruction was already accepted.");
    } else {
      notify(
        "info",
        `Update #${result.sequence_no} accepted${result.kind ? ` (${result.kind})` : ""}.`,
      );
    }

    if (result.requires_new_task) {
      state.newTaskAdvisory =
        result.message ||
        "This looks like a new request. It was recorded as an instruction, but PromptFlow did not start a new conversation automatically.";
    }

    await reconcileActiveTask(task.id);
  } catch (error) {
    if (refs.composerInput && !refs.composerInput.value.trim()) {
      refs.composerInput.value = text;
      autoResizeComposer();
    }
    if (error instanceof ApiError && error.status === 409) {
      notify("warn", error.message);
      await reconcileActiveTask(task.id, { silent: true });
    } else if (error instanceof ApiError && error.status === 404) {
      resetConversationView();
      setConnection("disconnected");
      notify("warn", "The active response is no longer available.");
    } else {
      notify(
        "error",
        error instanceof Error
          ? error.message
          : "Could not send the instruction.",
      );
    }
  } finally {
    state.isSendingInstruction = false;
    render(refs);
    focusComposer();
  }
}

async function handleComposerSubmit(event) {
  event.preventDefault();
  if (!canSubmitComposer()) {
    return;
  }
  if (isStoppingNow()) {
    notify("info", "Wait for the current response to stop first.");
    return;
  }

  const text = refs.composerInput.value.trim();
  if (!text) {
    focusComposer();
    return;
  }

  if (isGenerationRunning()) {
    await sendInstruction(text);
  } else {
    await sendNewMessage(text);
  }
}

async function handleStop() {
  const task = currentTask();
  if (!task || !task.id) {
    return;
  }
  state.isStopping = true;
  notify("info", "Stopping the response and waiting for the server…");
  render(refs);

  try {
    const result = await stopTask(task.id);
    if (task.id !== state.activeTaskId) {
      return;
    }
    if (result.changed) {
      notify("info", "Stop accepted. Finishing cleanup…");
    } else {
      notify("info", "Stop was already requested.");
    }
    await reconcileActiveTask(task.id, { silent: true });
  } catch (error) {
    state.isStopping = false;
    if (error instanceof ApiError && error.status === 409) {
      notify("warn", error.message);
      await reconcileActiveTask(task.id, { silent: true });
    } else if (error instanceof ApiError && error.status === 404) {
      resetConversationView();
      setConnection("disconnected");
      notify("warn", "The active response is no longer available.");
    } else {
      notify(
        "error",
        error instanceof Error
          ? error.message
          : "Could not stop the response.",
      );
    }
  } finally {
    const latest = currentTask();
    if (!latest || isTerminalStatus(latest.status)) {
      state.isStopping = false;
    }
    render(refs);
    focusComposer();
  }
}

async function refreshHealth() {
  try {
    const health = await getHealth();
    state.providerLabel = health?.provider || "";
    state.modelLabel = health?.model || "";
    if (!state.activeTaskId && state.connection === "checking") {
      state.connection = "disconnected";
    }
    render(refs);
    return true;
  } catch {
    if (!state.activeTaskId) {
      state.connection = "error";
      notify(
        "error",
        "The PromptFlow server is not reachable. Start the server and refresh.",
      );
    }
    return false;
  }
}

/* ------------------------------------------------------------------ *
 * Event wiring                                                         *
 * ------------------------------------------------------------------ */

function bindEvents() {
  refs.newChatButton.addEventListener("click", () => {
    void startNewChat();
  });

  refs.conversationList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-conversation-id]");
    if (!button) {
      return;
    }
    state.sidebarOpen = false;
    void openConversation(button.dataset.conversationId);
  });

  refs.sidebarToggle.addEventListener("click", () => {
    setSidebarOpen(!state.sidebarOpen);
  });
  refs.sidebarCloseButton.addEventListener("click", () => {
    setSidebarOpen(false);
  });
  refs.sidebarBackdrop.addEventListener("click", () => {
    setSidebarOpen(false);
  });

  refs.aboutButton.addEventListener("click", () => {
    refs.aboutDialog?.showModal?.();
  });

  refs.composerForm.addEventListener("submit", (event) => {
    void handleComposerSubmit(event);
  });

  refs.composerInput.addEventListener("input", () => {
    autoResizeComposer();
    render(refs);
  });

  refs.composerInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) {
      return;
    }
    event.preventDefault();
    refs.composerForm.requestSubmit();
  });

  refs.stopButton.addEventListener("click", () => {
    void handleStop();
  });

  refs.examplePrompts.addEventListener("click", (event) => {
    const button = event.target.closest("[data-example-prompt]");
    if (!button) {
      return;
    }
    refs.composerInput.value = button.dataset.examplePrompt || "";
    autoResizeComposer();
    render(refs);
    focusComposer();
  });

  refs.noticeRegion.addEventListener("click", (event) => {
    const action = event.target.closest("[data-action='new-chat']");
    if (action) {
      void startNewChat();
    }
  });

  refs.toastRegion.addEventListener("click", (event) => {
    const dismiss = event.target.closest("[data-dismiss-id]");
    if (dismiss) {
      dismissToast(dismiss.dataset.dismissId);
    }
  });

  refs.loginForm?.addEventListener("submit", (event) => {
    void handleLogin(event);
  });

  refs.logoutButton?.addEventListener("click", () => {
    void handleLogout();
  });

  globalThis.addEventListener("promptflow:unauthorized", handleUnauthorized);
}

async function bootstrap() {
  render(refs);
  await refreshHealth();
  await loadConversations({ silent: true });

  const storedConversationId = loadStoredConversationId();
  if (storedConversationId) {
    await openConversation(storedConversationId, { silent: true });
  } else {
    if (state.connection === "checking") {
      state.connection = "disconnected";
    }
    render(refs);
  }
  autoResizeComposer();
  focusComposer();
}

export async function initApp() {
  refs = getRefs();
  bindEvents();
  if (!(await ensureAuthenticated())) {
    render(refs);
    return;
  }
  await bootstrap();
}
