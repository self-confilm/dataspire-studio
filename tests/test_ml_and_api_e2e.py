"""ML Risk Model, Real-Time Decision Engine, DeepSeek Agent, and FastAPI/WebSocket E2E tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from engine.protocol import LiveOrderFrame
from server.app import app
from server.deps import get_services


class TestMLDecisionAndApiE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.svc = get_services()
        cls.client = TestClient(app)

    def test_risk_model_trains_and_achieves_meaningful_lift(self) -> None:
        meta = self.svc.risk_service.get_metadata()
        self.assertGreaterEqual(meta["roc_auc"], 0.60)
        self.assertGreaterEqual(meta["top_decile_lift"], 2.0)
        self.assertLessEqual(meta["ece"], 0.08)
        self.assertEqual(len(meta["reliability_curve"]), 10)
        self.assertGreaterEqual(len(meta["model_comparison"]), 3)

    def test_decision_engine_guardrails_and_latency(self) -> None:
        self.svc.risk_service.ensure_loaded()
        high_risk = LiveOrderFrame(
            order_id="TEST-HIGH",
            order_value=420.0,
            freight_value=65.0,
            estimated_days=32.0,
            is_same_state=0,
            seller_delay_rate_pct=32.0,
            seller_avg_review=2.8,
        )
        low_risk = LiveOrderFrame(
            order_id="TEST-LOW",
            order_value=80.0,
            freight_value=10.0,
            estimated_days=7.0,
            is_same_state=1,
            seller_delay_rate_pct=2.0,
            seller_avg_review=4.8,
        )
        r_high = self.svc.decision_engine.evaluate(high_risk)
        r_low = self.svc.decision_engine.evaluate(low_risk)
        self.assertGreater(r_high.low_review_risk_prob, r_low.low_review_risk_prob)
        self.assertLess(r_high.latency_ms, 200.0)
        self.assertEqual(len(r_high.top_actions), 4)

    def test_rest_api_endpoints_e2e(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        h = self.client.get("/api/overview/health").json()
        self.assertEqual(h["status"], "ok")

        kpis = self.client.get("/api/overview/kpis").json()
        self.assertGreater(kpis["summary"]["total_orders"], 90000)

        sql_ok = self.client.post("/api/sql/execute", json={"sql": "SELECT COUNT(*) AS n FROM dwd_order_fact", "limit": 5})
        self.assertEqual(sql_ok.status_code, 200)
        self.assertGreater(sql_ok.json()["rows"][0]["n"], 90000)

        sql_bad = self.client.post("/api/sql/execute", json={"sql": "DROP TABLE dwd_order_fact", "limit": 5})
        self.assertEqual(sql_bad.status_code, 400)

        ai = self.client.post("/api/ai/ask", json={"question": "当前整体延迟率和核心品类表现如何？"})
        self.assertEqual(ai.status_code, 200)
        self.assertIn("answer", ai.json())

        rep = self.client.post("/api/reports/generate")
        self.assertEqual(rep.status_code, 200)
        self.assertTrue(Path(rep.json()["html_path"]).exists())

    def test_websocket_telemetry_stream(self) -> None:
        with self.client.websocket_connect("/ws/telemetry") as ws:
            event = ws.receive_json()
            self.assertIn("order_id", event)
            self.assertIn("risk_prob", event)
            self.assertIn("top_action", event)
            self.assertIn("rolling_stats", event)


if __name__ == "__main__":
    unittest.main()
