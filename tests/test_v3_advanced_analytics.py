"""Tests for v3 advanced analytics: forecasting, basket rules, geo logistics, elasticity & causal DID/AIPW."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from engine.analytics.basket import compute_category_associations
from engine.analytics.causal import compute_causal_diagnostics
from engine.analytics.elasticity import compute_price_elasticity
from engine.analytics.forecasting import run_forecast
from engine.analytics.geo import compute_geo_logistics
from engine.warehouse import Warehouse
from server.app import app


class TestV3AdvancedAnalytics(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.wh = Warehouse()
        cls.client = TestClient(app)

    def test_demand_forecast_rolling_backtest_and_bands(self) -> None:
        res = run_forecast(self.wh, metric="order_count", horizon=28, folds=4)
        self.assertEqual(res["horizon_days"], 28)
        self.assertEqual(len(res["forecast"]), 28)
        self.assertEqual(len(res["backtest"]), 3)
        self.assertGreater(res["skill_vs_seasonal_naive_pct"], 0.0)
        for pt in res["forecast"]:
            self.assertLessEqual(pt["lower_80"], pt["value"])
            self.assertLessEqual(pt["value"], pt["upper_80"])

    def test_category_basket_associations(self) -> None:
        res = compute_category_associations(self.wh)
        self.assertGreaterEqual(len(res["order_level"]["rules"]), 10)
        self.assertGreaterEqual(len(res["customer_level"]["rules"]), 10)
        top = res["order_level"]["rules"][0]
        self.assertGreater(top["lift"], 0.5)
        self.assertGreater(top["pair_count"], 0)

    def test_geo_logistics_corridors_and_heat_grid(self) -> None:
        res = compute_geo_logistics(self.wh, grid_deg=1.0)
        self.assertGreaterEqual(len(res["heat_grid"]), 100)
        self.assertGreaterEqual(len(res["flows"]), 20)
        cell = res["heat_grid"][0]
        self.assertTrue(-40.0 <= cell["lat"] <= 10.0)
        self.assertTrue(-80.0 <= cell["lng"] <= -30.0)

    def test_two_way_fe_price_elasticity(self) -> None:
        res = compute_price_elasticity(self.wh)
        pooled = res["pooled"]
        self.assertGreater(pooled["products"], 2000)
        self.assertLess(pooled["elasticity"], 0.0)  # Law of demand holds
        self.assertLess(pooled["ci95"][0], pooled["elasticity"])
        self.assertLess(pooled["elasticity"], pooled["ci95"][1])
        self.assertGreaterEqual(len(res["by_category"]), 10)

    def test_causal_aipw_and_correios_crisis_did(self) -> None:
        res = compute_causal_diagnostics(self.wh)
        aipw = res["sla_breach_aipw_uplift"]
        self.assertGreater(aipw["aipw_ate_pp"], 35.0)
        self.assertGreater(aipw["preventable_relative_risk_reduction_pct"], 70.0)

        did = res["correios_crisis_did"]
        self.assertTrue(did["parallel_trends_passed"])
        self.assertGreater(did["pre_trend_placebo_p_value"], 0.05)
        self.assertGreater(did["delay_rate_did_pp"], 8.0)
        self.assertLess(did["delay_rate_p_value"], 0.001)
        self.assertGreater(did["low_review_did_pp"], 3.0)
        self.assertGreaterEqual(len(did["event_study"]), 6)

    def test_v3_analytics_rest_endpoints(self) -> None:
        for path in (
            "/api/analytics/forecast?metric=gmv&horizon=14",
            "/api/analytics/basket",
            "/api/analytics/geo?grid_deg=1.0",
            "/api/analytics/elasticity",
            "/api/analytics/causal",
        ):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, f"Failed GET {path}")
            self.assertTrue(r.headers.get("X-Request-ID"))
            self.assertTrue(r.headers.get("X-Elapsed-Ms"))


if __name__ == "__main__":
    unittest.main()
