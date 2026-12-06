"""Консольное демо без FastAPI: python demo.py — печатает порядок выполнения операций."""
import asyncio
from datetime import date

from app.models import Trigger
from app.orchestrator import Orchestrator
from app.runner import SimulatedRunner

D = date(2026, 11, 23)
D2 = date(2026, 11, 22)


async def main():
    orch = Orchestrator()
    SimulatedRunner(orch, step_seconds=0.2)
    orch.submit("BR-01", D, Trigger.SCHEDULED, "scheduler")           # сценарий 1: брокерский риск
    orch.submit("MR-01", D, Trigger.SCHEDULED, "scheduler")           # сценарий 2: плановый VaR
    orch.submit("MR-01", D, Trigger.MANUAL, "ivanov")                  # К-01: дубль -> отклонён
    orch.submit("MR-08", D, Trigger.MANUAL, "petrov")                  # К-07: экстренный стресс-тест, тяжёлый
    await asyncio.sleep(0.3)
    orch.update_source("calypso_trade", "versioned")                   # К-04: новые данные во время расчёта
    orch.submit("MR-01", D2, Trigger.SCHEDULED, "scheduler", simulate_failure_at="calculate")  # К-06: сбой
    await asyncio.sleep(3)
    failed = next(t for t in orch.tasks.values() if t.business_date == D2)
    orch.retry(failed.id)
    await asyncio.sleep(2)

    print(f"{'время':<13}{'событие':<18}{'задача':<8}{'процесс':<8}детали")
    for e in orch.audit:
        print(f"{e['ts'][11:23]:<13}{e['event']:<18}{(e['task_id'] or '-'):<8}{(e['process_id'] or '-'):<8}{e['text']}")


if __name__ == "__main__":
    asyncio.run(main())
