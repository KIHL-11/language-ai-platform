-- Topic Speaking sessions, and a third idempotency scope for their writes.

CREATE TABLE topic_sessions (
  session_id TEXT PRIMARY KEY CHECK (length(session_id) IN (32, 36)),
  owner_id TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
  topic_id TEXT NOT NULL CHECK (length(topic_id) BETWEEN 1 AND 100),
  event_count INTEGER NOT NULL CHECK (event_count BETWEEN 0 AND 41),
  status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'interrupted')),
  -- Transcript, target snapshots, counters, topic version and final feedback.
  session_json TEXT NOT NULL CHECK (json_type(session_json) = 'object'),
  -- Never changes: the history lists the most recently created sessions first.
  created_at_ms INTEGER NOT NULL,
  updated_at_ms INTEGER NOT NULL,
  -- IS, not =: a missing JSON field must fail instead of passing as NULL.
  CHECK (session_json ->> 'event_count' IS event_count),
  CHECK (session_json ->> 'status' IS status)
);

CREATE INDEX topic_sessions_recent
  ON topic_sessions (owner_id, topic_id, created_at_ms DESC, session_id);

-- SQLite cannot change a CHECK constraint in place, so the table is rebuilt with
-- the extra scope. Existing records are copied unchanged.
CREATE TABLE idempotency_records_next (
  owner_id TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
  scope TEXT NOT NULL CHECK (scope IN ('chunk_generation', 'chunk_decision', 'topic_attempt')),
  idempotency_key TEXT NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 128),
  fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
  status TEXT NOT NULL CHECK (status IN ('pending', 'completed')),
  batch_id TEXT,
  response_json TEXT,
  lease_token TEXT,
  lease_expires_at_ms INTEGER,
  created_at TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL,
  expires_at TEXT NOT NULL,
  expires_at_ms INTEGER NOT NULL,
  PRIMARY KEY (owner_id, scope, idempotency_key),
  CHECK (status = 'completed' OR (lease_token IS NOT NULL AND lease_expires_at_ms IS NOT NULL)),
  CHECK (status = 'pending' OR CASE scope
    WHEN 'topic_attempt' THEN response_json IS NOT NULL
    ELSE batch_id IS NOT NULL
  END)
);

INSERT INTO idempotency_records_next (
  owner_id, scope, idempotency_key, fingerprint, status, batch_id, response_json, lease_token,
  lease_expires_at_ms, created_at, created_at_ms, expires_at, expires_at_ms
) SELECT
  owner_id, scope, idempotency_key, fingerprint, status, batch_id, response_json, lease_token,
  lease_expires_at_ms, created_at, created_at_ms, expires_at, expires_at_ms
FROM idempotency_records;

DROP TABLE idempotency_records;
ALTER TABLE idempotency_records_next RENAME TO idempotency_records;

CREATE INDEX idempotency_records_pending
  ON idempotency_records (owner_id, scope, lease_expires_at_ms)
  WHERE status = 'pending';
CREATE INDEX idempotency_records_expiry ON idempotency_records (owner_id, expires_at_ms);
