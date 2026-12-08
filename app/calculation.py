"""Общие проверки среза и типы значений моделей."""
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation

from .catalog import DATE_COLUMNS, MODEL_FIELDS, REQUIRED

ZERO = Decimal(0)
NULL_MARKERS = {"", "null", "\\n", "none", "nan", "n/a"}


def missing(value):
    return value is None or value.strip().casefold() in NULL_MARKERS


def number(value):
    if missing(value):
        return None
    try:
        result = Decimal(value.strip().replace(" ", "").replace("\u00a0", "").replace(",", "."))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def day(value):
    if missing(value):
        return None
    text = value.strip()[:10]
    if "." in text:
        text = "-".join(reversed(text.split(".")))
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def quantile(values, q):
    data = sorted(values)
    index = (len(data) - 1) * q
    low = int(index)
    return data[low] + (data[min(low + 1, len(data) - 1)] - data[low]) * (index - low)


def ratio(count, total):
    return Decimal(count) / total if total else None


def coverage(metrics, name, sequence, keys):
    values = list(sequence)
    found = sum(key in keys for key in values)
    metrics[name] = {"matched": found, "total": len(values), "share": ratio(found, len(values))}
    return metrics[name]["share"]


class Calculation:
    def __init__(self, process, parameters):
        self.process = process
        self.params = parameters
        self.as_of = None
        self.metrics = {}

    def p(self, name):
        return Decimal(self.params[name])

    def load(self, tables):
        self.tables = tables
        for source, rows in tables.items():
            self.metrics[f"rows.{source}"] = len(rows)
            self.metrics[f"synthetic_rows.{source}"] = sum(row["synthetic_flag"] for row in rows)
            cols = MODEL_FIELDS.get(source, "").split()
            if cols:
                counts = Counter(col for row in rows for col in cols if missing(row[col]))
                self.metrics[f"missing.{source}"] = dict.fromkeys(cols, 0) | counts
        self.metrics["empty_optional_sources"] = [
            source for source, rows in tables.items() if not rows and source not in REQUIRED[self.scenario]
        ]
        unavailable = [source for source in REQUIRED[self.scenario] if not tables[source]]
        if unavailable:
            raise ValueError(f"Нет обязательных данных: {', '.join(unavailable)}")

    def check_dates(self, primary):
        dates = {}
        for source, rows in self.tables.items():
            if source not in DATE_COLUMNS or not rows:
                continue
            column = DATE_COLUMNS[source]
            parsed = [day(row[column]) for row in rows]
            distinct = sorted({value for value in parsed if value})
            dates[source] = distinct
            self.metrics[f"dates.{source}"] = {
                "min": distinct[0].isoformat() if distinct else None,
                "max": distinct[-1].isoformat() if distinct else None,
                "distinct": len(distinct),
                "missing_or_invalid": parsed.count(None),
            }
        if not dates[primary]:
            raise ValueError(f"Нет корректной даты расчёта в {primary}.{DATE_COLUMNS[primary]}")
        self.as_of = dates[primary][-1].isoformat()
        mismatches = {
            source: series[-1].isoformat() for source, series in dates.items()
            if series and series[-1].isoformat() != self.as_of
        }
        self.metrics["multiple_business_dates"] = len(dates[primary]) > 1
        self.metrics["date_mismatches"] = mismatches
        if mismatches and self.params["strict_dates"]:
            raise ValueError("Разные даты источников: " + ", ".join(f"{key} ({value})" for key, value in mismatches.items()))

