-- Study Bank v3, AI chunk batches and idempotency records for one D1 database.
-- Times are stored twice: a UTC ISO-8601 string for the API and integer
-- milliseconds for deterministic ordering and comparison.

CREATE TABLE study_items (
  owner_id TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
  id TEXT NOT NULL CHECK (length(id) IN (32, 36)),
  kind TEXT NOT NULL CHECK (kind IN ('word', 'chunk')),
  source_language TEXT NOT NULL CHECK (source_language IN ('en', 'de')),
  target_language TEXT NOT NULL CHECK (length(target_language) BETWEEN 1 AND 64),
  text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 500),
  normalized_text TEXT NOT NULL CHECK (length(normalized_text) BETWEEN 1 AND 500),
  meaning TEXT NOT NULL DEFAULT '',
  lemma TEXT,
  part_of_speech TEXT,
  example TEXT,
  usage TEXT,
  note TEXT,
  provenance_json TEXT NOT NULL CHECK (json_type(provenance_json) = 'array'),
  -- Case-folded copies for search: SQLite lower() and LIKE only fold ASCII.
  text_fold TEXT NOT NULL,
  meaning_fold TEXT NOT NULL,
  media_titles_fold TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  created_at TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL,
  updated_at TEXT NOT NULL,
  updated_at_ms INTEGER NOT NULL,
  due_at TEXT NOT NULL,
  due_at_ms INTEGER NOT NULL,
  interval_seconds INTEGER NOT NULL CHECK (interval_seconds >= 0),
  ease_factor REAL NOT NULL CHECK (ease_factor BETWEEN 1.3 AND 3.0),
  repetition_count INTEGER NOT NULL CHECK (repetition_count >= 0),
  lapse_count INTEGER NOT NULL CHECK (lapse_count >= 0),
  review_count INTEGER NOT NULL CHECK (review_count >= 0),
  again_count INTEGER NOT NULL CHECK (again_count >= 0),
  hard_count INTEGER NOT NULL CHECK (hard_count >= 0),
  good_count INTEGER NOT NULL CHECK (good_count >= 0),
  easy_count INTEGER NOT NULL CHECK (easy_count >= 0),
  last_reviewed_at TEXT,
  last_reviewed_at_ms INTEGER,
  last_rating TEXT CHECK (last_rating IN ('again', 'hard', 'good', 'easy')),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  PRIMARY KEY (owner_id, id),
  UNIQUE (owner_id, source_language, target_language, kind, normalized_text),
  CHECK (again_count + hard_count + good_count + easy_count = review_count),
  CHECK ((review_count = 0) = (last_reviewed_at IS NULL)),
  CHECK ((last_reviewed_at IS NULL) = (last_reviewed_at_ms IS NULL)),
  CHECK ((last_reviewed_at IS NULL) = (last_rating IS NULL))
);

CREATE INDEX study_items_recent
  ON study_items (owner_id, updated_at_ms DESC, id DESC);
CREATE INDEX study_items_due
  ON study_items (owner_id, due_at_ms, created_at_ms, id)
  WHERE active = 1 AND review_count > 0;
CREATE INDEX study_items_new
  ON study_items (owner_id, created_at_ms, id)
  WHERE active = 1 AND review_count = 0;

CREATE TABLE ai_chunk_batches (
  owner_id TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
  batch_id TEXT NOT NULL CHECK (length(batch_id) IN (32, 36)),
  source_language TEXT NOT NULL CHECK (source_language IN ('en', 'de')),
  source_type TEXT NOT NULL CHECK (source_type = 'manual_text'),
  source_label TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ready', 'expired')),
  created_at TEXT NOT NULL,
  created_at_ms INTEGER NOT NULL,
  expires_at TEXT NOT NULL,
  expires_at_ms INTEGER NOT NULL,
  -- Array of candidates. Each element carries its own state and version.
  candidates_json TEXT NOT NULL CHECK (json_type(candidates_json) = 'array'),
  PRIMARY KEY (owner_id, batch_id),
  CHECK (expires_at_ms > created_at_ms)
);

CREATE INDEX ai_chunk_batches_expiry ON ai_chunk_batches (owner_id, expires_at_ms);

CREATE TABLE idempotency_records (
  owner_id TEXT NOT NULL CHECK (length(owner_id) BETWEEN 1 AND 128),
  scope TEXT NOT NULL CHECK (scope IN ('chunk_generation', 'chunk_decision')),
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
  CHECK (status = 'pending' OR batch_id IS NOT NULL)
);

CREATE INDEX idempotency_records_pending
  ON idempotency_records (owner_id, scope, lease_expires_at_ms)
  WHERE status = 'pending';
CREATE INDEX idempotency_records_expiry ON idempotency_records (owner_id, expires_at_ms);
