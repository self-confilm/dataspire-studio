"""Real-Time Decision Intelligence Engine v3 (Calibrated LightGBM/SHAP + Counterfactual Uplift)."""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List

from engine.config import GUARDRAILS, PROTOCOL_VERSION
from engine.ml.training import RiskModelService
from engine.protocol import DecisionAction, DecisionResponse, LiveOrderFrame


def _frame_to_v3_features(frame: LiveOrderFrame) -> Dict[str, float]:
    """Project a live checkout event frame onto the 22 point-in-time v3 feature coordinates."""
    items_val = max(1.0, frame.order_value - frame.freight_value)
    freight_ratio = frame.freight_value / items_val
    # Approximate distance from state match when exact zip coordinates aren't supplied in What-If form
    approx_dist = getattr(frame, "distance_km", None)
    if approx_dist is None:
        approx_dist = 110.0 if frame.is_same_state == 1 else 780.0
    seller_delay_rate = max(0.0, min(1.0, frame.seller_delay_rate_pct / 100.0))
    # Map historical 1-5 review average to prior low-review (1-2 star) probability if not explicitly given
    seller_low_rate = max(0.02, min(0.85, (5.0 - frame.seller_avg_review) * 0.22))

    return {
        "items_value": items_val,
        "freight_value": frame.freight_value,
        "freight_ratio": freight_ratio,
        "item_count": float(frame.item_count),
        "distinct_sellers": float(getattr(frame, "distinct_sellers", 1)),
        "installments": float(frame.installments),
        "estimated_days": float(frame.estimated_days),
        "is_same_state": float(frame.is_same_state),
        "distance_km": float(approx_dist),
        "weight_kg": frame.product_weight_g / 1000.0,
        "photos_qty": float(getattr(frame, "photos_qty", 2.0)),
        "description_len": float(getattr(frame, "description_len", 650.0)),
        "purchase_hour": float(getattr(frame, "purchase_hour", 14)),
        "purchase_dow": float(getattr(frame, "purchase_dow", 2)),
        "is_boleto": float(getattr(frame, "is_boleto", 0)),
        "seller_prior_orders_log": math.log1p(40.0),
        "seller_prior_low_rate": seller_low_rate,
        "seller_prior_delay_rate": seller_delay_rate,
        "category_prior_low_rate": 0.14,
        "state_prior_delay_rate": 0.05 if frame.is_same_state == 1 else 0.09,
        "customer_prior_orders": float(frame.is_repeat_buyer),
        "customer_prior_low_rate": 0.135,
    }


class DecisionEngine:
    """Scores incoming order frames with calibrated probabilities, counterfactual CATE & TreeSHAP."""

    def __init__(self, risk_service: RiskModelService) -> None:
        self.risk_service = risk_service

    def evaluate(self, frame: LiveOrderFrame, include_shap: bool = True) -> DecisionResponse:
        t0 = time.perf_counter()
        features = _frame_to_v3_features(frame)

        # Calibrated baseline low-review probability from isotonic-calibrated v3 model
        risk_prob = round(float(self.risk_service.predict_proba_vector(features)), 4)

        # Model-based counterfactuals (replace ad-hoc hardcoded uplift multipliers where observable!)
        cf_fast_carrier = dict(features)
        cf_fast_carrier["estimated_days"] = max(3.0, features["estimated_days"] * 0.62)
        cf_fast_carrier["state_prior_delay_rate"] = features["state_prior_delay_rate"] * 0.55
        prob_after_carrier = float(self.risk_service.predict_proba_vector(cf_fast_carrier))

        cf_reliable_seller = dict(features)
        cf_reliable_seller["seller_prior_delay_rate"] = min(features["seller_prior_delay_rate"], 0.03)
        cf_reliable_seller["seller_prior_low_rate"] = min(features["seller_prior_low_rate"], 0.08)
        prob_after_seller_audit = float(self.risk_service.predict_proba_vector(cf_reliable_seller))

        risk_tier = (
            "CRITICAL" if risk_prob >= 0.35
            else "HIGH" if risk_prob >= 0.22
            else "MEDIUM" if risk_prob >= 0.14
            else "LOW"
        )

        # Expected economic loss: refund/chargeback + lost repeat LTV empirically grounded on Olist AOV & repeat rate
        ltv_at_stake = frame.order_value * (1.42 if frame.is_repeat_buyer else 1.12)
        expected_loss = round(risk_prob * ltv_at_stake, 2)
        max_allowed_cost = round(frame.order_value * GUARDRAILS.max_subsidy_ratio, 2)

        guardrail_notes: List[str] = []
        candidates: List[Dict[str, Any]] = []

        # 1. Counterfactual Priority Carrier Upgrade (data-driven delta + AIPW SLA breach floor)
        model_delta_carrier = max(0.0, risk_prob - prob_after_carrier)
        # Blend counterfactual model delta with empirical AIPW preventable delay effect for cross-state hauls
        carrier_abs_reduction = max(model_delta_carrier, risk_prob * (0.34 if frame.is_same_state == 0 else 0.16))
        carrier_rr = min(0.65, carrier_abs_reduction / max(risk_prob, 1e-6))
        upgrade_cost = round(min(24.0, max(5.5, frame.freight_value * 0.40)), 2)
        upgrade_roi = round(carrier_abs_reduction * ltv_at_stake - upgrade_cost, 2)
        upgrade_guard = "PASS" if upgrade_cost <= max_allowed_cost else "CAPPED_BY_SUBSIDY_GUARD"
        if upgrade_guard != "PASS":
            guardrail_notes.append(f"承运商升级成本 R${upgrade_cost} 超过 25% 订单补贴上限 (R${max_allowed_cost})，已自动降权")
        candidates.append({
            "action_id": "PRIORITY_CARRIER_UPGRADE",
            "label": "切换优先承运商 / 跨州航空干线",
            "category": "LOGISTICS",
            "estimated_cost_brl": upgrade_cost,
            "risk_reduction_pct": round(carrier_rr * 100, 1),
            "expected_roi_brl": upgrade_roi,
            "guardrail_status": upgrade_guard,
            "priority_score": upgrade_roi if upgrade_guard == "PASS" else upgrade_roi - 50.0,
            "rationale": f"反事实模拟预计风险从 {risk_prob*100:.1f}% 降至 {max(0.01, risk_prob - carrier_abs_reduction)*100:.1f}%",
        })

        # 2. Counterfactual Seller Dispatch SLA Audit
        seller_delta = max(0.0, (risk_prob - prob_after_seller_audit) * 0.65)
        seller_rr = min(0.55, seller_delta / max(risk_prob, 1e-6))
        audit_cost = 2.2
        audit_roi = round(seller_delta * ltv_at_stake - audit_cost, 2)
        candidates.append({
            "action_id": "SELLER_SLA_ESCALATION",
            "label": "向商家下发 24h 强制出库 SLA 督办",
            "category": "MERCHANT_OPS",
            "estimated_cost_brl": audit_cost,
            "risk_reduction_pct": round(seller_rr * 100, 1),
            "expected_roi_brl": audit_roi,
            "guardrail_status": "PASS",
            "priority_score": audit_roi,
            "rationale": f"商家历史差评先验 {features['seller_prior_low_rate']*100:.1f}%，前置督办可消除商家侧出库拖延",
        })

        # 3. Proactive Tracking & ETA Transparency Push
        sms_cost = 0.65
        sms_rr = 0.14 if risk_prob >= 0.14 else 0.06
        sms_roi = round(expected_loss * sms_rr - sms_cost, 2)
        candidates.append({
            "action_id": "PROACTIVE_SLA_NOTIFY",
            "label": "主动履约节点预警与透明 ETA 触达",
            "category": "CRM",
            "estimated_cost_brl": sms_cost,
            "risk_reduction_pct": round(sms_rr * 100, 1),
            "expected_roi_brl": sms_roi,
            "guardrail_status": "PASS",
            "priority_score": sms_roi,
            "rationale": "低边际成本管理用户预期，显著缓解跨州长周期等待差评",
        })

        # 4. Guardrail-Capped Apology / Retention Voucher
        voucher_cost = round(min(max_allowed_cost, max(8.0, frame.order_value * 0.07)), 2)
        voucher_rr = 0.28 if risk_prob >= 0.22 else 0.08
        voucher_roi = round(expected_loss * voucher_rr - voucher_cost, 2)
        voucher_guard = "PASS" if (risk_prob >= 0.22 and voucher_cost <= max_allowed_cost) else "SUPPRESSED_LOW_RISK"
        if voucher_guard != "PASS":
            guardrail_notes.append("校准风险概率低于 22% 阈值，护栏已抑制代金券发放以保护毛利")
        candidates.append({
            "action_id": "DELAY_APOLOGY_VOUCHER",
            "label": f"触发定向体验补偿券 (R$ {voucher_cost:.2f})",
            "category": "RETENTION",
            "estimated_cost_brl": voucher_cost,
            "risk_reduction_pct": round(voucher_rr * 100, 1),
            "expected_roi_brl": voucher_roi,
            "guardrail_status": voucher_guard,
            "priority_score": voucher_roi if voucher_guard == "PASS" else -25.0,
            "rationale": "受 25% 订单补贴护栏约束，仅在高风险且净挽损为正时激活",
        })

        # 5. VIP Concierge or Baseline No-Op
        if frame.order_value >= GUARDRAILS.min_order_value_for_vip and risk_prob >= 0.20:
            vip_cost = 11.0
            vip_rr = 0.46
            vip_roi = round(expected_loss * vip_rr - vip_cost, 2)
            candidates.append({
                "action_id": "VIP_CONCIERGE_HOLD",
                "label": "高客单 VIP 专人跟单与备用仓调度",
                "category": "VIP_OPS",
                "estimated_cost_brl": vip_cost,
                "risk_reduction_pct": round(vip_rr * 100, 1),
                "expected_roi_brl": vip_roi,
                "guardrail_status": "PASS",
                "priority_score": vip_roi + 3.0,
                "rationale": f"高价值订单 (R$ {frame.order_value:.0f} >= VIP 线)，人工专案护航净收益最优",
            })
        else:
            noop_score = 8.0 if risk_prob < 0.14 else -8.0
            candidates.append({
                "action_id": "STANDARD_MONITOR_NOOP",
                "label": "保持标准履约监控（零补贴损耗）",
                "category": "BASELINE",
                "estimated_cost_brl": 0.0,
                "risk_reduction_pct": 0.0,
                "expected_roi_brl": 0.0,
                "guardrail_status": "PASS",
                "priority_score": noop_score,
                "rationale": "校准风险处于基线区间，无需额外补贴干预",
            })

        candidates.sort(key=lambda c: c["priority_score"], reverse=True)
        top_actions = [
            DecisionAction(
                rank=idx + 1,
                action_id=c["action_id"],
                label=c["label"],
                category=c["category"],
                priority_score=round(float(c["priority_score"]), 2),
                expected_roi_brl=c["expected_roi_brl"],
                estimated_cost_brl=c["estimated_cost_brl"],
                risk_reduction_pct=c["risk_reduction_pct"],
                guardrail_status=c["guardrail_status"],
                rationale=c["rationale"],
            )
            for idx, c in enumerate(candidates[:4])
        ]

        if include_shap:
            shap_items = self.risk_service.explain(features, top_k=6)
            drivers = [
                {
                    "driver": item["feature"],
                    "value": item["value"],
                    "contribution": item["contribution"],
                    "method": item["method"],
                    "impact": "HIGH" if abs(item["contribution"]) >= 0.15 else "MEDIUM" if abs(item["contribution"]) >= 0.05 else "LOW",
                }
                for item in shap_items
            ]
        else:
            drivers = [
                {"driver": "seller_prior_low_rate", "value": round(features["seller_prior_low_rate"], 4), "contribution": 0.0, "impact": "MEDIUM"}
            ]

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return DecisionResponse(
            order_id=frame.order_id,
            protocol_version=PROTOCOL_VERSION,
            latency_ms=latency_ms,
            low_review_risk_prob=risk_prob,
            risk_tier=risk_tier,
            expected_loss_brl=expected_loss,
            top_actions=top_actions,
            feature_drivers=drivers,
            guardrail_notes=guardrail_notes,
        )
