"""Соединения SQLite, параметры модели и работа с версиями источников."""
import json
import os
import sqlite3
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from .catalog import FIELDS
from .models import now

ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "result_a_accounts", "result_a_summary", "result_b_summary",
    "result_b_books", "result_b_repo",
}
PARAMETERS = {
    "A": {
        "k_force_close": "0.7", "k_margin_call": "1.0", "stress_floor": "0.05",
        "stress_cap": "0.60", "percentile": "0.01", "synth_a": "0.6",
        "synth_b": "1.6", "hhi_threshold": "0.5", "hhi_min_positions": "3",
        "liquid_quantile": "0.5", "stock_shock_default": "0.20",
        "stock_min_observations": "30", "stock_scale_warning": "2", "strict_dates": False,
    },
    "B": {
        "k_npv": "0.0233", "z": "1.65", "B_DAILY_VAR_99": "1.0", "B_STRESS_TEST": "2.5",
        "excluded_status": ["TERMINATED", "MATURED", "CANCELED"],
        "excluded_product_type": ["SimpleTransfer", "PENALTY", "PMM_FEE"],
        "multi_view_policy": "keep_all", "strict_dates": False, "top_books": "5",
    },
}


def json_default(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value).__name__)


def encode(value):
    return json.dumps(value, ensure_ascii=False, default=json_default, allow_nan=False)


def database_path():
    return Path(os.environ.get("ORCHESTRATOR_DB", ROOT / ".local" / "orchestrator.sqlite3"))


@contextmanager
def connection(path, write=False):
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        for filename in ("schema.sql", "sources.sql"):
            conn.executescript((ROOT / "sql" / filename).read_text(encoding="utf-8"))
        conn.executemany("INSERT OR IGNORE INTO model_params VALUES (?, ?, ?)", (
            (scenario, name, encode(value))
            for scenario, params in PARAMETERS.items() for name, value in params.items()
        ))
        conn.commit()
    finally:
        conn.close()


def query(conn, sql, args=()):
    return [dict(row) for row in conn.execute(sql, args)]


def write_quality(conn, run_id, scenario, metrics):
    conn.executemany("INSERT OR REPLACE INTO quality_metrics VALUES (?, ?, ?, ?)", (
        (run_id, scenario, metric, encode(value)) for metric, value in metrics.items()
    ))


def load_source(conn, source, version):
    if source not in FIELDS:
        raise ValueError(source)
    cols = ", ".join(FIELDS[source].split())
    return query(conn, f"SELECT {cols}, synthetic_flag, raw_row FROM {source} WHERE version=? ORDER BY row_no", (version,))


def import_event(conn, source, filename, digest, state, detail):
    conn.execute(
        "INSERT INTO import_log(source_table,filename,sha256,state,detail,logged_at) VALUES (?,?,?,?,?,?)",
        (source, filename, digest, state, detail, now()),
    )


def activate(conn, source, version, mode):
    timestamp = now()
    if mode == "exclusive":
        conn.execute("""
            INSERT INTO resource_registry(source_table,access_mode,acquired_at,released_at)
            VALUES (?,'write',?,?)
        """, (source, timestamp, timestamp))
    conn.execute("""
        INSERT INTO source_current VALUES (?,?)
        ON CONFLICT(source_table) DO UPDATE SET version=excluded.version
    """, (source, version))
    import_event(conn, source, None, None, "activated", f"v{version}, {mode}")


def conflict(conn, code, decision, reason, run_id=None, source=None, blocked_by=None):
    conn.execute("""
        INSERT INTO conflict_log(conflict_code,run_id,source_table,decision,reason,blocked_by,decided_at)
        VALUES (?,?,?,?,?,?,?)
    """, (code, run_id, source, decision, reason, blocked_by, now()))


def schedule_activation(conn, source, version, mode):
    readers = [row["run_id"] for row in conn.execute("""
        SELECT run_id FROM resource_registry WHERE source_table=? AND released_at IS NULL
    """, (source,))]
    if mode == "exclusive" and readers:
        conn.execute("INSERT INTO source_pending VALUES (?,?,?)", (source, version, now()))
        for run_id in readers:
            conflict(conn, "К-02", "queue", "Эксклюзивное обновление ждёт окончания чтения",
                     run_id, source, run_id)
        return readers
    activate(conn, source, version, mode)
    if mode == "versioned":
        for run_id in readers:
            conflict(conn, "К-04", "run", f"Активна v{version}. Читатель продолжает на закреплённой версии",
                     run_id, source)
    return []


def promote_pending(conn):
    for row in conn.execute("""
        SELECT p.* FROM source_pending p WHERE NOT EXISTS (
            SELECT 1 FROM resource_registry g
            WHERE g.source_table=p.source_table AND g.released_at IS NULL
        )
    """).fetchall():
        source, version = row["source_table"], row["version"]
        activate(conn, source, version, "exclusive")
        conn.execute("DELETE FROM source_pending WHERE source_table=?", (source,))
        conflict(conn, "К-02", "run", f"Запись получила эксклюзивный доступ. Активна v{version}", source=source)

