"""Typed protocol & API contract models (Pydantic v1/v2 compatible)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SQLQueryRequest(BaseModel):
    sql: str = Field(..., min_length=1, description="Read-only SELECT/WITH SQL statement")
    limit: int = Field(default=200, ge=1, le=1000)


class SQLQueryResponse(BaseModel):
    columns: List[str]
    rows: List[Dict[str, Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float
    query_hash: str


class ABTestRequest(BaseModel):
    control_visitors: int = Field(..., ge=10)
    control_conversions: int = Field(..., ge=0)
    variant_visitors: int = Field(..., ge=10)
    variant_conversions: int = Field(..., ge=0)
    control_avg_order_value: float = Field(default=155.0, gt=0)
    variant_avg_order_value: float = Field(default=162.0, gt=0)
    alpha: float = Field(default=0.05, gt=0.001, lt=0.5)
    subsidy_cost_per_order: float = Field(default=0.0, ge=0.0)


class LiveOrderFrame(BaseModel):
    """Real-time order event frame fed into the Decision Intelligence Engine."""

    order_id: str = Field(default="LIVE-SIM-001")
    order_value: float = Field(..., gt=0, description="Total payment value (BRL)")
    freight_value: float = Field(..., ge=0, description="Freight cost (BRL)")
    item_count: int = Field(default=1, ge=1, le=50)
    installments: int = Field(default=1, ge=1, le=24)
    estimated_days: float = Field(default=18.0, ge=1.0, le=90.0)
    is_same_state: int = Field(default=0, ge=0, le=1)
    customer_state: str = Field(default="SP")
    seller_state: str = Field(default="SP")
    category: str = Field(default="bed_bath_table")
    seller_delay_rate_pct: float = Field(default=8.0, ge=0.0, le=100.0)
    seller_avg_review: float = Field(default=4.1, ge=1.0, le=5.0)
    product_weight_g: float = Field(default=1200.0, ge=0.0)
    is_repeat_buyer: int = Field(default=0, ge=0, le=1)


class DecisionAction(BaseModel):
    rank: int
    action_id: str
    label: str
    category: str
    priority_score: float
    expected_roi_brl: float
    estimated_cost_brl: float
    risk_reduction_pct: float
    guardrail_status: str
    rationale: str


class DecisionResponse(BaseModel):
    order_id: str
    protocol_version: str
    latency_ms: float
    low_review_risk_prob: float
    risk_tier: str
    expected_loss_brl: float
    top_actions: List[DecisionAction]
    feature_drivers: List[Dict[str, Any]]
    guardrail_notes: List[str]


class StreamControlRequest(BaseModel):
    action: str = Field(..., description="play | pause | set_speed | reset")
    speed: Optional[float] = Field(default=None, ge=0.2, le=10.0)
