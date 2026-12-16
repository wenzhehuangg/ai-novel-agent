BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS relations (
  source_id TEXT NOT NULL REFERENCES entities(id),
  target_id TEXT NOT NULL REFERENCES entities(id),
  relation_type TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(source_id, target_id, relation_type)
);
CREATE INDEX IF NOT EXISTS relations_target ON relations(target_id);
UPDATE meta SET value='2' WHERE key='schema_version';
COMMIT;
