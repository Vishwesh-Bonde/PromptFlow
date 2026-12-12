-- PromptFlow schema migration 4: per-user ownership.
-- Existing local data is assigned to the local single-user principal.

ALTER TABLE conversations ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local';
ALTER TABLE tasks ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local';

CREATE INDEX IF NOT EXISTS ix_conversations_owner_updated
    ON conversations (owner_id, updated_at DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_tasks_owner_status
    ON tasks (owner_id, status);
