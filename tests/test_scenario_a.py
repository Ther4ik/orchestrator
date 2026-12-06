"""Ручная проверка модели А (задача 1.8): три примера, посчитанных на бумаге. Запуск: python -m unittest -v"""
import unittest
from pathlib import Path

from app.scenario_a import ScenarioAEngine, product_code, tiered_margin


def run(data_dir="no_such_dir"):
    e = ScenarioAEngine(data_dir)
    e.load("2026-11-23")
    e.layout()
    e.calculate("BR-01", "2026-11-23")
    return e, {r["account"]: r for r in e.account_rows}


class ManualExamples(unittest.TestCase):
    def test_tiered_margin(self):
        self.assertAlmostEqual(tiered_margin(900_000, 500_000, 800_000, .10, .20, .40), 150_000)
        self.assertAlmostEqual(tiered_margin(100, 500, 800, .1, .2, .4), 10)          # ниже ЛК1

    def test_product_code(self):
        self.assertEqual(product_code("SiH4"), "Si")
        self.assertEqual(product_code("SR28750BB4"), "SR")
        self.assertEqual(product_code("CNYRUBF"), "CNYRUBF")

    def test_account_1_stress_warning(self):
        _, r = run()
        a = r["RTS*0001"]
        self.assertAlmostEqual(a["required_margin"], 172_500)
        self.assertAlmostEqual(a["stress_loss"], 217_500)
        self.assertAlmostEqual(a["coverage_k"], 300_000 / 172_500, places=4)
        self.assertEqual(a["status"], "STRESS_WARNING")


    def test_account_2_force_close(self):
        _, r = run()
        b = r["RTS*0002"]
        self.assertAlmostEqual(b["required_margin"], 6_900)
        self.assertAlmostEqual(b["shortfall"], 3_900)
        self.assertEqual(b["status"], "FORCE_CLOSE")


@unittest.skipUnless(Path("data").exists() and any(Path("data").glob("*olb_rtsposition*.csv")), "нет CSV в data/")
class RealData(unittest.TestCase):
    def test_invariants(self):
        e, rows = run("data")
        self.assertEqual(e.quality_metrics["layout"]["notional_mismatch"], 0)    # plan_net_pos_est == cur_net·price
        for r in rows.values():
            self.assertGreaterEqual(r["required_margin"], 0)
            self.assertLessEqual(r["required_margin"], r["gross_value"] + 1e-6)   # ставки ≤ 100 %
        self.assertEqual(sum(e.result["accounts_by_status"].values()), len(rows))


if __name__ == "__main__":
    unittest.main()
