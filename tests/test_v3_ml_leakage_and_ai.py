"""Tests for v3 zero-leakage invariants, SHAP explanations, NL2SQL self-healing, SSE streaming & CLI."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest

from fastapi.testclient import TestClient

from engine.ai.nl2sql import NL2SQLEngine
from engine.ai.tools_registry import DEEPSEEK_TOOLS_SPEC, dispatch_tool
from engine.warehouse import Warehouse
from server.app import app


class TestV3LeakageShapAndAI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.wh = Warehouse()
        cls.client = TestClient(app)

    def test_point_in_time_zero_leakage_and_geo_coverage(self) -> None:
        cov = self.wh.query_scalar(
            "SELECT AVG(CASE WHEN distance_km IS NOT NULL THEN 100.0 ELSE 0.0 END) FROM ml_order_features"
        )
        self.assertGreaterEqual(float(cov), 98.0, "Zip-code leading-zero normalization should keep geo coverage >=98%")

        # Every customer's earliest purchase timestamp must start at 0 prior orders
        # (and all non-tied first purchases must strictly equal 0 — zero future leakage)
        leaked_cust = self.wh.query_scalar(
            """
            WITH first_orders AS (
                SELECT customer_unique_id, MIN(purchase_ts) AS first_ts
                FROM ml_order_features GROUP BY customer_unique_id
            ),
            first_ts_agg AS (
                SELECT m.customer_unique_id, COUNT(*) AS same_ts_cnt,
                       MIN(m.customer_prior_orders) AS min_prior,
                       MAX(m.customer_prior_orders) AS max_prior
                FROM ml_order_features m
                JOIN first_orders f ON m.customer_unique_id = f.customer_unique_id AND m.purchase_ts = f.first_ts
                GROUP BY m.customer_unique_id
            )
            SELECT COUNT(*) FROM first_ts_agg
            WHERE min_prior > 0 OR (same_ts_cnt = 1 AND max_prior > 0)
            """
        )
        self.assertEqual(int(leaked_cust), 0, "Customer first purchase must never see future orders")

        # Earliest order for any seller cannot have prior review count > 0
        leaked_seller = self.wh.query_scalar(
            """
            WITH first_seller AS (
                SELECT seller_id, MIN(purchase_ts) AS first_ts
                FROM ml_order_features WHERE seller_id IS NOT NULL GROUP BY seller_id
            )
            SELECT COUNT(*) FROM ml_order_features m
            JOIN first_seller s ON m.seller_id = s.seller_id AND m.purchase_ts = s.first_ts
            WHERE m.seller_prior_orders_log > 0.0001
            """
        )
        self.assertEqual(int(leaked_seller), 0, "Seller earliest order must have zero prior reviewed orders")

    def test_local_shap_explain_endpoint(self) -> None:
        r = self.client.post(
            "/api/ml/explain",
            json={"order_id": "SHAP-1", "order_value": 520.0, "freight_value": 55.0, "estimated_days": 28.0, "is_same_state": 0},
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["calibrated_risk_prob"], 0.0)
        self.assertEqual(len(body["local_shap"]), 8)
        self.assertIn("shap", body["local_shap"][0]["method"])

    def test_nl2sql_self_healing_retry_loop(self) -> None:
        eng = NL2SQLEngine(self.wh)
        replies = iter([
            "```sql\nSELECT nonexistent_column FROM dws_state_logistics\n```",
            "```sql\nSELECT state, delay_rate_pct FROM dws_state_logistics ORDER BY delay_rate_pct DESC LIMIT 5\n```",
        ])
        res = eng.generate_and_execute("top delay states", llm_caller=lambda _: next(replies), max_retries=3)
        self.assertTrue(res["healed"])
        self.assertEqual(len(res["attempts"]), 2)
        self.assertEqual(res["attempts"][0]["status"], "error")
        self.assertEqual(res["attempts"][1]["status"], "ok")
        self.assertEqual(res["result"]["row_count"], 5)

    def test_deepseek_tools_and_ai_endpoints(self) -> None:
        self.assertEqual(len(DEEPSEEK_TOOLS_SPEC), 8)
        kpi = dispatch_tool(self.wh, "get_executive_kpi_snapshot", {})
        self.assertGreater(kpi["total_orders"], 90000)

        r_sql = self.client.post("/api/ai/text2sql", json={"question": "哪个品类营收最高"})
        self.assertEqual(r_sql.status_code, 200)
        self.assertGreater(r_sql.json()["result"]["row_count"], 0)

        r_stream = self.client.post("/api/ai/stream", json={"question": "经营大盘表现如何"})
        self.assertEqual(r_stream.status_code, 200)
        self.assertIn("text/event-stream", r_stream.headers.get("content-type", ""))
        self.assertIn("event: delta", r_stream.text)
        self.assertIn("event: done", r_stream.text)

        r_nar = self.client.post("/api/ai/report-narrative", json={})
        self.assertEqual(r_nar.status_code, 200)
        self.assertGreater(len(r_nar.json()["narrative_md"]), 100)

    def test_cli_status_command(self) -> None:
        proc = subprocess.run([sys.executable, "-m", "engine.cli", "status"], capture_output=True, text=True, check=True)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["db_exists"])
        self.assertEqual(payload["orders"], 99441)
        self.assertEqual(payload["ml_features"], 99441)


if __name__ == "__main__":
    unittest.main()
