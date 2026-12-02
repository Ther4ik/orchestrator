"""Исполнение расчётов (asyncio): Сценарий Б (MR-01, MR-08) + имитация для остальных процессов."""
import asyncio

from .catalog import STAGES
from .models import Status, Task
from .orchestrator import Orchestrator
from .scenario_b import ScenarioBEngine

SCENARIO_B_PROCESSES = {"MR-01", "MR-08"}


class SimulatedRunner:
    def __init__(self, orch: Orchestrator, step_seconds: float = 1.0, data_dir: str = "data"):
        self.orch = orch
        self.step = step_seconds
        self.data_dir = data_dir
        orch.on_start = self.start

    def start(self, task: Task):
        asyncio.get_running_loop().create_task(self._run(task.id))

    async def _run(self, task_id: str):
        task = self.orch.get(task_id)
        engine = ScenarioBEngine(data_dir=self.data_dir) if task.process_id in SCENARIO_B_PROCESSES else None
        staged_file = ""

        try:
            for i, stage in enumerate(STAGES, 1):
                await asyncio.sleep(self.step)
                if task.status != Status.RUNNING:  # отменили во время работы
                    return
                if task.simulate_failure_at == stage:
                    self.orch.fail(task_id, f"Имитация сбоя на этапе «{stage}» (обрыв соединения с БД)")
                    return

                # Реальный расчёт для Сценария Б (Внутренние модели: MR-01, MR-08)
                if engine is not None:
                    b_date = task.business_date.isoformat()
                    if stage == "load":
                        engine.load(b_date)
                    elif stage == "validate":
                        engine.validate()
                    elif stage == "calculate":
                        engine.calculate(task.process_id, b_date)
                    elif stage == "write_staging":
                        staged_file = engine.write_staging(task.staging, task.id)
                    elif stage == "publish":
                        engine.publish(staged_file)

                self.orch.report_progress(task_id, stage, i / len(STAGES))
            self.orch.complete(task_id)
        except asyncio.CancelledError:  # остановка сервера: не оставляем задачу «вечно выполняющейся»
            self.orch.fail(task_id, "Исполнение прервано (остановка сервиса)")
            raise
        except Exception as e:  # любая ошибка расчёта = штатный сбой (К-06)
            self.orch.fail(task_id, f"Ошибка исполнителя: {e}")
