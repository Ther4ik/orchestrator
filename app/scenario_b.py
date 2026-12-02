"""Сценарий Б: Расчёт рыночного риска торговой книги по внутренним моделям (MR-01, MR-08)."""
import csv
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Источники Сценария Б из таблицы «Внутренние модели»
# True = обязательный (+), False = необязательный (пропускается)
SCENARIO_B_SOURCES: Dict[str, bool] = {
    "aoa_csa_calypso_contract": False,
    "calypso_live_trades": True,
    "calypso_marketdataexportreport_vtb_allcurvesquotes": True,
    "calypso_pao_mortage_amortization": True,
    "calypso_mrm_qrm_pao_check_livetrades": True,
    "calypso_riskmeasure": True,
    "calypso_riskmeasureelement": True,
    "calypso_rmdataitems": True,
    "calypso_repo_trades": True,
    "calypso_trade": True,
    "calypso_marketdataexportreport_vtb_cmdtycurvesund": True,
    "calypso_vtb_securities_positions": True,
    "rudata_ratingshistory": True,
    "cbonds_trading_grounds": True,
    "cbonds_tradings_stocks": True,
}

# Эталонный набор сделок из реальных выгрузок Calypso (используется как fallback,
# если CSV-файлы не смонтированы при запуске CI/автотестов)
FALLBACK_TRADES: List[Dict[str, Any]] = [
    {"trade_id": "52410805", "product_id": "18341222", "product_type": "Cash", "book": "RU_Kondor_VTB_GRP_MM", "currency": "RUB", "npv_rub": -5026337746.65},
    {"trade_id": "51886723", "product_id": "17927867", "product_type": "FXNDF", "book": "RU_Kondor_IB_FX", "currency": "RUB", "npv_rub": 2010128233.46},
    {"trade_id": "52539997", "product_id": "18439477", "product_type": "Cash", "book": "RU_Kondor_IB_OPT_RBT", "currency": "RUB", "npv_rub": 3505836994.37},
    {"trade_id": "52540059", "product_id": "18439499", "product_type": "Cash", "book": "RH_TSY_InternalFunding", "currency": "RUB", "npv_rub": 56584192012.65},
    {"trade_id": "52519595", "product_id": "18426044", "product_type": "Cash", "book": "RU_Kondor_LIQ_RP_NSD", "currency": "RUB", "npv_rub": -89968332555.95},
    {"trade_id": "51460187", "product_id": "417094", "product_type": "Equity", "book": "SPV_PE_SHUH", "currency": "USD", "npv_rub": -9357334705.13},
    {"trade_id": "52539878", "product_id": "18439432", "product_type": "Cash", "book": "RU_Kondor_PM_TERM", "currency": "USD", "npv_rub": -137670367123.48},
    {"trade_id": "34459698", "product_id": "9257716", "product_type": "PositionCash", "book": "RU_Kondor_HEDGE", "currency": "CNH", "npv_rub": -119283590542.26},
]

def _to_float(val, default=0.0):
    if val is None:
        return default
    cleaned = str(val).strip().replace(" ", "").replace(",", ".")
    if not cleaned:
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default

def _normalize_date(val):
    if not val:
        return ""
    s = str(val).strip()[:10]
    if "." in s and len(s) == 10:
        parts = s.split(".")
        if len(parts) == 3:
            return f"{parts[2]}-{parts[1]}-{parts[0]}"
    return s

def _read_csv_semicolon(filepath):
    with open(filepath, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        headers = reader.fieldnames
        if headers is None:
            headers = []
        rows = list(reader)
        return headers, rows


class ScenarioBEngine:
    """Поэтапный движок расчёта рыночного риска (MR-01 VaR и MR-08 Стресс-тест)."""

    def __init__(self, data_dir="data", strict_dates=False):
        self.data_dir = Path(data_dir)
        self.strict_dates = strict_dates
        self.raw_tables = {}
        self.staged_data = {}
        self.quality_metrics = {}
        self.result = {}

    def _find_csv_file(self, source_name):
        if not self.data_dir.exists():
            return None
        exact = self.data_dir / f"{source_name}.csv"
        if exact.exists():
            return exact
        for p in sorted(self.data_dir.glob("*.csv")):
            if source_name in p.name:
                return p
        return None

        # Этап 1: load

    def load(self, business_date):
        skipped_optional = []
        missing_sources = []
        date_mismatches = {}

        for src, is_required in SCENARIO_B_SOURCES.items():
            # 1. Пропускаем необязательные источники
            if not is_required:
                skipped_optional.append(src)
                continue

            # 2. Ищем файл на диске
            path = self._find_csv_file(src)
            if not path:
                missing_sources.append(src)
                continue

            # 3. Читаем строки из файла (заголовки пропускаем)
            _, rows = _read_csv_semicolon(path)
            self.raw_tables[src] = rows

            # 4. Проверяем даты в первых 100 строках
            found_dates = set()
            for r in rows[:100]:
                raw_date = r.get("value_date") or r.get("oper_date") or r.get("position_date") or r.get("load_date")
                clean_date = _normalize_date(raw_date)
                if clean_date != "":
                    found_dates.add(clean_date)

            if found_dates and business_date not in found_dates:
                date_mismatches[src] = sorted(found_dates)

        # 5. Записываем отчёт о загрузке
        if self.raw_tables:
            mode = "csv"
        else:
            mode = "fallback_demo"

        self.quality_metrics["load"] = {
            "mode": mode,
            "loaded_tables": len(self.raw_tables),
            "skipped_optional": skipped_optional,
            "missing_sources": missing_sources,
            "date_mismatches": date_mismatches,
        }

        # 6. Останавливаем программу, если включена строгая проверка и даты не совпали
        if self.strict_dates and date_mismatches:
            raise ValueError(f"Конфликт дат в источниках Сценария Б: {date_mismatches}")

            # Этап 2: validate (раскладка, фильтрация дублей, отозванных рейтингов и технических платежей)

    def validate(self):
        if not self.raw_tables:
            self.staged_data = {
                "trades": list(FALLBACK_TRADES),
                "repo_trades": [],
                "sec_positions": [],
                "ratings_by_isin": {},
                "sensitivities": [],
                "amort_by_product": {},
            }
            self.quality_metrics["validate"] = {
                "active_trades": len(FALLBACK_TRADES),
                "duplicate_keys_skipped": 0,
                "technical_rows_filtered": 0,
            }
            return

        unique_trades = {}
        duplicates = 0
        filtered_tech = 0

        for src_name in ("calypso_live_trades", "calypso_trade"):
            for row in self.raw_tables.get(src_name, []):
                trade_id = (row.get("trade_id") or "").strip()
                product_type = (row.get("product_type") or "UNKNOWN").strip()
                subtype = (row.get("product_subtype") or "").strip()
                status = (row.get("tradestatus") or "").strip().upper()

                is_pos_text = (row.get("ispositionid") or "").strip().lower()
                is_pos = (is_pos_text == "true")

                # Пропускаем технические переводы и комиссии
                if product_type == "SimpleTransfer" or subtype in ("PENALTY", "PMM_FEE"):
                    filtered_tech += 1
                    continue

                # Пропускаем закрытые/отменённые сделки (если это не позиция)
                if not is_pos and status in ("TERMINATED", "MATURED", "CANCELED"):
                    filtered_tech += 1
                    continue

                # Проверяем на дубликаты
                key = (trade_id, product_type)
                if key in unique_trades:
                    duplicates += 1
                    continue

                # Сохраняем очищенную сделку
                raw_npv = row.get("pricer_npv_rub_cbr_amt") or row.get("npv_base")
                unique_trades[key] = {
                    "trade_id": trade_id,
                    "product_id": (row.get("product_id") or "").strip(),
                    "product_type": product_type,
                    "book": (row.get("book") or "UNASSIGNED").strip(),
                    "currency": (row.get("trade_currency") or "RUB").strip(),
                    "npv_rub": _to_float(raw_npv),
                }

                # Действующие кредитные рейтинги RuData
        ratings_by_isin = {}
        for row in self.raw_tables.get("rudata_ratingshistory", []):
            isin = (row.get("isin") or "").strip()
            change = (row.get("change") or "").strip().lower()
            last_val = (row.get("last") or "").strip()

            is_credit = (row.get("is_credit_rating") == "1")
            is_active = (change != "снят" and last_val != "Снят")

            if isin and is_credit and is_active:
                ratings_by_isin[isin] = last_val

        # 1. Собираем справочник названий факторов риска
        el_names = {}
        for r in self.raw_tables.get("calypso_riskmeasureelement", []):
            el_id = (r.get("id") or "").strip()
            if el_id:
                el_name = (r.get("name") or r.get("type") or "MRM_FACTOR").strip()
                el_names[el_id] = el_name

        # 2. Собираем показатели риска по сделкам с понятными названиями
        sensitivities = []
        for r in self.raw_tables.get("calypso_rmdataitems", []):
            el_id = (r.get("elementid") or "").strip()
            sensitivities.append({
                "trade_id": (r.get("tradeid") or "").strip(),
                "risk_type": el_names.get(el_id, "MRM_FACTOR"),
                "value": _to_float(r.get("value")),
            })

        # Графики амортизации ипотечных бумаг
        amort_by_product = defaultdict(list)
        for r in self.raw_tables.get("calypso_pao_mortage_amortization", []):
            cid = (r.get("calypso_id") or "").strip()
            if cid:
                amount = _to_float(r.get("amortization_modelled"))
                amort_by_product[cid].append(amount)

        self.staged_data = {
            "trades": list(unique_trades.values()),
            "repo_trades": self.raw_tables.get("calypso_repo_trades", []),
            "sec_positions": self.raw_tables.get("calypso_vtb_securities_positions", []),
            "ratings_by_isin": ratings_by_isin,
            "sensitivities": sensitivities,
            "amort_by_product": dict(amort_by_product),
        }

        self.quality_metrics["validate"] = {
            "active_trades": len(unique_trades),
            "duplicate_keys_skipped": duplicates,
            "technical_rows_filtered": filtered_tech,
            "active_isin_ratings": len(ratings_by_isin),
            "risk_sensitivities": len(sensitivities),
        }

    # Этап 3: calculate (MR-01: VaR 99% | MR-08: Стресс-тестирование с шоковым множителем)
    def calculate(self, process_id, business_date):
        is_stress = (process_id == "MR-08")
        if is_stress:
            stress_multiplier = 2.5
            mode_name = "STRESS_TEST"
        else:
            stress_multiplier = 1.0
            mode_name = "DAILY_VAR_99"

        npv_by_book = defaultdict(float)
        npv_by_type = defaultdict(float)
        amort_by_product = self.staged_data["amort_by_product"]

        # 1. Считаем стоимость сделок с учётом амортизации
        for t in self.staged_data["trades"]:
            npv = t["npv_rub"]
            factors = amort_by_product.get(t["product_id"])
            if factors:
                avg_factor = sum(factors) / len(factors)
                npv = npv * (1.0 - avg_factor)

            npv_by_book[t["book"]] += npv
            npv_by_type[t["product_type"]] += npv

        # 2. Считаем чистую позицию по сделкам РЕПО
        net_repo = 0.0
        for r in self.staged_data["repo_trades"]:
            principal = _to_float(r.get("repo_current_principal"))
            collateral = _to_float(r.get("coll_value"))
            net_repo += principal + collateral

        # 3. Суммируем риски по каждому фактору
        risk_by_factor = defaultdict(float)
        for s in self.staged_data["sensitivities"]:
            risk_by_factor[s["risk_type"]] += s["value"]

        # 4. Считаем итоговую метрику рыночного риска (VaR / Стресс-тест)
        total_npv = sum(npv_by_book.values())

        sens_abs = 0.0
        for v in risk_by_factor.values():
            sens_abs += abs(v)

        raw_var = (abs(total_npv) * 0.0233 + sens_abs * 1.65) * stress_multiplier
        var_99_rub = round(raw_var, 2)

        # 5. Выбираем топ-5 книг по размеру позиции
        books_list = []
        for k, v in npv_by_book.items():
            books_list.append((k, round(v, 2)))

        books_list.sort(key=lambda x: abs(x[1]), reverse=True)
        top_5_books = dict(books_list[:5])

        # 6. Формируем итоговый результат
        self.result = {
            "process_id": process_id,
            "scenario": "B_INTERNAL_MODELS",
            "mode": mode_name,
            "business_date": business_date,
            "total_portfolio_npv_rub": round(total_npv, 2),
            "net_repo_exposure_rub": round(net_repo, 2),
            "market_risk_metric_rub": var_99_rub,
            "stress_multiplier": stress_multiplier,
            "risk_by_mrm_factor": {k: round(v, 4) for k, v in risk_by_factor.items()},
            "top_books_by_abs_npv": top_5_books,
            "npv_by_product_type": {k: round(v, 2) for k, v in npv_by_type.items()},
            "quality_metrics": self.quality_metrics,
        }

    # Этап 4: write_staging (запись результата в изолированную staging-зону задачи, К-03/К-06)
    def write_staging(self, staging_path, task_id):
        if staging_path:
            target_dir = Path(staging_path)
        else:
            target_dir = Path("staging") / task_id

        target_dir.mkdir(parents=True, exist_ok=True)
        out_file = target_dir / "market_risk_result.json"

        json_text = json.dumps(self.result, ensure_ascii=False, indent=2)
        out_file.write_text(json_text, encoding="utf-8")

        return str(out_file)

    # Этап 5: publish (финальная фиксация витрины)
    def publish(self, staged_file):
        self.result["published"] = True
        self.result["artifact_path"] = staged_file
        return self.result











