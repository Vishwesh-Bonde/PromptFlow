export function connectTaskEvents({
  taskId,
  onOpen,
  onError,
  onEvent,
}) {
  const source = new EventSource(`/api/tasks/${encodeURIComponent(taskId)}/events`);
  let closed = false;

  source.onopen = () => {
    if (closed) {
      return;
    }
    onOpen?.();
  };

  source.onerror = () => {
    if (closed) {
      return;
    }
    // Native EventSource will retry automatically (readyState CONNECTING).
    // If the browser gives up, readyState becomes CLOSED.
    onError?.({ closed: source.readyState === EventSource.CLOSED });
  };

  const eventTypes = [
    "snapshot",
    "instruction_accepted",
    "generation_invalidated",
    "context_updated",
    "generation_restarted",
    "generation_started",
    "token_delta",
    "checkpoint",
    "draft_preserved",
    "generation_completed",
    "generation_failed",
    "generation_cancelled",
    "task_stopped",
    "status",
    "error",
    "resync_required",
  ];

  for (const type of eventTypes) {
    source.addEventListener(type, (event) => {
      if (closed) {
        return;
      }
      let data = {};
      try {
        data = event.data ? JSON.parse(event.data) : {};
      } catch {
        onError?.({ parseError: true, type });
        return;
      }
      onEvent?.({
        type,
        data,
        lastEventId: event.lastEventId || null,
      });
    });
  }

  return {
    close() {
      closed = true;
      source.close();
    },
    get readyState() {
      return source.readyState;
    },
  };
}
