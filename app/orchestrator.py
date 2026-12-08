"""Центральный диспетчер: решение, очередь, закрепление версий и выдача ресурсов."""
import json
from pathlib import Path
from uuid import uuid4

from .catalog import FIELDS, PROCESSES, QUOTA, STAGES
from .db import (conflict, connection, encode, import_event, promote_pending, query, schedule_activation)
from .models import Decision, Reason, Verdict, now


def log(conn, run_id, event, message, step=None, level="info"):
    conn.execute("""
        INSERT INTO step_log(run_id,step_name,logged_at,level,event,message)
        VALUES (?,?,?,?,?,?)
    """, (run_id, step, now(), level, event, message))


def release(conn, run_id):
    conn.execute("DELETE FROM staging WHERE run_id=?", (run_id,))
    conn.execute("UPDATE resource_registry SET released_at=? WHERE run_id=? AND released_at IS NULL", (now(), run_id))
    promote_pending(conn)


class Orchestrator:
    def __init__(self, path: Path):
        self.path = path

    def recover(self):
        with connection(self.path, write=True) as conn:
            for row in conn.execute("SELECT run_id FROM process_run WHERE status='running'").fetchall():
                run_id = row["run_id"]
                if self.get(conn, run_id)["cancel_requested"]:
                    log(conn, run_id, "run_cancelled", "Отмена завершена при перезапуске сервера")
                else:
                    active = conn.execute("SELECT step_name FROM process_step WHERE run_id=? AND status='running'",
                                          (run_id,)).fetchone()
                    message = "Выполнение прервано перезапуском сервера"
                    log(conn, run_id, "failed", message, active[0] if active else None, "error")
                    conflict(conn, "К-06", "failed", message, run_id)
                release(conn, run_id)

    @staticmethod
    def get(conn, run_id):
        row = conn.execute("SELECT * FROM process_run WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return dict(row)

    @staticmethod
    def _record_reasons(conn, run_id, decision):
        for reason in decision.reasons:
            conflict(conn, reason.code, decision.verdict.value, reason.text, run_id, blocked_by=reason.blocked_by)
        log(conn, run_id, decision.verdict.value, ". ".join(reason.text for reason in decision.reasons), level="warning")

    def _submit(self, conn, process, request_date, trigger, initiator, failure, strict, parent=None):
        active = conn.execute("""
            SELECT run_id FROM process_run WHERE process_id=? AND request_date=? AND status IN ('queued','running')
            ORDER BY seq LIMIT 1
        """, (process, request_date)).fetchone()
        scenario = PROCESSES[process][1]
        params = {name: json.loads(value)
                  for name, value in conn.execute("SELECT name,value FROM model_params WHERE scenario=?", (scenario,))}
        if strict is not None:
            params["strict_dates"] = strict
        run_id = str(uuid4())
        at = now()
        conn.execute("""
            INSERT INTO process_run(run_id,process_id,request_date,trigger,initiator,verdict,queued_at,
                                    attempt_no,parent_run_id,parameters,failure_at)
            VALUES (?,?,?,?,?,'queue',?,?,?,?,?)
        """, (run_id, process, request_date, trigger, initiator, at, parent["attempt_no"] + 1 if parent else 1,
              parent["run_id"] if parent else None, encode(params), failure))
        conn.executemany("INSERT INTO process_step(run_id,step_no,step_name) VALUES (?,?,?)",
                         ((run_id, i, name) for i, name in enumerate(STAGES, start=1)))
        log(conn, run_id, "submitted", f"Запрос на {request_date}. Инициатор: {initiator}. Тип: {trigger}")
        if parent:
            conflict(conn, "К-06", "retry", f"Новая попытка после {parent['run_id']}", run_id, blocked_by=parent["run_id"])
            log(conn, run_id, "retry", f"Предыдущий запуск: {parent['run_id']}")
        if active:
            reason = Reason("К-01", f"Уже есть активный запуск {process} за {request_date}", active["run_id"])
            decision = Decision(Verdict.REJECT, [reason])
            self._record_reasons(conn, run_id, decision)
            conn.execute("UPDATE process_run SET verdict='reject', wait_reason=? WHERE run_id=?",
                         (encode([reason.to_dict()]), run_id))
            log(conn, run_id, "run_rejected", reason.text, level="warning")
            return run_id, decision
        conn.execute("INSERT INTO run_queue(run_id,queued_at) VALUES (?,?)", (run_id, at))
        decisions = self._dispatch(conn, new_id=run_id)
        return run_id, decisions[run_id]

    def submit(self, process, request_date, trigger, initiator, failure=None, strict=None):
        with connection(self.path, write=True) as conn:
            return self._submit(conn, process, request_date, trigger, initiator, failure, strict)

    def retry(self, run_id):
        with connection(self.path, write=True) as conn:
            previous = self.get(conn, run_id)
            if previous["status"] != "failed":
                raise ValueError("Повтор доступен после ошибки")
            child = conn.execute("""
                SELECT 1 FROM process_run WHERE parent_run_id=? AND status IN ('queued','running','success')
            """, (run_id,)).fetchone()
            if child:
                raise ValueError("Повтор для этой попытки уже запущен или опубликован")
            return self._submit(conn, previous["process_id"], previous["request_date"],
                                previous["trigger"], previous["initiator"], None,
                                json.loads(previous["parameters"])["strict_dates"], previous)

    def cancel(self, run_id):
        with connection(self.path, write=True) as conn:
            row = self.get(conn, run_id)
            if row["status"] == "queued":
                conn.execute("DELETE FROM run_queue WHERE run_id=?", (run_id,))
                conn.execute("UPDATE process_run SET wait_reason=NULL WHERE run_id=?", (run_id,))
                log(conn, run_id, "run_cancelled", "Ожидающий запуск отменён")
            elif row["status"] == "running":
                if not row["cancel_requested"]:
                    conn.execute("UPDATE process_run SET cancel_requested=1 WHERE run_id=?", (run_id,))
                    log(conn, run_id, "cancel_requested", "Получен запрос на отмену выполняющегося запуска")
            else:
                raise ValueError("Отмена доступна для ожидающего или выполняющегося запуска")
            self._dispatch(conn)
            return self.get(conn, run_id)

    def _start(self, conn, row, active):
        run_id = row["run_id"]
        stamp = now()
        for source in PROCESSES[row["process_id"]][2]:
            current = conn.execute("SELECT version FROM source_current WHERE source_table=?", (source,)).fetchone()
            conn.execute("INSERT INTO source_versions VALUES (?,?,?,?)",
                         (run_id, source, current["version"] if current else None, stamp))
            if current:
                conn.execute("""
                    INSERT INTO resource_registry(source_table,access_mode,run_id,acquired_at) VALUES (?,'read',?,?)
                """, (source, run_id, stamp))
        conn.execute("DELETE FROM run_queue WHERE run_id=?", (run_id,))
        conn.execute("UPDATE process_run SET wait_reason=NULL WHERE run_id=?", (run_id,))
        log(conn, run_id, "run_started", "Все ресурсы выданы одним пакетом. Версии зафиксированы")
        if active:
            conflict(conn, "К-03", "run", "Разрешено параллельное исполнение с изолированной черновой областью",
                     run_id, blocked_by=active[0])

    def _dispatch(self, conn, new_id=None):
        promote_pending(conn)
        active = [row[0] for row in conn.execute("SELECT run_id FROM process_run WHERE status='running' ORDER BY seq")]
        reserved = {row[0] for row in conn.execute("SELECT source_table FROM source_pending")}
        decisions = {}
        for row in conn.execute("""
            SELECT r.* FROM run_queue q JOIN process_run r USING(run_id) ORDER BY r.seq
        """).fetchall():
            run_id = row["run_id"]
            reasons = [
                Reason("К-02", f"{source}: чтение ждёт эксклюзивного обновления")
                for source in PROCESSES[row["process_id"]][2] if source in reserved
            ]
            if len(active) >= QUOTA:
                reasons.append(Reason("К-07", f"Превышена квота нагрузки: занято {len(active)} из {QUOTA}"))
            if reasons:
                decision = Decision(Verdict.QUEUE, reasons)
                payload = encode([reason.to_dict() for reason in reasons])
                if payload != row["wait_reason"]:
                    conn.execute("UPDATE run_queue SET reason=? WHERE run_id=?", (payload, run_id))
                    conn.execute("UPDATE process_run SET wait_reason=? WHERE run_id=?", (payload, run_id))
                    self._record_reasons(conn, run_id, decision)
            else:
                decision = Decision(Verdict.RUN)
                if run_id == new_id:
                    conn.execute("UPDATE process_run SET verdict='run' WHERE run_id=?", (run_id,))
                self._start(conn, row, active)
                active.append(run_id)
            decisions[run_id] = decision
        return decisions

    def dispatch(self):
        with connection(self.path, write=True) as conn:
            self._dispatch(conn)
            return [row["run_id"] for row in conn.execute("SELECT run_id FROM process_run WHERE status='running'")]

    def sources(self, conn):
        items = []
        for source in FIELDS:
            release_row = conn.execute("""
                SELECT r.* FROM source_current c JOIN source_release r USING(source_table,version) WHERE c.source_table=?
            """, (source,)).fetchone()
            pending = conn.execute("SELECT version FROM source_pending WHERE source_table=?", (source,)).fetchone()
            readers = query(conn, """
                SELECT g.run_id,v.version,g.acquired_at
                FROM resource_registry g JOIN source_versions v USING(run_id,source_table)
                WHERE g.source_table=? AND g.released_at IS NULL
            """, (source,))
            details = dict(release_row) if release_row else {}
            items.append({"source_table": source, "version": None, "row_count": 0, **details,
                          "pending_version": pending["version"] if pending else None, "readers": readers})
        return items

    def snapshot_source(self, source, mode):
        if source not in FIELDS:
            raise KeyError(source)
        with connection(self.path, write=True) as conn:
            current = conn.execute("""
                SELECT r.* FROM source_current c JOIN source_release r USING(source_table,version) WHERE c.source_table=?
            """, (source,)).fetchone()
            if current is None:
                raise ValueError("Сначала импортируйте CSV этого источника")
            if conn.execute("SELECT 1 FROM source_pending WHERE source_table=?", (source,)).fetchone():
                raise ValueError("Для источника уже ожидает эксклюзивная запись")
            version = conn.execute("SELECT MAX(version)+1 FROM source_release WHERE source_table=?", (source,)).fetchone()[0]
            conn.execute("INSERT INTO source_release VALUES (?,?,?,?,?,?,?)",
                         (source, version, current["filename"], current["sha256"], current["row_count"], now(), "demo_" + mode))
            fields = ", ".join(FIELDS[source].split())
            conn.execute(f"""
                INSERT INTO {source}(version,row_no,synthetic_flag,raw_row,{fields})
                SELECT ?,row_no,synthetic_flag,raw_row,{fields} FROM {source} WHERE version=?
            """, (version, current["version"]))
            readers = schedule_activation(conn, source, version, mode)
            import_event(conn, source, current["filename"], current["sha256"], "demo_snapshot", f"v{version}, {mode}")
            self._dispatch(conn)
            return {"version": version, "applied": not readers, "waiting_for": readers}

