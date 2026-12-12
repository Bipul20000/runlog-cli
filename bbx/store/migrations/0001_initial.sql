CREATE TABLE IF NOT EXISTS sessions (
  id            INTEGER PRIMARY KEY,
  name          TEXT,
  project_root  TEXT,
  started_ns    INTEGER NOT NULL,
  ended_ns      INTEGER
);

CREATE TABLE IF NOT EXISTS runs (
  id            INTEGER PRIMARY KEY,
  session_id    INTEGER REFERENCES sessions(id),
  project_root  TEXT NOT NULL,
  name          TEXT NOT NULL,
  command       TEXT NOT NULL,
  cwd           TEXT NOT NULL,
  started_ns    INTEGER NOT NULL,
  ended_ns      INTEGER,
  exit_code     INTEGER,
  signal        INTEGER,
  status        TEXT NOT NULL,
  kind          TEXT NOT NULL DEFAULT 'run',
  git_head      TEXT,
  git_dirty     INTEGER,
  tags          TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_project_cmd ON runs(project_root, name, started_ns);

CREATE TABLE IF NOT EXISTS events (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  session_id    INTEGER REFERENCES sessions(id),
  seq           INTEGER NOT NULL,
  capture_ns    INTEGER NOT NULL,
  source_ns     INTEGER,
  ts_ns         INTEGER NOT NULL,
  source        TEXT NOT NULL,
  stream        TEXT NOT NULL,
  level         TEXT NOT NULL,
  message       TEXT NOT NULL,
  fields        TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_run_ts ON events(run_id, ts_ns);
CREATE INDEX IF NOT EXISTS idx_events_session_ts ON events(session_id, ts_ns);

CREATE TABLE IF NOT EXISTS anomalies (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  session_id    INTEGER REFERENCES sessions(id),
  detector      TEXT NOT NULL,
  severity      INTEGER NOT NULL,
  ts_ns         INTEGER NOT NULL,
  source        TEXT NOT NULL,
  summary       TEXT NOT NULL,
  evidence      TEXT NOT NULL,
  confidence    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  kind          TEXT NOT NULL,
  ts_ns         INTEGER NOT NULL,
  data          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_samples (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  ts_ns         INTEGER NOT NULL,
  pid           INTEGER,
  cpu_pct       REAL,
  rss_bytes     INTEGER,
  threads       INTEGER,
  open_fds      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_res_run_ts ON resource_samples(run_id, ts_ns);

CREATE TABLE IF NOT EXISTS health_checks (
  id            INTEGER PRIMARY KEY,
  session_id    INTEGER REFERENCES sessions(id),
  run_id        INTEGER REFERENCES runs(id),
  name          TEXT NOT NULL,
  target        TEXT NOT NULL,
  ts_ns         INTEGER NOT NULL,
  ok            INTEGER NOT NULL,
  latency_ms    REAL,
  detail        TEXT
);

CREATE TABLE IF NOT EXISTS net_events (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  ts_ns         INTEGER NOT NULL,
  pid           INTEGER,
  proc          TEXT,
  direction     TEXT,
  remote        TEXT,
  state         TEXT,
  detail        TEXT
);

CREATE TABLE IF NOT EXISTS test_results (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id) ON DELETE CASCADE,
  test_id       TEXT NOT NULL,
  status        TEXT NOT NULL,
  duration_ms   REAL,
  message       TEXT
);
CREATE INDEX IF NOT EXISTS idx_tests_id ON test_results(test_id, run_id);

CREATE TABLE IF NOT EXISTS incidents (
  id            INTEGER PRIMARY KEY,
  run_id        INTEGER REFERENCES runs(id),
  session_id    INTEGER REFERENCES sessions(id),
  created_ns    INTEGER NOT NULL,
  first_anomaly_id INTEGER REFERENCES anomalies(id),
  report_md     TEXT NOT NULL,
  report_json   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_migrations (
  version       INTEGER PRIMARY KEY,
  applied_ns    INTEGER NOT NULL
);
