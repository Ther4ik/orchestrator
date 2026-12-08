"""REST API и локальный веб-интерфейс."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from .catalog import PROCESSES, QUOTA, STAGES
from .db import connection, database_path, initialize, query
from .orchestrator import Orchestrator
from .runner import Runner

STATIC = Path(__file__).with_name("static")


class RunRequest(BaseModel):
    process_id: str
    request_date: date
    trigger: Literal["manual", "scheduled"] = "manual"
    initiator: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    failure_at: str | None = None
    strict_dates: bool | None = None


class SourceUpdate(BaseModel):
    mode: Literal["versioned", "exclusive"]


def run_json(row):
    row["wait_reason"] = json.loads(row["wait_reason"]) if row["wait_reason"] else []
    row["parameters"] = json.loads(row["parameters"])
    return row


def create_app(path=None, delay=None):
    path = Path(path) if path is not None else database_path()
    delay = float(os.environ.get("ORCHESTRATOR_STEP_DELAY", "0")) if delay is None else delay
    if not 0 <= delay <= 3:
        raise ValueError("ORCHESTRATOR_STEP_DELAY должен быть от 0 до 3 секунд")
    orch = Orchestrator(path)

    @asynccontextmanager
    async def lifespan(app):
        initialize(path)
        orch.recover()
        runner = Runner(orch, delay)
        service = asyncio.create_task(runner.serve())
        app.state.service = service
        try:
            yield
        finally:
            runner.stopping.set()
            await service

    app = FastAPI(title="Оркестратор оценки рисков", lifespan=lifespan)

    @app.exception_handler(KeyError)
    async def unknown(request, error):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "Запись не найдена"}, status_code=404)

    @app.get("/health")
    @app.get("/api/health")
    def health():
        if app.state.service.done():
            raise HTTPException(503, "Исполнитель остановлен")
        with connection(path) as conn:
            dataset = conn.execute("SELECT kind FROM dataset").fetchone()
        return {"ok": True, "dataset": dataset["kind"] if dataset else None}

    @app.get("/api/processes")
    def processes():
        return [{"process_id": key, "title": info[0], "weight": 1, "sources": info[2]}
                for key, info in PROCESSES.items()]

    @app.post("/api/runs", status_code=201)
    def submit(request: RunRequest):
        if request.process_id not in PROCESSES:
            raise HTTPException(404, "Процесс не найден")
        if request.failure_at and request.failure_at not in STAGES:
            raise HTTPException(422, "Неизвестный шаг для моделирования отказа")
        run_id, decision = orch.submit(request.process_id, request.request_date.isoformat(), request.trigger,
                                       request.initiator, request.failure_at or None, request.strict_dates)
        return {"run_id": run_id, **decision.to_dict()}

    @app.get("/api/runs")
    def runs(run_id: str = "", process_id: str | None = None, status: str | None = None,
             limit: Annotated[int, Query(ge=1, le=500)] = 100):
        with connection(path) as conn:
            return [run_json(row) for row in query(conn, """
                SELECT r.*, d.execution_seconds, d.queue_seconds
                FROM process_run r JOIN run_durations d USING(run_id)
                WHERE instr(lower(r.run_id),lower(?))>0 AND (? IS NULL OR r.process_id=?)
                AND (? IS NULL OR r.status=?) ORDER BY r.seq DESC LIMIT ?
            """, (run_id, process_id, process_id, status, status, limit))]

    @app.get("/api/runs/{run_id}")
    def details(run_id: str):
        with connection(path) as conn:
            row = run_json(orch.get(conn, run_id))
            steps = query(conn, "SELECT * FROM step_durations WHERE run_id=? ORDER BY step_no", (run_id,))
            versions = query(conn, """
                SELECT v.*, r.filename,r.sha256 FROM source_versions v
                LEFT JOIN source_release r USING(source_table,version) WHERE run_id=? ORDER BY v.source_table
            """, (run_id,))
            conflicts = query(conn, "SELECT * FROM conflict_log WHERE run_id=? ORDER BY id", (run_id,))
            durations = dict(conn.execute("SELECT * FROM run_durations WHERE run_id=?", (run_id,)).fetchone())
            slow = conn.execute("SELECT * FROM slowest_step WHERE run_id=?", (run_id,)).fetchone()
            return {**row, "steps": steps, "versions": versions, "conflicts": conflicts,
                    "execution_seconds": durations["execution_seconds"], "queue_seconds": durations["queue_seconds"],
                    "slowest_step": dict(slow) if slow else None}

    @app.get("/api/runs/{run_id}/log")
    def logs(run_id: str):
        with connection(path) as conn:
            orch.get(conn, run_id)
            return query(conn, "SELECT * FROM step_log WHERE run_id=? ORDER BY id", (run_id,))

    @app.get("/api/runs/{run_id}/result")
    def result(run_id: str, offset: Annotated[int, Query(ge=0)] = 0,
               limit: Annotated[int, Query(ge=1, le=200)] = 50):
        with connection(path) as conn:
            run = orch.get(conn, run_id)
            if run["status"] != "success":
                raise HTTPException(404, "Результат ещё не опубликован")
            if run["process_id"] == "A":
                summary = query(conn, "SELECT * FROM result_a_summary WHERE run_id=?", (run_id,))[0]
                summary["synthetic_statuses"] = json.loads(summary["synthetic_statuses"])
                rows = query(conn, "SELECT * FROM result_a_accounts WHERE run_id=? ORDER BY account LIMIT ? OFFSET ?",
                             (run_id, limit, offset))
                total = summary["accounts_count"]
            else:
                summary = query(conn, "SELECT * FROM result_b_summary WHERE run_id=?", (run_id,))[0]
                rows = query(conn, """
                    SELECT * FROM result_b_books WHERE run_id=? AND rank_abs_npv IS NOT NULL ORDER BY rank_abs_npv
                """, (run_id,))
                summary["repo_breakdown"] = query(conn, "SELECT * FROM result_b_repo WHERE run_id=? ORDER BY group_type,group_key", (run_id,))
                total = len(rows)
            metrics = {row["metric"]: json.loads(row["value"]) for row in conn.execute(
                "SELECT metric,value FROM quality_metrics WHERE run_id=? ORDER BY metric", (run_id,))}
            dataset = conn.execute("SELECT kind FROM dataset").fetchone()
            return {"summary": summary, "rows": rows, "total": total, "metrics": metrics,
                    "dataset": dataset["kind"] if dataset else None}

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str):
        try:
            return run_json(orch.cancel(run_id))
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/api/runs/{run_id}/retry", status_code=201)
    def retry(run_id: str):
        try:
            new_id, decision = orch.retry(run_id)
            return {"run_id": new_id, **decision.to_dict()}
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/queue")
    def queue():
        with connection(path) as conn:
            rows = query(conn, """
                SELECT r.* FROM run_queue q JOIN process_run r USING(run_id) ORDER BY r.seq
            """)
            load = conn.execute("SELECT COUNT(*) FROM process_run WHERE status='running'").fetchone()[0]
            resources = conn.execute("""
                SELECT COUNT(DISTINCT source_table) FROM resource_registry WHERE released_at IS NULL
            """).fetchone()[0]
            conflicts = conn.execute("SELECT COUNT(*) FROM conflict_log").fetchone()[0]
            return {"items": [run_json(row) for row in rows], "load": load, "quota": QUOTA,
                    "resources": resources, "conflicts": conflicts}

    @app.get("/api/sources")
    def sources():
        with connection(path) as conn:
            return orch.sources(conn)

    @app.post("/api/sources/{source}/update")
    def update_source(source: str, update: SourceUpdate):
        try:
            return orch.snapshot_source(source, update.mode)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/conflicts")
    def conflicts(run_id: str = "", limit: Annotated[int, Query(ge=1, le=500)] = 100):
        with connection(path) as conn:
            return query(conn, """
                SELECT * FROM conflict_log WHERE ?='' OR instr(lower(run_id),lower(?))>0 ORDER BY id DESC LIMIT ?
            """, (run_id, run_id, limit))

    @app.get("/api/results")
    def results(run_id: str = ""):
        with connection(path) as conn:
            return query(conn, """
                SELECT r.run_id,r.process_id,r.business_date,r.finished_at,
                       a.accounts_count,a.im_total,a.synthetic_im,b.risk_value
                FROM process_run r LEFT JOIN result_a_summary a USING(run_id)
                LEFT JOIN result_b_summary b USING(run_id)
                WHERE r.status='success' AND instr(lower(r.run_id),lower(?))>0 ORDER BY r.seq DESC LIMIT 200
            """, (run_id,))

    @app.get("/api/audit")
    def audit(run_id: str = "", limit: Annotated[int, Query(ge=1, le=500)] = 100):
        with connection(path) as conn:
            return query(conn, """
                SELECT l.*,r.process_id FROM step_log l JOIN process_run r USING(run_id)
                WHERE instr(lower(l.run_id),lower(?))>0 ORDER BY l.id DESC LIMIT ?
            """, (run_id, limit))

    @app.get("/api/dashboard/steps")
    def durations(run_id: str):
        with connection(path) as conn:
            orch.get(conn, run_id)
            return {"steps": query(conn, "SELECT * FROM step_durations WHERE run_id=? ORDER BY step_no", (run_id,)),
                    "slowest": query(conn, "SELECT * FROM slowest_step WHERE run_id=?", (run_id,))}

    @app.get("/", include_in_schema=False)
    @app.get("/ui/", include_in_schema=False)
    def page():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()

