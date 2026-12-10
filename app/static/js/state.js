const STORAGE_KEY = "promptflow.conversationId";

const ACTIVE_STATUSES = new Set(["GENERATING", "REVISING", "UPDATE_PENDING"]);
const TERMINAL_STATUSES = new Set([
  "COMPLETED",
  "FAILED",
  "STOPPED",
  "INTERRUPTED",
  "IDLE",
]);
const STOPPING_STATUSES = new Set(["CANCELLING"]);

export const state = {
  conversationId: null,
  conversation: null,
  conversations: [],
  messages: [],
  pendingUserText: "",
  activeTaskId: null,
  snapshot: null,
  connection: "checking", // checking | disconnected | connecting | connected | reconnecting | error
  modelLabel: "",
  providerLabel: "",
  isLoadingConversation: false,
  isCreatingConversation: false,
  isSendingMessage: false,
  isAwaitingSnapshot: false,
  isSendingInstruction: false,
  isStopping: false,
  notifications: [],
  lastError: null,
  newTaskAdvisory: null,
  sidebarOpen: false,
  sse: {
    generationVersion: null,
    draftText: "",
  },
};

export function loadStoredConversationId() {
  try {
    return sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function storeConversationId(conversationId) {
  state.conversationId = conversationId;
  try {
    if (conversationId) {
      sessionStorage.setItem(STORAGE_KEY, conversationId);
    } else {
      sessionStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // sessionStorage may be unavailable; in-memory state still works.
  }
}

export function resetConversationView() {
  state.conversationId = null;
  state.conversation = null;
  state.messages = [];
  state.pendingUserText = "";
  state.activeTaskId = null;
  state.snapshot = null;
  state.isSendingMessage = false;
  state.isAwaitingSnapshot = false;
  state.isSendingInstruction = false;
  state.isStopping = false;
  state.lastError = null;
  state.newTaskAdvisory = null;
  resetDraftBuffer(null, "");
  storeConversationId(null);
}

export function setConversationDetail(detail) {
  const conversation = detail?.conversation || null;
  if (conversation) {
    state.conversation = conversation;
    state.conversationId = conversation.id;
    storeConversationId(conversation.id);
    upsertConversationSummary(conversation);
  }
  state.messages = Array.isArray(detail?.messages) ? detail.messages : [];
  state.pendingUserText = "";
  state.activeTaskId = detail?.active_task_id || null;
  if (detail?.active_task) {
    setSnapshot(detail.active_task);
  } else {
    state.snapshot = null;
    resetDraftBuffer(null, "");
  }
}

export function upsertConversationSummary(conversation) {
  if (!conversation?.id) {
    return;
  }
  const index = state.conversations.findIndex(
    (item) => item.id === conversation.id,
  );
  const previous = index >= 0 ? state.conversations[index] : {};
  const summary = {
    id: conversation.id,
    title: conversation.title || previous.title || "New chat",
    created_at:
      conversation.created_at || previous.created_at || new Date().toISOString(),
    updated_at:
      conversation.updated_at || previous.updated_at || new Date().toISOString(),
  };
  if (index >= 0) {
    state.conversations.splice(index, 1);
  }
  state.conversations.push(summary);
  state.conversations.sort((left, right) =>
    String(right.updated_at || "").localeCompare(String(left.updated_at || "")),
  );
}

export function setSnapshot(snapshot) {
  state.snapshot = snapshot;
  state.activeTaskId = snapshot?.task?.id || state.activeTaskId;
  resetDraftBuffer(
    snapshot?.working_draft_generation_version ??
      snapshot?.generation?.version ??
      null,
    typeof snapshot?.working_draft === "string" ? snapshot.working_draft : "",
  );
}

export function resetDraftBuffer(generationVersion, draftText) {
  state.sse.generationVersion =
    typeof generationVersion === "number" ? generationVersion : null;
  state.sse.draftText = typeof draftText === "string" ? draftText : "";
}

export function currentTask() {
  return state.snapshot?.task || null;
}

export function currentInstructions() {
  return Array.isArray(state.snapshot?.instructions)
    ? state.snapshot.instructions
    : [];
}

export function isActiveStatus(status) {
  return ACTIVE_STATUSES.has(status);
}

export function isTerminalStatus(status) {
  return TERMINAL_STATUSES.has(status);
}

export function isStoppingStatus(status) {
  return STOPPING_STATUSES.has(status);
}

export function isGenerationRunning() {
  const task = currentTask();
  return Boolean(task && isActiveStatus(task.status));
}

export function isStoppingNow() {
  const task = currentTask();
  return state.isStopping || Boolean(task && isStoppingStatus(task.status));
}

export function canSendInstruction() {
  return isGenerationRunning() && !state.isSendingInstruction && !state.isStopping;
}

export function canStopTask() {
  const task = currentTask();
  if (!task || state.isStopping) {
    return false;
  }
  return isActiveStatus(task.status);
}

export function canSubmitComposer() {
  return (
    !state.isSendingMessage &&
    !state.isAwaitingSnapshot &&
    !state.isSendingInstruction &&
    !state.isStopping &&
    !state.isLoadingConversation &&
    !state.isCreatingConversation
  );
}

export function pushNotification(level, message) {
  const entry = {
    id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
    level,
    message,
    at: new Date().toISOString(),
  };
  state.notifications.unshift(entry);
  state.notifications = state.notifications.slice(0, 5);
  return entry;
}

export function removeNotification(id) {
  state.notifications = state.notifications.filter((item) => item.id !== id);
}
