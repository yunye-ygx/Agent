-- Derived summaries only; original conversation messages are not modified.
CREATE TABLE chat_conversation_summaries (
  conversation_id VARCHAR(36) NOT NULL PRIMARY KEY,
  summary_text TEXT NOT NULL,
  covered_turn_id VARCHAR(36) NOT NULL,
  version INT NOT NULL DEFAULT 1,
  updated_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_chat_summary_conversation FOREIGN KEY (conversation_id)
    REFERENCES chat_conversations(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
