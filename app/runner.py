"""Исполнение шагов вне цикла FastAPI, публикация и очистка в SQLite."""
import asyncio
import json

from .catalog import PROCESSES, STAGES
from .db import TABLES, conflict, connection, encode, load_source, write_quality
from .orchestrator import log, release
from .scenario_a import ScenarioAEngine
from .scenario_b import ScenarioBEngine

ENGINES = {"A": ScenarioAEngine, "B": ScenarioBEngine}
STEP_WEIGHTS = {"load": 1.0, "layout": 1.0, "calculate": 1.5, "write_staging": 1.0, "publish": 0.5}

class Cancelled(Exception):
    pass


class Runner:
    def __init__(self, orchestrator, delay: float = 0.0):
        self.orchestrator = orchestrator
        self.path = orchestrator.path
        self.delay = delay
        self.stopping = asyncio.Event()
        self.workers = {}

    async def serve(self):
        while not self.stopping.is_set():
            ids = await asyncio.to_thread(self.orchestrator.dispatch)
            for run_id in ids:
                if run_id not in self.workers:
                    self.workers[run_id] = asyncio.create_task(self.run(run_id))
            self.workers = {key: worker for key, worker in self.workers.items() if not worker.done()}
            try:
                await asyncio.wait_for(self.stopping.wait(), timeout=0.15)
            except TimeoutError:
                pass
        await asyncio.gather(*self.workers.values())

    def guard(self, conn, run_id):
        row = self.orchestrator.get(conn, run_id)
        if row["cancel_requested"]:
            raise Cancelled("Выполняющийся запуск отменён")
        if row["status"] != "running":
            raise RuntimeError(f"Недоступное состояние запуска: {row['status']}")

    def begin(self, run_id, step):
        with connection(self.path, write=True) as conn:
            self.guard(conn, run_id)
            log(conn, run_id, "running", f"Начат шаг {step}", step)

    def load(self, run_id, engine):
        with connection(self.path) as conn:
            tables = {row["source_table"]: load_source(conn, row["source_table"], row["version"])
                      for row in conn.execute("SELECT source_table,version FROM source_versions WHERE run_id=?", (run_id,))}
        engine.load(tables)

    def save_quality(self, conn, row, engine):
        if engine is None:
            return
        run_id = row["run_id"]
        if engine.as_of:
            conn.execute("UPDATE process_run SET business_date=? WHERE run_id=?", (engine.as_of, run_id))
        write_quality(conn, run_id, engine.scenario, engine.metrics)

    def finish_step(self, row, step, engine):
        run_id = row["run_id"]
        with connection(self.path, write=True) as conn:
            self.guard(conn, run_id)
            self.save_quality(conn, row, engine)
            if step == "layout":
                if engine.metrics["multiple_business_dates"]:
                    log(conn, run_id, "warning", f"Несколько дат основного источника. Дата расчёта {engine.as_of}", step, "warning")
                mismatches = engine.metrics["date_mismatches"]
                if mismatches:
                    log(conn, run_id, "warning", "Даты срезов отличаются: " + ", ".join(f"{n} ({d})" for n, d in mismatches.items()),
                        step, "warning")
                if row["request_date"] != engine.as_of:
                    log(conn, run_id, "business_date", f"Период запроса {row['request_date']}. Дата расчёта {engine.as_of}", step)
            log(conn, run_id, "success", f"Завершён шаг {step}", step)

    def stage(self, run_id, tables, inject):
        for index, (table, rows) in enumerate(tables.items()):
            with connection(self.path, write=True) as conn:
                self.guard(conn, run_id)
                conn.execute("INSERT INTO staging VALUES (?,?,?)", (run_id, table, encode(rows)))
                if index == 0:
                    log(conn, run_id, "staged", f"Записан черновик {table}. Строк: {len(rows)}", "write_staging")
            if inject:
                raise RuntimeError("Имитация сбоя после частичной записи в staging")

    @staticmethod
    def sql_value(value):
        return encode(value) if isinstance(value, (dict, list)) else value

    def publish(self, run_id):
        with connection(self.path, write=True) as conn:
            self.guard(conn, run_id)
            staged = conn.execute("SELECT table_name,payload FROM staging WHERE run_id=?", (run_id,)).fetchall()
            if not staged:
                raise ValueError("Черновая область пуста")
            for table, content in staged:
                if table not in TABLES:
                    raise ValueError(f"Таблица не поддерживается: {table}")
                data = json.loads(content)
                if data:
                    fields = list(data[0])
                    cols = ",".join(fields)
                    marks = ",".join("?" for _ in range(len(fields) + 1))
                    conn.executemany(f"INSERT INTO {table}(run_id,{cols}) VALUES ({marks})",
                                     ((run_id, *(self.sql_value(row[key]) for key in fields)) for row in data))
            log(conn, run_id, "success", "Результат опубликован", "publish")
            release(conn, run_id)

    def finish_run(self, run_id, step, error, engine):
        with connection(self.path, write=True) as conn:
            row = self.orchestrator.get(conn, run_id)
            if row["status"] != "running":
                return
            self.save_quality(conn, row, engine)
            if row["cancel_requested"] or isinstance(error, Cancelled):
                log(conn, run_id, "run_cancelled", "Выполнение отменено. Черновики очищены, ресурсы освобождены")
            else:
                record = conn.execute("SELECT status FROM process_step WHERE run_id=? AND step_name=?", (run_id, step)).fetchone()
                active_step = step if record and record["status"] == "running" else None
                message = str(error) or type(error).__name__
                log(conn, run_id, "failed", message, active_step, "error")
                conflict(conn, "К-06", "failed", f"{message}. Черновики очищены, ресурсы освобождены", run_id)
            release(conn, run_id)

    async def run(self, run_id):
        engine = step = None
        try:
            with connection(self.path) as conn:
                row = self.orchestrator.get(conn, run_id)
            engine_type = ENGINES[PROCESSES[row["process_id"]][1]]
            engine = engine_type(row["process_id"], json.loads(row["parameters"]))
            result = None
            for step in STAGES:
                await asyncio.to_thread(self.begin, run_id, step)
                if self.delay:
                    await asyncio.sleep(self.delay * STEP_WEIGHTS[step])
                inject = row["failure_at"] == step
                if inject and step != "write_staging":
                    raise RuntimeError(f"Имитация сбоя на шаге {step}")
                match step:
                    case "load":
                        await asyncio.to_thread(self.load, run_id, engine)
                    case "layout":
                        await asyncio.to_thread(engine.layout)
                    case "calculate":
                        result = await asyncio.to_thread(engine.calculate)
                    case "write_staging":
                        await asyncio.to_thread(self.stage, run_id, result, inject)
                    case "publish":
                        await asyncio.to_thread(self.publish, run_id)
                        break
                await asyncio.to_thread(self.finish_step, row, step, engine)
        except Exception as error:
            await asyncio.to_thread(self.finish_run, run_id, step, error, engine)

