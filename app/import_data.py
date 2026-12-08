"""Воспроизводимый импорт CSV. Команда: python -m app.import_data --help."""
import argparse
import csv
import hashlib
import io
import re
from collections import defaultdict
from pathlib import Path

from .catalog import ALIASES, FIELDS, MODEL_FIELDS
from .db import (connection, database_path, encode, import_event, initialize, schedule_activation)
from .models import now


def read_csv(content, source):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1251")
    header_line = text.splitlines()[0] if text else ""
    delimiter = max((";", ",", "\t"), key=header_line.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = [name.strip().lower() for name in next(reader, [])]
    if not header or any(not name for name in header) or len(set(header)) != len(header):
        raise ValueError("пустые или повторяющиеся имена столбцов")
    missing = set(MODEL_FIELDS.get(source, "").split()) - set(header)
    if missing:
        raise ValueError(f"нет столбцов: {', '.join(sorted(missing))}")
    for row in reader:
        if not row:
            continue
        if len(row) != len(header):
            raise ValueError(f"строка {reader.line_num}: ожидалось {len(header)} полей, получено {len(row)}")
        yield dict(zip(header, row))


def import_sources(path, directory, *, fixture=False, mode="versioned"):
    if not directory.is_dir():
        raise ValueError(f"Папка с CSV недоступна: {directory}")
    initialize(path)
    candidates = defaultdict(list)
    for file in sorted(directory.iterdir()):
        if not file.is_file() or file.suffix.lower() != ".csv":
            continue
        for source in FIELDS:
            if any(re.fullmatch(re.escape(alias) + r"(?:_\d{8,14})?", file.stem.lower())
                   for alias in {source, ALIASES.get(source, source)}):
                candidates[source].append(file)
                break
    report = {}
    kind = "fixture" if fixture else "source"
    with connection(path, write=True) as conn:
        conn.execute("INSERT OR IGNORE INTO dataset VALUES (1,?)", (kind,))
        if conn.execute("SELECT kind FROM dataset").fetchone()[0] != kind:
            raise ValueError("Контрольный набор и исходные поставки требуют отдельных баз SQLite")
        if not candidates:
            raise ValueError(f"В {directory} не найдено ни одной поддерживаемой поставки CSV")
        for source, field_list in FIELDS.items():
            files = candidates[source]
            current = conn.execute("SELECT version FROM source_current WHERE source_table=?", (source,)).fetchone()
            if not files:
                state = "retained" if current else "missing"
                import_event(conn, source, None, None, state, "Файл источника отсутствует в папке")
                report[source] = {"state": state}
                continue
            content_by_hash = {}
            for file in files:
                content = file.read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                if digest in content_by_hash:
                    import_event(conn, source, file.name, digest, "identical", "Та же поставка по SHA-256")
                else:
                    content_by_hash[digest] = (file, content)
            if len(content_by_hash) != 1:
                reason = "Несколько разных поставок. Оставьте выбранный CSV в папке импорта"
                import_event(conn, source, None, None, "ambiguous", reason)
                report[source] = {"state": "ambiguous", "detail": reason}
                continue
            digest, (file, content) = next(iter(content_by_hash.items()))
            cols = field_list.split()
            try:
                rows = [(i, encode(row), *(row.get(col) for col in cols))
                        for i, row in enumerate(read_csv(content, source), start=1)]
            except (ValueError, csv.Error) as error:
                import_event(conn, source, file.name, digest, "invalid", str(error))
                report[source] = {"state": "invalid", "detail": str(error)}
                continue
            if conn.execute("SELECT 1 FROM source_pending WHERE source_table=?", (source,)).fetchone():
                report[source] = {"state": "busy", "detail": "Уже ожидает эксклюзивное обновление"}
                import_event(conn, source, file.name, digest, "busy", report[source]["detail"])
                continue
            if current and conn.execute("""
                SELECT sha256 FROM source_release WHERE source_table=? AND version=?
            """, (source, current["version"])).fetchone()[0] == digest:
                import_event(conn, source, file.name, digest, "unchanged", None)
                report[source] = {"state": "unchanged", "rows": len(rows), "version": current["version"]}
                continue
            version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM source_release WHERE source_table=?", (source,)).fetchone()[0]
            conn.execute("INSERT INTO source_release VALUES (?,?,?,?,?,?,?)",
                         (source, version, file.name, digest, len(rows), now(), mode))
            marks = ",".join("?" for _ in range(4 + len(cols)))
            conn.executemany(
                f"INSERT INTO {source}(version,synthetic_flag,row_no,raw_row,{','.join(cols)}) VALUES ({marks})",
                ((version, int(fixture), *row) for row in rows),
            )
            waiting = schedule_activation(conn, source, version, mode)
            state = "pending" if waiting else "loaded"
            import_event(conn, source, file.name, digest, state, f"{len(rows)} строк, v{version}")
            report[source] = {"state": state, "rows": len(rows), "version": version, "file": file.name}
    return report


def main():
    parser = argparse.ArgumentParser(description="Загрузка CSV в SQLite")
    parser.add_argument("--db", type=Path, default=database_path())
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fixture", action="store_true", help="пометить все строки как контрольные")
    parser.add_argument("--mode", choices=("versioned", "exclusive"), default="versioned")
    args = parser.parse_args()
    try:
        report = import_sources(args.db, args.data, fixture=args.fixture, mode=args.mode)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    for source, info in report.items():
        print(f"{source}: {encode(info)}")
    if any(item["state"] in {"invalid", "ambiguous", "busy"} for item in report.values()):
        parser.exit(1)


if __name__ == "__main__":
    main()

