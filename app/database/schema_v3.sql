-- PromptFlow schema migration 3: enforce one active task per conversation.
-- The partial unique index makes the invariant database-enforced, so two
-- concurrent message requests cannot both create an active generation.

CREATE UNIQUE INDEX IF NOT EXISTS ux_tasks_one_active_per_conversation
    ON tasks (conversation_id)
    WHERE conversation_id IS NOT NULL
      AND status IN ('GENERATING', 'UPDATE_PENDING', 'REVISING', 'CANCELLING');
