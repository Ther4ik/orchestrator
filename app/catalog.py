"""Справочники оркестратора: сценарии, процессы, источники данных (таблицы из папки data/).

Сценарии кейса:
  1 — расчёт рыночных рисков брокерского бизнеса по внутренней методологии (BR-01, движок app/scenario_a.py);
  2 — расчёт рыночного риска торговой книги по внутренним моделям (MR-01 VaR, MR-08 стресс-тест, app/scenario_b.py).

Вес, группа и признак «экстренный» — проектные допущения (см. К-01, К-07 в описании конфликтов).
Источники данных — только CSV-таблицы из data/: id источника = имя таблицы (имя файла без даты и расширения).
"""
from dataclasses import dataclass
from enum import Enum


STAGES = ("load", "validate", "calculate", "write_staging", "publish")   # этапы расчёта


class Weight(int, Enum):
    LIGHT = 1
    MEDIUM = 2
    HEAVY = 4


# Сценарии кейса. available=False — сценарий показан в списке, но запускать его нельзя.
# result_file — имя JSON с итогами расчёта в staging задачи (его отдаёт GET /tasks/{id}/result).
SCENARIOS: dict = {
    1: {"name": "Расчёт рыночных рисков брокерского бизнеса по внутренней методологии", "available": True,
        "result_file": "broker_risk_result.json"},
    2: {"name": "Расчёт рыночного риска торговой книги по внутренним моделям", "available": True,
        "result_file": "market_risk_result.json"},
}


@dataclass(frozen=True)
class Process:
    id: str
    name: str
    department: str          # CR / MR / LR
    schedule: str            # периодичность из легенды
    mode: str                # "auto" | "manual"
    weight: Weight
    group: str               # логически один и тот же расчёт
    sources: tuple           # источники, которые процесс ЧИТАЕТ
    emergency: bool = False  # экстренный ручной запуск (высший приоритет)
    scenario: int = 2        # номер сценария из SCENARIOS (по нему раннер выбирает движок)


# Таблицы из data/: {id источника: название}. Порядок = порядок в интерфейсе.
SOURCES: dict = {
    "calypso_live_trades": "Calypso: действующие сделки (live trades)",
    "calypso_trade": "Calypso: сделки (trade)",
    "calypso_repo_trades": "Calypso: сделки РЕПО",
    "calypso_vtb_securities_positions": "Calypso: позиции по ценным бумагам",
    "calypso_pao_mortage_amortization": "Calypso: амортизация ипотечных бумаг",
    "calypso_mrm_qrm_pao_check_livetrades": "Calypso MRM/QRM: проверка live trades",
    "calypso_riskmeasure": "Calypso: показатели риска (risk measure)",
    "calypso_riskmeasureelement": "Calypso: справочник факторов риска",
    "calypso_rmdataitems": "Calypso: значения показателей риска по сделкам",
    "calypso_marketdataexportreport_vtb_allcurvesquotes": "Calypso: котировки кривых (все кривые)",
    "rudata_ratingshistory": "RuData: история рейтингов",
    "cbonds_trading_grounds": "Cbonds: торговые площадки",
    "cbonds_tradings_stocks": "Cbonds: торги акциями",
    # таблицы сценария 1 (брокерский бизнес); cbonds_tradings_stocks используется и им (калибровка шока по акциям)
    "olb_rtsposition": "ОЛБ РТС: позиции по счетам",
    "olb_rtsclients": "ОЛБ РТС: клиенты и их средства",
    "olb_rtscontract": "ОЛБ РТС: справочник контрактов и ГО биржи",
    "olb_rtsparameters": "ОЛБ РТС: параметры",
}

# Какие таблицы читает каждый сценарий. Сверяются с движками тестами (ключи SCENARIO_A_SOURCES / SCENARIO_B_SOURCES).
SCENARIO_B_TABLES = tuple(k for k in SOURCES if not k.startswith("olb_"))
SCENARIO_A_TABLES = ("olb_rtsposition", "olb_rtsclients", "olb_rtscontract", "olb_rtsparameters",
                     "cbonds_tradings_stocks")

M, H = Weight.MEDIUM, Weight.HEAVY

PROCESSES: dict = {p.id: p for p in [
    # --- Сценарий 1: рыночные риски брокерского бизнеса по внутренней методологии ---
    # Вес, периодичность и группа — проектные допущения (в легенде кейса их нет): при необходимости поправьте здесь.
    Process("BR-01", "Расчёт рыночных рисков брокерского бизнеса", "MR", "Ежедневно после закрытия торгов", "auto",
            M, "BROKER-RISK", SCENARIO_A_TABLES, scenario=1),
    # --- Сценарий 2: рыночный риск торговой книги по внутренним моделям ---
    Process("MR-01", "Расчёт Value at Risk (VaR)", "MR", "Ежедневно после закрытия торгов", "auto", M, "VAR",
            SCENARIO_B_TABLES, scenario=2),
    Process("MR-08", "Внеплановое стресс-тестирование", "MR", "При резких изменениях рынка", "manual", H,
            "MKT-STRESS", SCENARIO_B_TABLES, emergency=True, scenario=2),
]}

# Источники, на которых строятся демо-сценарии: в интерфейсе подсвечиваются, остальные приглушены.
# Чтобы изменить подсветку, правьте только этот словарь: {id источника: (конфликт, подсказка)}.
DEMO_SOURCES: dict = {
    "calypso_live_trades": ("К-02", "Читают MR-01 и MR-08 (параллельное чтение разрешено). «Эксклюзивно» — запись ждёт читателей, новые запуски откладываются"),
    "calypso_trade": ("К-04", "Читают MR-01 и MR-08. «Новая версия» во время расчёта — задача остаётся на старой версии"),
    "calypso_marketdataexportreport_vtb_allcurvesquotes": ("К-05", "Статус «Обновляется» — запуск ждёт, «Готов» — стартует сам, «Ошибка» — отклоняется"),
}
