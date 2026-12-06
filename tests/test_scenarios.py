"""Конфликты К-01…К-07 на двух процессах сценария 2: MR-01 (VaR) и MR-08 (экстренный стресс-тест, тяжёлый).
Запуск: python -m unittest -v"""
import unittest
from datetime import date
from pathlib import Path

from app.catalog import (DEMO_SOURCES, PROCESSES, SCENARIO_A_TABLES, SCENARIO_B_TABLES, SCENARIOS, SOURCES,
                         STAGES, Weight)
from app.models import SourceStatus, Status, Trigger
from app.orchestrator import Limits, Orchestrator
from app.scenario_a import SCENARIO_A_SOURCES
from app.scenario_b import SCENARIO_B_SOURCES, ScenarioBEngine

D = date(2026, 11, 23)
D2 = date(2026, 11, 22)
D3 = date(2026, 11, 21)
AUTO, MAN = Trigger.SCHEDULED, Trigger.MANUAL
S_LIVE = "calypso_live_trades"
S_TRADE = "calypso_trade"
S_QUOTES = "calypso_marketdataexportreport_vtb_allcurvesquotes"


class Catalog(unittest.TestCase):
    def test_processes_by_scenario(self):
        self.assertEqual(set(PROCESSES), {"BR-01", "MR-01", "MR-08"})
        self.assertEqual(PROCESSES["BR-01"].scenario, 1)
        self.assertEqual({PROCESSES["MR-01"].scenario, PROCESSES["MR-08"].scenario}, {2})

    def test_scenarios_listed(self):
        self.assertEqual(set(SCENARIOS), {1, 2})
        self.assertTrue(SCENARIOS[1]["available"] and SCENARIOS[2]["available"])
        self.assertNotEqual(SCENARIOS[1]["result_file"], SCENARIOS[2]["result_file"])
        self.assertTrue(all(p.scenario in SCENARIOS and SCENARIOS[p.scenario]["available"] for p in PROCESSES.values()))

    def test_every_source_is_used_by_some_process(self):
        used = {s for p in PROCESSES.values() for s in p.sources}
        self.assertEqual(used, set(SOURCES))

    def test_catalog_tables_match_engines(self):          # каталог и движки не должны разойтись
        self.assertEqual(set(SCENARIO_A_TABLES), set(SCENARIO_A_SOURCES))
        self.assertEqual(set(SCENARIO_B_TABLES), set(SCENARIO_B_SOURCES))
        self.assertEqual(set(PROCESSES["BR-01"].sources), set(SCENARIO_A_TABLES))
        self.assertEqual(set(PROCESSES["MR-01"].sources), set(SCENARIO_B_TABLES))

    def _missing_in_data(self, tables):
        data = Path(__file__).resolve().parent.parent / "data"
        if not data.exists():
            self.skipTest("папка data/ не смонтирована")
        engine = ScenarioBEngine(data_dir=str(data))
        return [s for s in tables if engine._find_csv_file(s) is None]

    def test_scenario_2_sources_are_tables_from_data(self):
        self.assertEqual(self._missing_in_data(SCENARIO_B_TABLES), [])

    def test_scenario_1_sources_are_tables_from_data(self):
        missing = self._missing_in_data(SCENARIO_A_TABLES)
        if len(missing) == len(SCENARIO_A_TABLES) - 1 and "cbonds_tradings_stocks" not in missing:
            self.skipTest(f"в data/ пока нет таблиц сценария 1: {missing}. Добавьте CSV, и расчёт BR-01 заработает")
        self.assertEqual(missing, [])

    def test_demo_sources_exist(self):
        self.assertTrue(set(DEMO_SOURCES) <= set(SOURCES))

    def test_weights_and_groups(self):
        self.assertEqual(PROCESSES["MR-01"].weight, Weight.MEDIUM)
        self.assertEqual(PROCESSES["MR-08"].weight, Weight.HEAVY)
        self.assertTrue(PROCESSES["MR-08"].emergency)
        self.assertNotEqual(PROCESSES["MR-01"].group, PROCESSES["MR-08"].group)   # разные расчёты


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.o = Orchestrator()

    # ---------------------------------------------------------------- К-01
    def test_k01_duplicate_request_rejected(self):
        t1, _ = self.o.submit("MR-01", D, AUTO)
        t2, d2 = self.o.submit("MR-01", D, MAN)
        self.assertEqual(t1.status, Status.RUNNING)
        self.assertEqual(t2.status, Status.REJECTED)
        self.assertEqual(d2.reasons[0].code, "К-01")
        self.assertEqual(d2.reasons[0].blocked_by, t1.id)

    def test_k01_other_date_is_not_a_conflict(self):
        self.o.submit("MR-01", D, AUTO)
        t2, _ = self.o.submit("MR-01", D2, MAN)
        self.assertEqual(t2.status, Status.RUNNING)

    def test_k01_duplicate_allowed_after_finish(self):
        t1, _ = self.o.submit("MR-01", D, AUTO)
        self.o.complete(t1.id)
        t2, _ = self.o.submit("MR-01", D, MAN)
        self.assertEqual(t2.status, Status.RUNNING)

    # ---------------------------------------------------------------- К-02
    def test_k02_parallel_reads_and_exclusive_write_waits(self):
        a, _ = self.o.submit("MR-01", D, AUTO)       # читает все таблицы
        b, _ = self.o.submit("MR-08", D, MAN)        # тоже читает calypso_live_trades
        self.assertEqual((a.status, b.status), (Status.RUNNING, Status.RUNNING))
        res = self.o.update_source(S_LIVE, "exclusive")
        self.assertFalse(res["applied"])
        self.assertEqual(self.o.sources[S_LIVE].version, 1)
        c, dc = self.o.submit("MR-01", D2, AUTO)     # новое чтение перед записью не пускаем
        self.assertEqual(c.status, Status.QUEUED)
        self.assertIn("К-02", {r.code for r in dc.reasons})
        self.o.complete(a.id)
        self.assertEqual(self.o.sources[S_LIVE].version, 1)   # MR-08 ещё читает
        self.o.complete(b.id)
        self.assertEqual(self.o.sources[S_LIVE].version, 2)   # запись применилась
        self.assertEqual(c.status, Status.RUNNING)
        self.assertEqual(c.snapshot[S_LIVE], 2)

    def test_k02_exclusive_update_applies_immediately_when_no_readers(self):
        res = self.o.update_source(S_LIVE, "exclusive")
        self.assertTrue(res["applied"])
        self.assertEqual(self.o.sources[S_LIVE].version, 2)

    # ---------------------------------------------------------------- К-03
    def test_k03_same_process_different_dates_parallel_isolated(self):
        a, _ = self.o.submit("MR-01", D2, MAN, "u1")
        b, _ = self.o.submit("MR-01", D, MAN, "u2")
        self.assertEqual((a.status, b.status), (Status.RUNNING, Status.RUNNING))
        self.assertNotEqual(a.staging, b.staging)

    def test_k03_different_processes_same_date_parallel(self):
        a, _ = self.o.submit("MR-01", D, AUTO)
        b, _ = self.o.submit("MR-08", D, MAN)        # общие таблицы — чтение совместимо
        self.assertEqual((a.status, b.status), (Status.RUNNING, Status.RUNNING))
        self.assertNotEqual(a.staging, b.staging)

    def test_k03_scenario_1_and_2_run_in_parallel(self):
        a, _ = self.o.submit("BR-01", D, AUTO)       # сценарий 1
        b, _ = self.o.submit("MR-01", D, AUTO)       # сценарий 2: общая только cbonds_tradings_stocks (чтение + чтение)
        c, _ = self.o.submit("MR-08", D, MAN)
        self.assertEqual((a.status, b.status, c.status), (Status.RUNNING,) * 3)
        self.assertEqual(self.o.load()["load"], 8)   # 2 + 2 + 4

    def test_k02_exclusive_update_of_shared_table_waits_for_both_scenarios(self):
        a, _ = self.o.submit("BR-01", D, AUTO)
        b, _ = self.o.submit("MR-01", D, AUTO)
        res = self.o.update_source("cbonds_tradings_stocks", "exclusive")
        self.assertFalse(res["applied"])
        self.o.complete(a.id)
        self.assertEqual(self.o.sources["cbonds_tradings_stocks"].version, 1)   # MR-01 ещё читает
        self.o.complete(b.id)
        self.assertEqual(self.o.sources["cbonds_tradings_stocks"].version, 2)

    def test_k03_batch_no_deadlock_everything_finishes(self):
        tasks = []
        for day in (D, D2, D3):
            tasks.append(self.o.submit("MR-01", day, AUTO)[0])
            tasks.append(self.o.submit("MR-08", day, MAN)[0])
        self.assertTrue(any(t.status == Status.QUEUED for t in tasks))      # часть реально ждёт
        for _ in range(100):                          # «исполнитель»: завершаем всё, что запущено
            self.assertLessEqual(self.o.load()["running"], self.o.limits.max_running)
            running = [t for t in tasks if t.status == Status.RUNNING]
            if not running:
                break
            for t in running:
                self.o.complete(t.id)
        self.assertTrue(all(t.status == Status.SUCCESS for t in tasks))     # никто не завис, дублей нет
        self.assertEqual(self.o.load()["running"], 0)
        self.assertTrue(all(not s.readers for s in self.o.sources.values()))

    # ---------------------------------------------------------------- К-04
    def test_k04_source_update_does_not_affect_running_task(self):
        t, _ = self.o.submit("MR-01", D, AUTO)
        self.assertEqual(t.snapshot[S_TRADE], 1)
        self.o.update_source(S_TRADE, "versioned")               # v2 пришла во время расчёта
        self.assertEqual(self.o.sources[S_TRADE].version, 2)
        self.assertEqual(t.snapshot[S_TRADE], 1)                 # расчёт остался на v1
        self.assertEqual(t.to_dict(self.o.current_versions())["newer_versions_available"][S_TRADE],
                         {"used": 1, "current": 2})
        self.o.complete(t.id)
        self.assertEqual(self.o.results[("MR-01", D)]["source_versions"][S_TRADE], 1)
        t2, _ = self.o.submit("MR-01", D2, AUTO)                 # новый запуск берёт свежую версию
        self.assertEqual(t2.snapshot[S_TRADE], 2)

    # ---------------------------------------------------------------- К-05
    def test_k05_waits_for_source_ready_then_autostarts(self):
        self.o.set_source_status(S_QUOTES, SourceStatus.UPDATING)
        t, d = self.o.submit("MR-01", D, AUTO)
        self.assertEqual(t.status, Status.QUEUED)
        self.assertEqual(d.reasons[0].code, "К-05")
        self.o.set_source_status(S_QUOTES, SourceStatus.READY)
        self.assertEqual(t.status, Status.RUNNING)

    def test_k05_source_error_rejects(self):
        self.o.set_source_status(S_QUOTES, SourceStatus.ERROR)
        t, _ = self.o.submit("MR-08", D, MAN)
        self.assertEqual(t.status, Status.REJECTED)

    # ---------------------------------------------------------------- К-06
    def test_k06_failure_releases_resources_and_retry_works(self):
        t, _ = self.o.submit("MR-01", D, AUTO)
        self.o.fail(t.id, "сбой")
        self.assertEqual(t.status, Status.FAILED)
        self.assertNotIn(("MR-01", D), self.o.results)           # частичный результат не опубликован
        self.assertIsNone(t.staging)
        self.assertTrue(all(not s.readers for s in self.o.sources.values()))
        t2, _ = self.o.retry(t.id)
        self.assertEqual((t2.status, t2.attempt, t2.retry_of), (Status.RUNNING, 2, t.id))
        self.assertNotEqual(t2.id, t.id)

    def test_k06_failure_unblocks_waiting_task(self):
        a, _ = self.o.submit("MR-08", D, MAN)
        b, _ = self.o.submit("MR-08", D2, MAN)
        c, _ = self.o.submit("MR-08", D3, MAN)                   # третий тяжёлый ждёт
        self.assertEqual(c.status, Status.QUEUED)
        self.o.fail(a.id, "сбой")
        self.assertEqual(c.status, Status.RUNNING)               # ожидавший стартовал сам

    def test_k06_cannot_retry_running_task(self):
        t, _ = self.o.submit("MR-01", D, AUTO)
        with self.assertRaises(ValueError):
            self.o.retry(t.id)

    # ---------------------------------------------------------------- К-07
    def test_k07_heavy_limit_and_priority(self):
        h1, _ = self.o.submit("MR-08", D, MAN)
        h2, _ = self.o.submit("MR-08", D2, MAN)
        h3, d3 = self.o.submit("MR-08", D3, MAN)                 # третий тяжёлый
        self.assertEqual((h1.status, h2.status, h3.status), (Status.RUNNING, Status.RUNNING, Status.QUEUED))
        self.assertEqual({r.code for r in d3.reasons}, {"К-07"})
        self.assertEqual(len(d3.reasons), 2)                     # и нагрузка 8/8, и лимит тяжёлых
        self.assertEqual(self.o.load()["load"], 8)
        v, _ = self.o.submit("MR-01", D, AUTO)                   # даже средний не помещается при 8/8
        self.assertEqual(v.status, Status.QUEUED)
        self.o.complete(h1.id)
        self.assertEqual(h3.status, Status.RUNNING)              # экстренный обогнал плановый MR-01
        self.assertEqual(v.status, Status.QUEUED)
        self.assertEqual(self.o.load()["heavy"], 2)
        self.o.complete(h2.id)
        self.assertEqual(v.status, Status.RUNNING)               # дождался своей очереди

    def test_k07_scheduled_load_blocks_emergency_until_resources_free(self):
        a, _ = self.o.submit("MR-01", D, AUTO)
        b, _ = self.o.submit("MR-01", D2, AUTO)
        c, _ = self.o.submit("MR-01", D3, AUTO)                  # занято 6 из 8
        h, dh = self.o.submit("MR-08", D, MAN)                   # 6 + 4 > 8
        self.assertEqual(h.status, Status.QUEUED)
        self.assertEqual(dh.reasons[0].code, "К-07")
        self.o.complete(a.id)                                    # освободилось 2 -> 4 + 4 = 8
        self.assertEqual(h.status, Status.RUNNING)

    def test_limits_configurable(self):
        o = Orchestrator(Limits(max_running=1))
        a, _ = o.submit("MR-01", D, AUTO)
        b, _ = o.submit("MR-08", D, MAN)
        self.assertEqual((a.status, b.status), (Status.RUNNING, Status.QUEUED))

    # ---------------------------------------------------------------- ядро: валидация и устойчивость
    def test_unknown_process_rejected(self):
        for pid in ("CR-01", "LR-03", "XX-99"):                  # убраны из каталога / не существуют
            with self.assertRaises(ValueError):
                self.o.submit(pid, D, MAN)

    def test_unknown_failure_stage_rejected_by_core(self):
        with self.assertRaises(ValueError):
            self.o.submit("MR-01", D, AUTO, simulate_failure_at="nope")
        self.assertEqual(len(self.o.tasks), 0)                   # задача не создана

    def test_all_stages_are_valid_failure_points(self):
        for i, stage in enumerate(STAGES):
            t, _ = Orchestrator().submit("MR-01", date(2026, 11, 1 + i), AUTO, simulate_failure_at=stage)
            self.assertEqual(t.simulate_failure_at, stage)

    def test_runner_hook_failure_does_not_leak_resources(self):
        def boom(task):
            raise RuntimeError("нет event loop")
        o = Orchestrator(on_start=boom)
        t, _ = o.submit("MR-01", D, AUTO)
        self.assertEqual(t.status, Status.FAILED)
        self.assertIn("нет event loop", t.error)
        self.assertTrue(all(not s.readers for s in o.sources.values()))
        self.assertEqual(o.load()["running"], 0)


if __name__ == "__main__":
    unittest.main()
