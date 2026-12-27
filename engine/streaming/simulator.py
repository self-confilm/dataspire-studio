"""Real-Time Order Stream Replay Simulator (Feeds Live Decision HUD over WebSocket)."""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any, Deque, Dict, List

from engine.ml.decision_engine import DecisionEngine
from engine.protocol import LiveOrderFrame
from engine.warehouse import Warehouse


class OrderStreamSimulator:
    """Replays real Olist orders as live streaming telemetry with rolling KPIs & AI decisions."""

    def __init__(self, wh: Warehouse, decision_engine: DecisionEngine) -> None:
        self.wh = wh
        self.decision_engine = decision_engine
        self._buffer: List[Dict[str, Any]] = []
        self._cursor: int = 0
        self.playing: bool = True
        self.speed: float = 1.5  # events per second
        self._rolling_window: Deque[Dict[str, Any]] = deque(maxlen=60)
        self.total_emitted: int = 0
        self.total_gmv: float = 0.0
        self.high_risk_count: int = 0
        self.saved_loss_brl: float = 0.0

    def _ensure_buffer(self) -> None:
        if self._buffer:
            return
        self._buffer = self.wh.query_records(
            """
            SELECT
                f.order_id,
                f.order_purchase_timestamp,
                f.payment_total AS order_value,
                f.freight_total AS freight_value,
                f.item_count,
                f.max_installments AS installments,
                COALESCE(f.estimated_days, 18.0) AS estimated_days,
                f.is_same_state,
                COALESCE(f.customer_state, 'SP') AS customer_state,
                COALESCE(f.primary_seller_state, 'SP') AS seller_state,
                COALESCE(f.primary_category, 'other') AS category,
                COALESCE(s.delay_rate_pct, 8.0) AS seller_delay_rate_pct,
                COALESCE(s.avg_review_score, 4.1) AS seller_avg_review,
                COALESCE(f.primary_product_weight_g, 1000.0) AS product_weight_g,
                COALESCE(cp.is_repeat_buyer, 0) AS is_repeat_buyer,
                f.review_score AS actual_review_score,
                f.is_delayed AS actual_is_delayed
            FROM dwd_order_fact f
            LEFT JOIN dws_seller_scorecard s ON f.primary_seller_id = s.seller_id
            LEFT JOIN dws_customer_profile cp ON f.customer_unique_id = cp.customer_unique_id
            WHERE f.order_status = 'delivered' AND f.payment_total > 0
            ORDER BY f.order_purchase_timestamp DESC
            LIMIT 1500
            """
        )

    def reset(self) -> None:
        self._cursor = 0
        self._rolling_window.clear()
        self.total_emitted = 0
        self.total_gmv = 0.0
        self.high_risk_count = 0
        self.saved_loss_brl = 0.0

    def next_event(self) -> Dict[str, Any]:
        """Produce the next enriched order telemetry frame + real-time AI Top-K recommendation."""
        self._ensure_buffer()
        if not self._buffer:
            return {"status": "empty"}

        raw = self._buffer[self._cursor % len(self._buffer)]
        self._cursor += 1

        frame = LiveOrderFrame(
            order_id=str(raw["order_id"])[:12],
            order_value=max(1.0, float(raw["order_value"])),
            freight_value=max(0.0, float(raw["freight_value"])),
            item_count=max(1, int(raw["item_count"])),
            installments=max(1, min(24, int(raw["installments"] or 1))),
            estimated_days=max(1.0, min(90.0, float(raw["estimated_days"] or 18.0))),
            is_same_state=int(raw["is_same_state"] or 0),
            customer_state=str(raw["customer_state"]),
            seller_state=str(raw["seller_state"]),
            category=str(raw["category"]),
            seller_delay_rate_pct=float(raw["seller_delay_rate_pct"] or 8.0),
            seller_avg_review=max(1.0, min(5.0, float(raw["seller_avg_review"] or 4.1))),
            product_weight_g=max(0.0, float(raw["product_weight_g"] or 1000.0)),
            is_repeat_buyer=int(raw["is_repeat_buyer"] or 0),
        )
        decision = self.decision_engine.evaluate(frame, include_shap=False)

        self.total_emitted += 1
        self.total_gmv += frame.order_value
        if decision.risk_tier in ("HIGH", "CRITICAL"):
            self.high_risk_count += 1
        top1 = decision.top_actions[0] if decision.top_actions else None
        if top1 and top1.expected_roi_brl > 0:
            self.saved_loss_brl += top1.expected_roi_brl

        event = {
            "seq": self.total_emitted,
            "order_id": frame.order_id,
            "timestamp": raw["order_purchase_timestamp"],
            "category": frame.category,
            "route": f"{frame.seller_state} → {frame.customer_state}",
            "order_value": round(frame.order_value, 2),
            "freight_value": round(frame.freight_value, 2),
            "risk_prob": decision.low_review_risk_prob,
            "risk_tier": decision.risk_tier,
            "expected_loss_brl": decision.expected_loss_brl,
            "latency_ms": decision.latency_ms,
            "top_action": top1.model_dump() if hasattr(top1, "model_dump") else top1.dict() if top1 else None,
            "actual_review_score": raw["actual_review_score"],
            "actual_is_delayed": raw["actual_is_delayed"],
            "rolling_stats": {
                "total_emitted": self.total_emitted,
                "total_gmv_brl": round(self.total_gmv, 2),
                "high_risk_rate_pct": round(self.high_risk_count * 100.0 / max(self.total_emitted, 1), 2),
                "cumulative_expected_roi_brl": round(self.saved_loss_brl, 2),
                "playing": self.playing,
                "speed": self.speed,
            },
        }
        self._rolling_window.append(event)
        return event

    async def sleep_interval(self) -> None:
        delay = max(0.15, 1.0 / max(self.speed, 0.2))
        await asyncio.sleep(delay)
