import asyncio
import json
from datetime import date
from pathlib import Path

from app.models import Status, Trigger
from app.orchestrator import Orchestrator
from app.runner import SimulatedRunner
from app.scenario_b import ScenarioBEngine


def test_scenario_b_engine_direct(tmp_path: Path):
    engine = ScenarioBEngine(data_dir=str(tmp_path))
    engine.load("2023-08-31")
    assert engine.quality_metrics["load"]["skipped_optional"] == []   # необязательных источников нет

    engine.validate()
    assert engine.quality_metrics["validate"]["active_trades"] > 0

    engine.calculate("MR-01", "2023-08-31")
    var_daily = engine.result["market_risk_metric_rub"]
    assert var_daily > 0

    # Проверка стресс-теста MR-08 (множитель 2.5x)
    engine.calculate("MR-08", "2023-08-31")
    assert engine.result["market_risk_metric_rub"] > var_daily

    artifact = engine.write_staging(str(tmp_path / "stage"), "task-test")
    published = engine.publish(artifact)
    assert published["published"] is True
    assert Path(artifact).exists()


def test_scenario_b_with_orchestrator(tmp_path: Path):
    async def _flow():
        orch = Orchestrator()
        SimulatedRunner(orch, step_seconds=0.01, data_dir=str(tmp_path))
        task, decision = orch.submit("MR-01", date(2023, 8, 31), Trigger.MANUAL, "tester")
        assert task is not None
        await asyncio.sleep(0.15)
        done = orch.get(task.id)
        assert done.status == Status.SUCCESS
        assert done.progress == 1.0

    asyncio.run(_flow())
