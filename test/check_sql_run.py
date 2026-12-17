"""Проверка результата одного запуска SQL-запросами по run_id.

Как запустить: положите файлы в папку test внутри проекта
и откройте двойным щелчком check_run.bat (или сам check_run.py).
База открывается только на чтение: скрипт ничего в ней не меняет.
Другой запуск: python check_run.py <run_id>
"""
import os
import sqlite3
import sys
from pathlib import Path

RUN_ID = "86d37a4f-4fff-40df-a06f-4f5cc0e71567"  # какой запуск проверяем
HERE = Path(__file__).resolve().parent
# Скрипт может лежать в корне проекта или в подпапке (например, test)
ROOT = HERE if (HERE / "app").is_dir() else HERE.parent
failures = []


def connect(run_id):
    """Ищет базу, в которой есть этот run_id: ORCHESTRATOR_DB, затем папка .local."""
    env = os.environ.get("ORCHESTRATOR_DB")
    paths = ([ROOT / env] if env else []) + sorted((ROOT / ".local").glob("*.sqlite3"))
    for path in paths:
        if not path.is_file():
            continue
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            if conn.execute("SELECT 1 FROM process_run WHERE run_id=?", (run_id,)).fetchone():
                print(f"База: {path}")
                return conn
        except sqlite3.Error as error:
            print(f"Пропущена база {path}: {error}")
        conn.close()
    return None


def show(conn, title, sql, run_id, empty="(строк нет)"):
    """Выполняет запрос и печатает результат таблицей."""
    print(f"\n=== {title} ===")
    rows = conn.execute(sql, {"run_id": run_id}).fetchall()
    if not rows:
        print(empty)
        return rows
    names = rows[0].keys()
    cells = [["" if v is None else str(v)[:90] for v in row] for row in rows]
    widths = [max(len(n), *(len(r[i]) for r in cells)) for i, n in enumerate(names)]
    for line in [list(names)] + cells:
        print("  ".join(v.ljust(w) for v, w in zip(line, widths)))
    return rows


def check(name, ok, details=""):
    print(f"[{'OK' if ok else 'ОШИБКА'}] {name} {details}")
    if not ok:
        failures.append(name)


def one(conn, sql, run_id):
    return conn.execute(sql, {"run_id": run_id}).fetchone()


def close_enough(a, b):
    """Числа в базе лежат как TEXT, SQL считает приближённо, поэтому нужен допуск."""
    if a is None or b is None:
        return a is None and b is None
    a, b = float(a), float(b)
    return abs(a - b) <= max(0.01, 1e-9 * max(abs(a), abs(b)))


def common_checks(conn, run_id, run):
    # 1. Сам запуск
    show(conn, "Запуск", """
        SELECT process_id, status, request_date, business_date, attempt_no, error
        FROM process_run WHERE run_id = :run_id""", run_id)

    # 2. Шаги и их время
    steps = show(conn, "Шаги", """
        SELECT step_name, status, started_at, finished_at, duration_seconds
        FROM step_durations WHERE run_id = :run_id ORDER BY step_no""", run_id)

    # 3. Конфликты и предупреждения диспетчера
    show(conn, "Конфликты", """
        SELECT conflict_code, decision, reason
        FROM conflict_log WHERE run_id = :run_id ORDER BY id""", run_id)
    show(conn, "Предупреждения и ошибки в журнале", """
        SELECT step_name, level, message FROM step_log
        WHERE run_id = :run_id AND level <> 'info' ORDER BY id""", run_id)

    # 4. Из каких файлов взяты данные
    show(conn, "Версии источников", """
        SELECT v.source_table, v.version, r.filename, r.row_count, substr(r.sha256, 1, 12) AS sha256
        FROM source_versions v
        LEFT JOIN source_release r USING (source_table, version)
        WHERE v.run_id = :run_id ORDER BY v.source_table""", run_id)

    # 5. Качество данных: покрытие связей и даты
    show(conn, "Метрики качества", """
        SELECT metric, value FROM quality_metrics
        WHERE run_id = :run_id AND (metric LIKE 'coverage.%' OR metric = 'date_mismatches')
        ORDER BY metric""", run_id)

    print("\n=== Проверки выполнения ===")
    check("Статус запуска success", run["status"] == "success", f"(сейчас: {run['status']})")
    check("Все 5 шагов успешны",
          len(steps) == 5 and all(s["status"] == "success" for s in steps))
    if run["status"] not in ("queued", "running"):
        left = one(conn, """
            SELECT (SELECT COUNT(*) FROM staging WHERE run_id = :run_id) AS drafts,
                   (SELECT COUNT(*) FROM resource_registry
                     WHERE run_id = :run_id AND released_at IS NULL) AS locks""", run_id)
        check("Черновики очищены", left["drafts"] == 0)
        check("Блокировки сняты", left["locks"] == 0)


def checks_a(conn, run_id):
    show(conn, "Итог сценария A", """
        SELECT as_of_date, accounts_count, force_close, margin_call, stress_warning, ok,
               synthetic_accounts
        FROM result_a_summary WHERE run_id = :run_id""", run_id)

    print("\n=== Проверки сценария A ===")
    row = one(conn, """
        SELECT accounts_count,
               force_close + margin_call + stress_warning + ok AS by_status,
               (SELECT COUNT(*) FROM result_a_accounts WHERE run_id = :run_id) AS rows_count
        FROM result_a_summary WHERE run_id = :run_id""", run_id)
    if row is None:
        check("Итог опубликован", False)
        return
    check("Число счетов сходится", row["accounts_count"] == row["by_status"] == row["rows_count"],
          f"({row['accounts_count']} / {row['by_status']} / {row['rows_count']})")

    # Статус каждого счёта пересчитывается по порогам из снимка параметров запуска
    bad = one(conn, """
        SELECT COUNT(*) AS n FROM result_a_accounts a JOIN process_run r USING (run_id)
        WHERE r.run_id = :run_id AND a.status <> CASE
          WHEN CAST(a.k AS REAL) < CAST(json_extract(r.parameters, '$.k_force_close') AS REAL) THEN 'FORCE_CLOSE'
          WHEN CAST(a.k AS REAL) < CAST(json_extract(r.parameters, '$.k_margin_call') AS REAL) THEN 'MARGIN_CALL'
          WHEN CAST(a.funds AS REAL) < CAST(a.im AS REAL) + CAST(a.stress AS REAL) THEN 'STRESS_WARNING'
          ELSE 'OK' END""", run_id)
    check("Статусы соответствуют правилам", bad["n"] == 0, f"(расхождений: {bad['n']})")

    # K = E / IM, дефицит = max(IM - E, 0)
    bad = one(conn, """
        SELECT COUNT(*) AS n FROM result_a_accounts
        WHERE run_id = :run_id AND (
          ABS(CAST(k AS REAL) - CAST(funds AS REAL) / CAST(im AS REAL)) > 1e-9 * MAX(1, ABS(CAST(k AS REAL)))
          OR ABS(CAST(deficit AS REAL) - MAX(CAST(im AS REAL) - CAST(funds AS REAL), 0))
             > MAX(0.01, 1e-9 * CAST(im AS REAL)))""", run_id)
    check("Покрытие и дефицит пересчитываются", bad["n"] == 0, f"(расхождений: {bad['n']})")

    # Итоги по реальным и синтетическим средствам хранятся раздельно
    for column, condition, prefix, suffix in (
            ("реальные средства", "funds_source <> 'synthetic'", "", "_total"),
            ("синтетические средства", "funds_source = 'synthetic'", "synthetic_", "")):
        for key in ("im", "stress", "funds", "deficit"):
            total = one(conn, f"""
                SELECT (SELECT {prefix}{key}{suffix} FROM result_a_summary WHERE run_id = :run_id) AS saved,
                       TOTAL(CAST({key} AS REAL)) AS calculated
                FROM result_a_accounts WHERE run_id = :run_id AND {condition}""", run_id)
            check(f"Сумма {key} ({column})", close_enough(total["saved"], total["calculated"]))


def checks_b(conn, run_id):
    show(conn, "Итог сценария B", """
        SELECT process_id, as_of_date, trades_used, npv_missing, npv_total, s_total,
               multiplier, risk_value
        FROM result_b_summary WHERE run_id = :run_id""", run_id)
    show(conn, "Топ книг", """
        SELECT rank_abs_npv, book, npv_b, share_b FROM result_b_books
        WHERE run_id = :run_id AND rank_abs_npv IS NOT NULL ORDER BY rank_abs_npv""", run_id)

    print("\n=== Проверки сценария B ===")
    row = one(conn, """
        SELECT b.*, 
          (ABS(CAST(b.npv_total AS REAL)) * CAST(json_extract(r.parameters, '$.k_npv') AS REAL)
           + CAST(b.s_total AS REAL) * CAST(json_extract(r.parameters, '$.z') AS REAL))
          * CAST(b.multiplier AS REAL) AS recalculated
        FROM result_b_summary b JOIN process_run r USING (run_id)
        WHERE r.run_id = :run_id""", run_id)
    if row is None:
        check("Итог опубликован", False)
        return
    check("Показатель риска пересчитывается", close_enough(row["risk_value"], row["recalculated"]),
          f"(в базе {row['risk_value']}, пересчёт {row['recalculated']})")

    books = one(conn, """
        SELECT TOTAL(CAST(npv_b AS REAL)) AS npv FROM result_b_books WHERE run_id = :run_id""", run_id)
    check("Сумма NPV по книгам равна общему NPV", close_enough(row["npv_total"], books["npv"]))

    # Чувствительности сверяются с исходной таблицей той версии, которую читал запуск
    source = one(conn, """
        SELECT TOTAL(ABS(CAST(REPLACE(REPLACE(REPLACE(value, ' ', ''), char(160), ''), ',', '.') AS REAL))) AS s
        FROM calypso_rmdataitems
        WHERE version = (SELECT version FROM source_versions
                         WHERE run_id = :run_id AND source_table = 'calypso_rmdataitems')""", run_id)
    check("Сумма чувствительностей равна исходной", close_enough(row["s_total"], source["s"]))

    repo = one(conn, """
        SELECT COUNT(*) AS n, TOTAL(CAST(net_repo AS REAL)) AS net FROM result_b_repo
        WHERE run_id = :run_id AND group_type = 'direction'""", run_id)
    if repo["n"]:
        check("Позиция РЕПО сходится", close_enough(row["net_repo_total"], repo["net"]))


def main():
    run_id = sys.argv[1] if len(sys.argv) > 1 else RUN_ID
    print(f"Проверка run_id = {run_id}")
    conn = connect(run_id)
    if conn is None:
        print("\nЗапуск не найден. Проверьте, что файл лежит в папке test проекта, а база -")
        print("в папке .local (или задана переменная ORCHESTRATOR_DB).")
        return 1
    try:
        run = one(conn, "SELECT * FROM process_run WHERE run_id = :run_id", run_id)
        common_checks(conn, run_id, run)
        if run["status"] == "success":
            (checks_a if run["process_id"] == "A" else checks_b)(conn, run_id)
        else:
            print("\nРезультат не опубликован, проверки расчёта пропущены.")
    finally:
        conn.close()
    print("\nИТОГ:", "все проверки пройдены" if not failures else "есть ошибки: " + "; ".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        code = main()
    except Exception as error:  # чтобы окно не закрылось раньше, чем прочитана ошибка
        print(f"\nСкрипт остановлен: {error}")
        code = 1
    if sys.stdin and sys.stdin.isatty():
        input("\nНажмите Enter, чтобы закрыть окно...")
    sys.exit(code)
