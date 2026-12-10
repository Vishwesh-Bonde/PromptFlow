-- PromptFlow schema migration 2 (additive): conversations.
-- Applied inside a single transaction by app/database/migrations.py.

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_conversations_updated_at ON conversations (updated_at DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    task_id TEXT REFERENCES tasks (id) ON DELETE SET NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    sequence_no INTEGER NOT NULL CHECK (sequence_no > 0),
    created_at TEXT NOT NULL,
    UNIQUE (conversation_id, sequence_no)
);

CREATE INDEX IF NOT EXISTS ix_conversation_messages_conversation
    ON conversation_messages (conversation_id, sequence_no);

ALTER TABLE tasks ADD COLUMN conversation_id TEXT REFERENCES conversations (id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS ix_tasks_conversation_id ON tasks (conversation_id);
