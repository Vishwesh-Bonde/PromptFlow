const JSON_HEADERS = {
  "Content-Type": "application/json",
};

async function parseResponseBody(response) {
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      return await response.json();
    } catch {
      return null;
    }
  }
  try {
    const text = await response.text();
    return text ? { detail: text } : null;
  } catch {
    return null;
  }
}

function errorMessageFromBody(body, fallback) {
  if (!body) {
    return fallback;
  }
  if (typeof body.detail === "string" && body.detail.trim()) {
    return body.detail;
  }
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail[0];
    if (first && typeof first.msg === "string") {
      return first.msg;
    }
  }
  if (typeof body.message === "string" && body.message.trim()) {
    return body.message;
  }
  return fallback;
}

export class ApiError extends Error {
  constructor(message, { status = 0, body = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: JSON_HEADERS,
      ...options,
    });
  } catch (error) {
    throw new ApiError("Could not reach the PromptFlow server.", { cause: error });
  }

  const body = await parseResponseBody(response);
  if (!response.ok) {
    throw new ApiError(
      errorMessageFromBody(body, `Request failed with status ${response.status}.`),
      { status: response.status, body },
    );
  }
  return body;
}

export function getHealth() {
  return request("/api/health", { method: "GET" });
}

export function createConversation() {
  return request("/api/conversations", {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function listConversations() {
  return request("/api/conversations", { method: "GET" });
}

export function getConversation(conversationId) {
  return request(`/api/conversations/${encodeURIComponent(conversationId)}`, {
    method: "GET",
  });
}

export function sendConversationMessage(conversationId, prompt) {
  return request(
    `/api/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "POST",
      body: JSON.stringify({ prompt }),
    },
  );
}

export function createTask(prompt) {
  return request("/api/tasks", {
    method: "POST",
    body: JSON.stringify({ prompt }),
  });
}

export function getTaskSnapshot(taskId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}`, { method: "GET" });
}

export function postInstruction(taskId, content, clientInstructionId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}/instructions`, {
    method: "POST",
    body: JSON.stringify({
      content,
      client_instruction_id: clientInstructionId,
    }),
  });
}

export function stopTask(taskId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}/stop`, {
    method: "POST",
  });
}

export function createClientInstructionId() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  return `instr-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
