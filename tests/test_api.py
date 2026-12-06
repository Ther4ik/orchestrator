"""Тесты REST API (нужны fastapi и httpx; без них пропускаются)."""
import os
import tempfile
import time
import unittest

try:
    from fastapi.testclient import TestClient
    from app.main import app
    HAVE_API = True
except ImportError:      # pragma: no cover
    HAVE_API = False


@unittest.skipUnless(HAVE_API, "fastapi/httpx не установлены")
class Api(unittest.TestCase):
    def setUp(self):
        from app import main
        from app.orchestrator import Orchestrator
        from app.runner import SimulatedRunner
        main.orch = Orchestrator()                       # чистое состояние на каждый тест
        main.runner = SimulatedRunner(main.orch, 5.0)    # этапы долгие: тест успевает отменить задачу
        self._cm = TestClient(app)
        self.client = self._cm.__enter__()               # один event loop на тест -> фоновый исполнитель жив между запросами
        self.addCleanup(self._cm.__exit__, None, None, None)

    def post(self, **kw):
        body = {"process_id": "MR-01", "business_date": "2026-11-23", **kw}
        return self.client.post("/tasks", json=body)

    def test_create_and_get_task(self):
        r = self.post()
        self.assertEqual(r.status_code, 201)
        tid = r.json()["task"]["id"]
        self.assertEqual(self.client.get(f"/tasks/{tid}").status_code, 200)

    def test_processes_endpoint_lists_both_scenarios(self):
        items = {x["id"]: x for x in self.client.get("/processes").json()}
        self.assertEqual(set(items), {"BR-01", "MR-01", "MR-08"})
        self.assertEqual([items[k]["scenario"] for k in ("BR-01", "MR-01", "MR-08")], [1, 2, 2])

    def test_scenarios_endpoint_lists_both_scenarios(self):
        items = {x["id"]: x for x in self.client.get("/scenarios").json()}
        self.assertEqual(set(items), {1, 2})
        self.assertTrue(items[1]["available"] and items[2]["available"])
        self.assertEqual(items[1]["processes"], ["BR-01"])
        self.assertEqual(items[2]["processes"], ["MR-01", "MR-08"])

    def test_sources_are_data_tables_and_mark_demo_sources(self):
        items = self.client.get("/sources").json()
        self.assertEqual(len(items), 17)
        self.assertTrue(all(not x["id"].startswith("SRC-") for x in items))
        marked = {x["id"]: x["demo"]["conflict"] for x in items if x["demo"]}
        self.assertEqual(marked, {"calypso_live_trades": "К-02", "calypso_trade": "К-04",
                                  "calypso_marketdataexportreport_vtb_allcurvesquotes": "К-05"})

    def test_removed_process_is_404(self):
        self.assertEqual(self.post(process_id="CR-01").status_code, 404)

    def test_result_unavailable_until_task_succeeds(self):
        tid = self.post().json()["task"]["id"]                  # этапы по 5 с: задача ещё выполняется
        self.assertEqual(self.client.get(f"/tasks/{tid}/result").status_code, 409)
        self.assertEqual(self.client.get("/tasks/T-9999/result").status_code, 404)

    def _run_to_success(self, process_id):
        """Прогоняет задачу через настоящий раннер (запасные данные, быстрые этапы) и возвращает её результат."""
        from app import main
        from app.runner import SimulatedRunner
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)                                      # staging пишется в текущую папку
            self.addCleanup(os.chdir, old_cwd)
            main.runner = SimulatedRunner(main.orch, 0.01, data_dir=os.path.join(tmp, "no-data"))   # без CSV -> запасные данные
            r = self.post(process_id=process_id, business_date="2026-11-24")
            self.assertEqual(r.status_code, 201)
            tid = r.json()["task"]["id"]
            for _ in range(100):
                if self.client.get(f"/tasks/{tid}").json()["status"] == "Успешно":
                    break
                time.sleep(0.05)
            res = self.client.get(f"/tasks/{tid}/result")
            os.chdir(old_cwd)
            return res

    def test_result_scenario_2(self):
        res = self._run_to_success("MR-01")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual((body["process_id"], body["scenario"]), ("MR-01", "B_INTERNAL_MODELS"))
        for key in ("market_risk_metric_rub", "total_portfolio_npv_rub", "net_repo_exposure_rub",
                    "top_books_by_abs_npv", "npv_by_product_type", "quality_metrics"):
            self.assertIn(key, body)

    def test_result_scenario_1(self):
        res = self._run_to_success("BR-01")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual((body["process_id"], body["scenario"]), ("BR-01", "A_BROKER"))
        for key in ("market_risk_metric_rub", "total_required_margin_rub", "total_stress_loss_rub",
                    "total_shortfall_rub", "accounts_by_status", "required_margin_by_asset_class",
                    "top_accounts_by_shortfall", "quality_metrics"):
            self.assertIn(key, body)

    def test_unknown_process_is_404(self):
        self.assertEqual(self.post(process_id="XX-99").status_code, 404)

    def test_bad_failure_stage_is_422(self):
        self.assertEqual(self.post(simulate_failure_at="nope").status_code, 422)

    def test_empty_requester_is_422(self):
        self.assertEqual(self.post(requested_by="").status_code, 422)

    def test_audit_limit_validated(self):
        self.assertEqual(self.client.get("/audit?limit=0").status_code, 422)
        self.assertEqual(self.client.get("/audit?limit=-5").status_code, 422)
        self.assertEqual(self.client.get("/audit?limit=10").status_code, 200)

    def test_cancel_and_retry_flow(self):
        tid = self.post().json()["task"]["id"]
        self.assertEqual(self.client.post(f"/tasks/{tid}/cancel").status_code, 200)
        self.assertEqual(self.client.post(f"/tasks/{tid}/cancel").status_code, 409)
        r = self.client.post(f"/tasks/{tid}/retry")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["task"]["attempt"], 2)

    def test_missing_task_is_404(self):
        self.assertEqual(self.client.get("/tasks/T-9999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
