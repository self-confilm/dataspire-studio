"""Warehouse schema, curated SQL library, and read-only SQL sandbox security tests."""

from __future__ import annotations

import unittest

from engine.warehouse import SQLSandboxError, Warehouse


class TestWarehouseAndSQL(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.wh = Warehouse()
        assert cls.wh.exists(), "Warehouse DB must exist before running tests (run python -m engine.etl)."

    def test_layered_schema_objects_exist(self) -> None:
        schema = self.wh.list_schema()
        names = {obj["name"] for obj in schema}
        expected = {
            "ods_orders", "ods_order_items", "ods_customers", "ods_products", "ods_sellers",
            "dwd_order_fact", "dwd_item_fact",
            "dws_daily_gmv", "dws_category_perf", "dws_seller_scorecard", "dws_state_logistics", "dws_customer_profile",
            "ml_order_features",
            "vw_monthly_kpi", "vw_fulfillment_funnel", "vw_payment_mix", "vw_review_delay_curve",
        }
        self.assertTrue(expected.issubset(names), f"Missing schema objects: {expected - names}")

    def test_all_15_curated_queries_execute_cleanly(self) -> None:
        presets = self.wh.load_curated_queries()
        self.assertEqual(len(presets), 15)
        for name, q in presets.items():
            res = self.wh.execute_sandbox_query(q.sql, limit=50)
            self.assertGreater(res["row_count"], 0, f"Curated query {name} returned 0 rows")
            self.assertGreater(len(res["columns"]), 0)

    def test_sql_sandbox_blocks_mutations_and_injection(self) -> None:
        dangerous_queries = [
            "DROP TABLE ods_orders",
            "DELETE FROM dwd_order_fact WHERE 1=1",
            "UPDATE dwd_order_fact SET payment_total = 0",
            "SELECT * FROM dwd_order_fact; DROP TABLE ods_orders",
            "PRAGMA user_version = 99",
            "INSERT INTO ods_sellers VALUES ('a','b','c','d')",
        ]
        for bad_sql in dangerous_queries:
            with self.assertRaises(SQLSandboxError, msg=f"Sandbox failed to block: {bad_sql}"):
                self.wh.execute_sandbox_query(bad_sql)

    def test_sql_sandbox_row_limit_truncation(self) -> None:
        res = self.wh.execute_sandbox_query("SELECT order_id FROM dwd_order_fact", limit=15)
        self.assertEqual(res["row_count"], 15)
        self.assertTrue(res["truncated"])


if __name__ == "__main__":
    unittest.main()
