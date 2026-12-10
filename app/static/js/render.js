import {
  canStopTask,
  canSubmitComposer,
  currentInstructions,
  currentTask,
  isGenerationRunning,
  isStoppingNow,
  isTerminalStatus,
  state,
} from "./state.js";

function clearNode(node) {
  if (!node) {
    return;
  }
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function make(tag, className, textValue) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  if (textValue !== undefined) {
    element.textContent = textValue;
  }
  return element;
}

function setText(node, value) {
  if (node) {
    node.textContent = value;
  }
}

function setConnectionLabel(connection) {
  switch (connection) {
    case "checking":
      return "Checking…";
    case "connecting":
      return "Connecting…";
    case "connected":
      return "Live";
    case "reconnecting":
      return "Reconnecting…";
    case "error":
      return "Offline";
    case "disconnected":
    default:
      return "Ready";
  }
}

function formatRelativeTime(isoString) {
  if (!isoString) {
    return "";
  }
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) {
    return "now";
  }
  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)}m`;
  }
  if (seconds < 86400) {
    return `${Math.floor(seconds / 3600)}h`;
  }
  return `${Math.floor(seconds / 86400)}d`;
}

function typingIndicator() {
  const wrapper = make("span", "typing-dots");
  wrapper.setAttribute("aria-hidden", "true");
  wrapper.appendChild(make("span"));
  wrapper.appendChild(make("span"));
  wrapper.appendChild(make("span"));
  return wrapper;
}

/* ---------------------------------------------------------------- *
 * Safe Markdown rendering (no innerHTML, no external dependency).   *
 * ---------------------------------------------------------------- */

function isBlockStart(line) {
  return (
    /^```/.test(line) ||
    /^#{1,3}\s+/.test(line) ||
    /^\s*[-*+]\s+/.test(line) ||
    /^\s*\d+[.)]\s+/.test(line)
  );
}

function appendInline(parent, text) {
  const pattern =
    /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_[^_\n]+_)/g;
  let lastIndex = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parent.appendChild(
        document.createTextNode(text.slice(lastIndex, match.index)),
      );
    }
    const token = match[0];
    if (token.startsWith("`")) {
      parent.appendChild(make("code", "inline-code", token.slice(1, -1)));
    } else if (token.startsWith("**") || token.startsWith("__")) {
      parent.appendChild(make("strong", null, token.slice(2, -2)));
    } else {
      parent.appendChild(make("em", null, token.slice(1, -1)));
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIndex)));
  }
}

function renderMarkdown(container, source) {
  const lines = String(source || "")
    .replace(/\r\n/g, "\n")
    .split("\n");
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (line.startsWith("```")) {
      const language = line.slice(3).trim();
      index += 1;
      const codeLines = [];
      while (index < lines.length && !lines[index].startsWith("```")) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) {
        index += 1;
      }
      const pre = make("pre", "code-block");
      const code = make("code", null, codeLines.join("\n"));
      if (language) {
        code.dataset.language = language;
      }
      pre.appendChild(code);
      container.appendChild(pre);
      continue;
    }

    const heading = line.match(/^(#{1,3})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      const element = document.createElement(`h${level}`);
      appendInline(element, heading[2]);
      container.appendChild(element);
      index += 1;
      continue;
    }

    if (/^\s*[-*+]\s+/.test(line)) {
      const list = make("ul", "message-list-block");
      while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
        const item = make("li");
        appendInline(item, lines[index].replace(/^\s*[-*+]\s+/, ""));
        list.appendChild(item);
        index += 1;
      }
      container.appendChild(list);
      continue;
    }

    if (/^\s*\d+[.)]\s+/.test(line)) {
      const list = make("ol", "message-list-block");
      while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
        const item = make("li");
        appendInline(item, lines[index].replace(/^\s*\d+[.)]\s+/, ""));
        list.appendChild(item);
        index += 1;
      }
      container.appendChild(list);
      continue;
    }

    if (line.trim() === "") {
      index += 1;
      continue;
    }

    const paragraphLines = [line];
    index += 1;
    while (
      index < lines.length &&
      lines[index].trim() !== "" &&
      !isBlockStart(lines[index])
    ) {
      paragraphLines.push(lines[index]);
      index += 1;
    }
    const paragraph = make("p");
    paragraphLines.forEach((paragraphLine, lineIndex) => {
      if (lineIndex > 0) {
        paragraph.appendChild(document.createElement("br"));
      }
      appendInline(paragraph, paragraphLine);
    });
    container.appendChild(paragraph);
  }
}

/* ---------------------------------------------------------------- *
 * Messages                                                          *
 * ---------------------------------------------------------------- */

function copyTextFallback(value) {
  const area = document.createElement("textarea");
  area.value = value;
  area.setAttribute("readonly", "readonly");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  }
  document.body.removeChild(area);
  return copied;
}

function copyButton(content) {
  const button = make("button", "copy-button", "Copy");
  button.type = "button";
  button.setAttribute("aria-label", "Copy response");
  button.addEventListener("click", async () => {
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
        copied = true;
      } else {
        copied = copyTextFallback(content);
      }
    } catch {
      copied = copyTextFallback(content);
    }
    button.textContent = copied ? "Copied" : "Copy failed";
    window.setTimeout(() => {
      button.textContent = "Copy";
    }, 1600);
  });
  return button;
}

function assistantNode(content, { live = false, waiting = false, final = false } = {}) {
  const article = make(
    "article",
    `message message-assistant${live ? " message-live" : ""}${final ? " message-final" : ""}`,
  );
  article.setAttribute("aria-label", "PromptFlow response");

  const avatar = make("div", "avatar", "PF");
  avatar.setAttribute("aria-hidden", "true");

  const main = make("div", "message-main");
  const meta = make("div", "message-meta");
  meta.appendChild(make("span", "message-author", "PromptFlow"));
  if (live) {
    meta.appendChild(make("span", "message-badge", "responding"));
  }
  main.appendChild(meta);

  const body = make("div", "message-body");
  if (waiting) {
    body.appendChild(typingIndicator());
  } else {
    renderMarkdown(body, content);
  }
  main.appendChild(body);

  if (!waiting && content) {
    main.appendChild(copyButton(content));
  }

  article.appendChild(avatar);
  article.appendChild(main);
  return article;
}

function userNode(content) {
  const article = make("article", "message message-user");
  article.setAttribute("aria-label", "Your message");
  const main = make("div", "message-main");
  const body = make("div", "message-body message-body-user");
  body.textContent = content;
  main.appendChild(body);
  article.appendChild(main);
  return article;
}

function systemNode(content, tone = "muted") {
  const article = make("article", `message message-system message-system-${tone}`);
  article.setAttribute("role", "note");
  const main = make("div", "message-main");
  const body = make("div", "message-body");
  body.textContent = content;
  main.appendChild(body);
  article.appendChild(main);
  return article;
}

function instructionUpdatesNode(instructions) {
  const wrapper = make("section", "instruction-updates");
  wrapper.setAttribute("aria-label", "Live instructions for this response");
  wrapper.appendChild(make("p", "instruction-updates-title", "Live updates"));

  const list = make("ol", "instruction-update-list");
  const visible = instructions.slice(-4);
  for (const instruction of visible) {
    const item = make(
      "li",
      `instruction-update${instruction.kind === "NEW_TASK" ? " instruction-update-warn" : ""}`,
    );
    item.appendChild(
      make("span", "instruction-seq", `#${instruction.sequence_no}`),
    );
    item.appendChild(
      make("span", "instruction-kind", instruction.kind || "UPDATE"),
    );
    item.appendChild(
      make("span", "instruction-text", instruction.content),
    );
    list.appendChild(item);
  }
  wrapper.appendChild(list);
  if (instructions.length > visible.length) {
    wrapper.appendChild(
      make(
        "p",
        "instruction-more",
        `${instructions.length - visible.length} earlier update(s)`,
      ),
    );
  }
  return wrapper;
}

function waitingNode() {
  return assistantNode("", { live: true, waiting: true });
}

function buildLiveTurn() {
  const task = currentTask();
  const activeTaskId = state.activeTaskId || task?.id || null;

  if (!activeTaskId) {
    return state.isAwaitingSnapshot ? waitingNode() : null;
  }

  const hasAssistant = state.messages.some(
    (message) =>
      message.task_id === activeTaskId && message.role === "assistant",
  );
  if (hasAssistant) {
    return null;
  }

  if (!task) {
    return state.isAwaitingSnapshot ? waitingNode() : null;
  }

  const fragment = document.createDocumentFragment();
  const instructions = currentInstructions();
  if (instructions.length > 0) {
    fragment.appendChild(instructionUpdatesNode(instructions));
  }

  if (isTerminalStatus(task.status)) {
    if (task.committed_answer) {
      fragment.appendChild(
        assistantNode(task.committed_answer, { final: true }),
      );
    } else if (task.status === "FAILED") {
      const generation = state.snapshot?.generation;
      fragment.appendChild(
        systemNode(
          generation?.error_message ||
            "The response failed. Send a message to try again.",
          "error",
        ),
      );
    } else if (task.status === "STOPPED") {
      fragment.appendChild(systemNode("Generation stopped.", "muted"));
    }
    return fragment;
  }

  const draft =
    state.sse.draftText ||
    (typeof state.snapshot?.working_draft === "string"
      ? state.snapshot.working_draft
      : "");
  fragment.appendChild(
    assistantNode(draft, {
      live: true,
      waiting: !draft,
    }),
  );
  return fragment;
}

function renderMessages(refs) {
  const list = refs.messageList;
  if (!list) {
    return;
  }
  clearNode(list);

  for (const message of state.messages) {
    if (message.role === "user") {
      list.appendChild(userNode(message.content));
    } else if (message.role === "assistant") {
      list.appendChild(assistantNode(message.content));
    }
  }

  if (state.pendingUserText) {
    list.appendChild(userNode(state.pendingUserText));
  }

  const liveTurn = buildLiveTurn();
  if (liveTurn) {
    list.appendChild(liveTurn);
  }

  const showEmpty =
    state.messages.length === 0 &&
    !state.pendingUserText &&
    !state.activeTaskId &&
    !state.isAwaitingSnapshot &&
    !state.isLoadingConversation &&
    !state.isCreatingConversation;
  if (refs.emptyState) {
    refs.emptyState.hidden = !showEmpty;
  }
}

function renderConversationList(refs) {
  const list = refs.conversationList;
  if (!list) {
    return;
  }
  clearNode(list);

  for (const conversation of state.conversations) {
    const item = document.createElement("li");
    const button = make("button", "conversation-item");
    button.type = "button";
    button.dataset.conversationId = conversation.id;
    if (conversation.id === state.conversationId) {
      button.classList.add("is-active");
      button.setAttribute("aria-current", "page");
    }
    const title = make(
      "span",
      "conversation-item-title",
      conversation.title || "New chat",
    );
    title.title = conversation.title || "New chat";
    const time = make(
      "span",
      "conversation-item-time",
      formatRelativeTime(conversation.updated_at),
    );
    button.appendChild(title);
    button.appendChild(time);
    item.appendChild(button);
    list.appendChild(item);
  }

  if (refs.conversationListEmpty) {
    refs.conversationListEmpty.hidden = state.conversations.length > 0;
  }
}

function renderHeader(refs) {
  setText(
    refs.conversationTitle,
    state.conversation?.title || "New chat",
  );

  const isMock = state.providerLabel === "mock";
  const provider = isMock
    ? "Mock provider"
    : state.providerLabel || "PromptFlow";
  const model = !isMock && state.modelLabel ? ` · ${state.modelLabel}` : "";
  setText(
    refs.modelLabel,
    isMock
      ? "Mock provider"
      : `PromptFlow${state.modelLabel ? model : ""}`,
  );
  setText(refs.providerBadge, `${provider}${model}`);

  if (refs.connectionStatus) {
    refs.connectionStatus.className = `connection-status connection-${state.connection}`;
  }
  setText(refs.connectionText, setConnectionLabel(state.connection));
}

function renderNotices(refs) {
  const region = refs.noticeRegion;
  if (!region) {
    return;
  }
  clearNode(region);

  if (state.newTaskAdvisory) {
    const notice = make("div", "notice notice-warn");
    notice.appendChild(
      make("span", "notice-text", state.newTaskAdvisory),
    );
    const action = make("button", "notice-action", "Start a new chat");
    action.type = "button";
    action.dataset.action = "new-chat";
    notice.appendChild(action);
    region.appendChild(notice);
  }
}

function renderToasts(refs) {
  const region = refs.toastRegion;
  if (!region) {
    return;
  }
  clearNode(region);

  for (const notification of state.notifications) {
    const toast = make(
      "div",
      `toast toast-${notification.level || "info"}`,
    );
    toast.setAttribute("role", "status");
    toast.appendChild(
      make("span", "toast-message", notification.message),
    );
    const dismiss = make("button", "toast-dismiss", "×");
    dismiss.type = "button";
    dismiss.setAttribute("aria-label", "Dismiss notification");
    dismiss.dataset.dismissId = notification.id;
    toast.appendChild(dismiss);
    region.appendChild(toast);
  }
}

function renderComposer(refs) {
  const running = isGenerationRunning();
  const stopping = isStoppingNow();

  if (refs.composerInput) {
    refs.composerInput.placeholder = running
      ? "Tell PromptFlow what to change…"
      : "Message PromptFlow…";
    refs.composerInput.disabled =
      state.isLoadingConversation || state.isCreatingConversation || stopping;
  }

  const hasText = Boolean(refs.composerInput?.value.trim());
  if (refs.sendButton) {
    refs.sendButton.textContent = running
      ? state.isSendingInstruction
        ? "Updating…"
        : "Update response"
      : state.isSendingMessage
        ? "Sending…"
        : "Send";
    refs.sendButton.disabled = !canSubmitComposer() || !hasText;
  }

  if (refs.stopButton) {
    refs.stopButton.hidden = !running && !stopping;
    refs.stopButton.disabled = !canStopTask();
    refs.stopButton.textContent = stopping ? "Stopping…" : "Stop generating";
  }

  if (refs.liveStatus) {
    let message = "";
    if (stopping) {
      message = "Stopping generation and waiting for the server…";
    } else if (state.isSendingInstruction) {
      message = "Updating the response with your instruction…";
    } else if (running) {
      message =
        "PromptFlow is responding. You can change its direction while it works.";
    } else if (state.isAwaitingSnapshot) {
      message = "Starting the response…";
    } else if (state.connection === "reconnecting") {
      message = "Reconnecting to live updates…";
    }
    refs.liveStatus.hidden = !message;
    setText(refs.liveStatusText, message);
  }
}

function renderSidebar(refs) {
  if (refs.appShell) {
    refs.appShell.classList.toggle("sidebar-open", state.sidebarOpen);
  }
  if (refs.sidebarBackdrop) {
    refs.sidebarBackdrop.hidden = !state.sidebarOpen;
  }
  if (refs.sidebarToggle) {
    refs.sidebarToggle.setAttribute(
      "aria-expanded",
      state.sidebarOpen ? "true" : "false",
    );
  }
}

export function render(refs) {
  renderSidebar(refs);
  renderHeader(refs);
  renderConversationList(refs);
  renderNotices(refs);
  renderMessages(refs);
  renderComposer(refs);
  renderToasts(refs);
}
