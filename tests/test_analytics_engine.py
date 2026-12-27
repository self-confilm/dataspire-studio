"""Numerical, invariant, and statistical tests for all 6 analytics engines."""

from __future__ import annotations

import unittest

from engine.analytics.ab_testing import evaluate_ab_test
from engine.analytics.anomaly import detect_daily_anomalies
from engine.analytics.attribution import compute_gmv_attribution
from engine.analytics.cohort import compute_cohort_retention
from engine.analytics.funnel_sla import compute_funnel_and_sla
from engine.analytics.rfm import compute_rfm_segmentation
from engine.protocol import ABTestRequest
from engine.warehouse import Warehouse


class TestAnalyticsEngines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.wh = Warehouse()

    def test_rfm_segmentation_invariants(self) -> None:
        res = compute_rfm_segmentation(self.wh, n_clusters=5)
        self.assertEqual(len(res["segments"]), 5)
        self.assertGreater(res["total_customers"], 50000)
        self.assertGreater(res["silhouette_score"], 0.15)
        share_sum = sum(s["customer_share_pct"] for s in res["segments"])
        self.assertAlmostEqual(share_sum, 100.0, delta=0.5)

    def test_cohort_retention_matrix(self) -> None:
        res = compute_cohort_retention(self.wh, max_months=8)
        self.assertGreaterEqual(res["cohort_count"], 10)
        for c in res["cohorts"]:
            self.assertEqual(c["retention_pct"]["M0"], 100.0)

    def test_funnel_monotonicity_and_delay_impact(self) -> None:
        res = compute_funnel_and_sla(self.wh)
        counts = [s["count"] for s in res["funnel"]]
        # Stages 1..5 are strictly monotonic non-increasing
        for i in range(4):
            self.assertGreaterEqual(counts[i], counts[i + 1])
        stat = res["sla_statistical_test"]
        self.assertGreater(stat["delayed_low_review_pct"], stat["on_time_low_review_pct"] * 3.0)
        self.assertLess(stat["p_value"], 1e-10)

    def test_anomaly_detection_finds_black_friday_spike(self) -> None:
        res = detect_daily_anomalies(self.wh, metric="gmv", window=21, z_threshold=2.8)
        self.assertGreater(res["anomaly_count"], 0)
        dates = {a["date"] for a in res["anomalies"]}
        # Olist's famous 2017-11-24 Black Friday spike must be caught
        self.assertIn("2017-11-24", dates)

    def test_shapley_gmv_attribution_exact_additivity(self) -> None:
        res = compute_gmv_attribution(self.wh, base_month="2017-10", target_month="2017-11")
        s = res["summary"]
        reconstructed = s["volume_effect_brl"] + s["aov_effect_brl"]
        self.assertAlmostEqual(reconstructed, s["total_delta"], delta=1.0)

    def test_ab_testing_frequentist_and_bayesian(self) -> None:
        req = ABTestRequest(
            control_visitors=25000,
            control_conversions=850,
            variant_visitors=25000,
            variant_conversions=980,
            control_avg_order_value=155.0,
            variant_avg_order_value=165.0,
            subsidy_cost_per_order=5.0,
        )
        res = evaluate_ab_test(req)
        self.assertTrue(res["significant"])
        self.assertGreater(res["bayesian_prob_variant_better_pct"], 99.0)
        self.assertEqual(res["verdict"], "SHIP_VARIANT")


if __name__ == "__main__":
    unittest.main()
