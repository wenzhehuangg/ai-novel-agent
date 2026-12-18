BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS collaboration_plans (
  scope TEXT PRIMARY KEY, id TEXT NOT NULL UNIQUE, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consistency_queue (
  entity_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, queued_at TEXT NOT NULL,
  operation_id TEXT REFERENCES operations(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS consistency_findings (
  id TEXT PRIMARY KEY, anchor_id TEXT NOT NULL, value TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open', updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS consistency_findings_anchor ON consistency_findings(anchor_id, status);
UPDATE meta SET value='3' WHERE key='schema_version';
COMMIT;
