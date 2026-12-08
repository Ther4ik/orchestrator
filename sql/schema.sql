PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS dataset (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    kind TEXT NOT NULL CHECK (kind IN ('source','fixture'))
);
CREATE TABLE IF NOT EXISTS source_release (
    source_table TEXT NOT NULL,
    version INTEGER NOT NULL,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    imported_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    PRIMARY KEY (source_table, version)
);
CREATE TABLE IF NOT EXISTS source_current (
    source_table TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    FOREIGN KEY (source_table, version) REFERENCES source_release
);
CREATE TABLE IF NOT EXISTS source_pending (
    source_table TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    requested_at TEXT NOT NULL,
    FOREIGN KEY (source_table, version) REFERENCES source_release
);
CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY,
    source_table TEXT NOT NULL,
    filename TEXT,
    sha256 TEXT,
    state TEXT NOT NULL,
    detail TEXT,
    logged_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_params (
    scenario TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (scenario, name)
);
CREATE TABLE IF NOT EXISTS process_run (
    seq INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE,
    process_id TEXT NOT NULL,
    request_date TEXT NOT NULL,
    business_date TEXT,
    trigger TEXT NOT NULL,
    initiator TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    verdict TEXT NOT NULL,
    wait_reason TEXT,
    queued_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    attempt_no INTEGER NOT NULL DEFAULT 1,
    parent_run_id TEXT REFERENCES process_run (run_id),
    parameters TEXT NOT NULL,
    failure_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE INDEX IF NOT EXISTS runs_active ON process_run(status, process_id, request_date);
CREATE TABLE IF NOT EXISTS process_step (
    run_id TEXT NOT NULL REFERENCES process_run (run_id),
    step_no INTEGER NOT NULL,
    step_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TEXT, finished_at TEXT,
    PRIMARY KEY (run_id, step_name)
);
CREATE TABLE IF NOT EXISTS step_log (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES process_run (run_id),
    step_name TEXT,
    logged_at TEXT NOT NULL,
    level TEXT NOT NULL,
    event TEXT NOT NULL,
    message TEXT NOT NULL,
    FOREIGN KEY (run_id, step_name) REFERENCES process_step
);
CREATE INDEX IF NOT EXISTS step_log_by_run ON step_log(run_id, id);
CREATE TABLE IF NOT EXISTS run_queue (
    run_id TEXT PRIMARY KEY REFERENCES process_run (run_id),
    queued_at TEXT NOT NULL,
    reason TEXT,
    weight INTEGER NOT NULL DEFAULT 1 CHECK (weight = 1)
);
CREATE TABLE IF NOT EXISTS resource_registry (
    id INTEGER PRIMARY KEY,
    source_table TEXT NOT NULL,
    access_mode TEXT NOT NULL CHECK (access_mode IN ('read','write')),
    run_id TEXT REFERENCES process_run (run_id),
    acquired_at TEXT NOT NULL,
    released_at TEXT
);
CREATE INDEX IF NOT EXISTS resource_active ON resource_registry(source_table) WHERE released_at IS NULL;
CREATE TABLE IF NOT EXISTS source_versions (
    run_id TEXT NOT NULL REFERENCES process_run (run_id),
    source_table TEXT NOT NULL,
    version INTEGER,
    fixed_at TEXT NOT NULL,
    PRIMARY KEY (run_id, source_table),
    FOREIGN KEY (source_table, version) REFERENCES source_release
);
CREATE TABLE IF NOT EXISTS conflict_log (
    id INTEGER PRIMARY KEY,
    conflict_code TEXT NOT NULL,
    run_id TEXT REFERENCES process_run (run_id),
    source_table TEXT,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    blocked_by TEXT,
    decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staging (
    run_id TEXT NOT NULL REFERENCES process_run (run_id),
    table_name TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_id, table_name)
);
CREATE TABLE IF NOT EXISTS quality_metrics (
    run_id TEXT NOT NULL REFERENCES process_run (run_id),
    scenario TEXT NOT NULL,
    metric TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (run_id, metric)
);

CREATE TABLE IF NOT EXISTS result_a_accounts (
    run_id TEXT NOT NULL REFERENCES process_run (run_id), account TEXT NOT NULL,
    positions_count INTEGER NOT NULL, im TEXT NOT NULL, stress TEXT NOT NULL, funds TEXT NOT NULL,
    funds_source TEXT NOT NULL, k TEXT NOT NULL, status TEXT NOT NULL, deficit TEXT NOT NULL,
    stress_gap TEXT NOT NULL, hhi TEXT, concentration INTEGER NOT NULL, lk1_load TEXT, go_ratio_median TEXT,
    PRIMARY KEY (run_id, account)
);
CREATE TABLE IF NOT EXISTS result_a_summary (
    run_id TEXT PRIMARY KEY REFERENCES process_run (run_id), as_of_date TEXT NOT NULL,
    accounts_count INTEGER NOT NULL, force_close INTEGER NOT NULL, margin_call INTEGER NOT NULL,
    stress_warning INTEGER NOT NULL, ok INTEGER NOT NULL,
    im_total TEXT NOT NULL, funds_total TEXT NOT NULL, stress_total TEXT NOT NULL, deficit_total TEXT NOT NULL,
    contract_coverage TEXT, real_funds_share TEXT, synthetic_accounts INTEGER NOT NULL,
    synthetic_im TEXT NOT NULL, synthetic_stress TEXT NOT NULL, synthetic_funds TEXT NOT NULL,
    synthetic_deficit TEXT NOT NULL, synthetic_statuses TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS result_b_summary (
    run_id TEXT PRIMARY KEY REFERENCES process_run (run_id), as_of_date TEXT NOT NULL,
    trades_used INTEGER NOT NULL, npv_missing INTEGER NOT NULL, npv_total TEXT, gross TEXT,
    s_total TEXT NOT NULL, process_id TEXT NOT NULL, multiplier TEXT NOT NULL, risk_value TEXT NOT NULL,
    net_repo_total TEXT, rating_coverage TEXT, check_coverage TEXT
);
CREATE TABLE IF NOT EXISTS result_b_books (
    run_id TEXT NOT NULL REFERENCES process_run (run_id), book TEXT NOT NULL,
    npv_b TEXT, share_b TEXT, rank_abs_npv INTEGER,
    PRIMARY KEY (run_id, book)
);
CREATE TABLE IF NOT EXISTS result_b_repo (
    run_id TEXT NOT NULL REFERENCES process_run (run_id), group_type TEXT NOT NULL,
    group_key TEXT NOT NULL, net_repo TEXT NOT NULL, PRIMARY KEY (run_id, group_type, group_key)
);

-- Статус и время восстанавливаются из событий. Публикация, событие успеха и снятие блокировок
-- входят в одну транзакцию. Ожидающие шаги отменённого запуска также закрываются логом.
CREATE TRIGGER IF NOT EXISTS apply_step_log AFTER INSERT ON step_log
BEGIN
    UPDATE process_step SET
        status = NEW.event,
        started_at = CASE WHEN NEW.event = 'running' THEN NEW.logged_at ELSE started_at END,
        finished_at = CASE WHEN NEW.event != 'running' THEN NEW.logged_at ELSE NULL END
    WHERE run_id = NEW.run_id AND step_name = NEW.step_name
      AND NEW.event IN ('running','success','failed','cancelled');
    UPDATE process_step SET status = 'cancelled', finished_at = NEW.logged_at
    WHERE run_id = NEW.run_id AND status IN ('pending','running') AND NEW.event = 'run_cancelled';
    UPDATE process_run SET
        status = CASE NEW.event WHEN 'run_started' THEN 'running' WHEN 'run_cancelled' THEN 'cancelled'
                  WHEN 'run_rejected' THEN 'rejected' ELSE NEW.event END,
        started_at = CASE WHEN NEW.event = 'run_started' THEN NEW.logged_at ELSE started_at END,
        finished_at = CASE WHEN NEW.event != 'run_started' THEN NEW.logged_at ELSE NULL END,
        error = CASE WHEN NEW.event IN ('failed','run_rejected','run_cancelled') THEN NEW.message END
    WHERE run_id = NEW.run_id AND
        (NEW.event IN ('run_started','run_cancelled','run_rejected','failed') OR
        (NEW.step_name = 'publish' AND NEW.event = 'success'));
END;

CREATE VIEW IF NOT EXISTS step_durations AS
SELECT *, ROUND((julianday(finished_at) - julianday(started_at)) * 86400, 3) AS duration_seconds
FROM process_step;
CREATE VIEW IF NOT EXISTS run_durations AS
SELECT seq, run_id, process_id, status, request_date, business_date, started_at, finished_at,
       ROUND((julianday(finished_at) - julianday(started_at)) * 86400, 3) AS execution_seconds,
       ROUND((julianday(started_at) - julianday(queued_at)) * 86400, 3) AS queue_seconds
FROM process_run;
CREATE VIEW IF NOT EXISTS slowest_step AS
SELECT run_id, step_name, duration_seconds FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY run_id ORDER BY duration_seconds DESC, step_no) AS place
    FROM step_durations WHERE duration_seconds IS NOT NULL
) WHERE place = 1;

