CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entities (id TEXT PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS revisions (
  entity_id TEXT NOT NULL REFERENCES entities(id), revision INTEGER NOT NULL,
  snapshot TEXT NOT NULL, created_at TEXT NOT NULL, operation_id TEXT NOT NULL,
  PRIMARY KEY(entity_id, revision)
);
CREATE TRIGGER IF NOT EXISTS immutable_revision_update BEFORE UPDATE ON revisions
BEGIN SELECT RAISE(ABORT, 'Revisions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS immutable_revision_delete BEFORE DELETE ON revisions
BEGIN SELECT RAISE(ABORT, 'Revisions are immutable'); END;
CREATE TABLE IF NOT EXISTS operations (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, before_json TEXT NOT NULL,
  after_json TEXT NOT NULL, created_at TEXT NOT NULL, undone_by TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, status TEXT NOT NULL, request_json TEXT NOT NULL,
  context_json TEXT NOT NULL, output TEXT NOT NULL DEFAULT '',
  error TEXT, usage_json TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
  status TEXT NOT NULL, payload_json TEXT NOT NULL, result_json TEXT
);
CREATE TABLE IF NOT EXISTS dependencies (
  target_id TEXT NOT NULL REFERENCES entities(id), source_id TEXT NOT NULL REFERENCES entities(id),
  source_revision INTEGER NOT NULL, PRIMARY KEY(target_id, source_id)
);
CREATE TABLE IF NOT EXISTS review_flags (
  target_id TEXT NOT NULL, source_id TEXT NOT NULL, reason TEXT NOT NULL,
  PRIMARY KEY(target_id, source_id)
);
CREATE TABLE IF NOT EXISTS prompt_versions (
  task TEXT NOT NULL, revision INTEGER NOT NULL, content TEXT NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY(task, revision)
);
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(entity_id UNINDEXED, title, body, tokenize='trigram');
