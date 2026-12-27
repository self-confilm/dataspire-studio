"""Machine learning telemetry, real-time decision scoring, SHAP explain & DeepSeek AI endpoints."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from engine.ml.decision_engine import _frame_to_v3_features
from engine.protocol import DecisionResponse, LiveOrderFrame
from server.deps import get_services

router = APIRouter(prefix="/api", tags=["ML & DeepSeek AI"])


class DeepSeekAskRequest(BaseModel):
    question: str = Field(..., min_length=2)
    api_key: Optional[str] = Field(default=None, description="Optional session DeepSeek API key override")
    model: Optional[str] = Field(default=None, description="deepseek-chat or deepseek-reasoner")


class TextToSQLRequest(BaseModel):
    question: str = Field(..., min_length=2)
    api_key: Optional[str] = Field(default=None)
    model: Optional[str] = Field(default=None)
    max_retries: int = Field(default=3, ge=1, le=5)
    limit: int = Field(default=100, ge=1, le=500)


class ReportNarrativeRequest(BaseModel):
    api_key: Optional[str] = Field(default=None)


@router.get("/ml/model-info")
def get_model_info():
    return get_services().risk_service.get_metadata()


@router.post("/ml/explain")
def explain_order_risk(frame: LiveOrderFrame):
    svc = get_services()
    feats = _frame_to_v3_features(frame)
    prob = round(float(svc.risk_service.predict_proba_vector(feats)), 4)
    drivers = svc.risk_service.explain(feats, top_k=8)
    meta = svc.risk_service.get_metadata()
    return {
        "order_id": frame.order_id,
        "champion_model": meta["champion"],
        "explainability_method": meta.get("explainability_method"),
        "calibrated_risk_prob": prob,
        "local_shap": drivers,
    }


@router.post("/decision/evaluate", response_model=DecisionResponse)
def evaluate_live_order(frame: LiveOrderFrame):
    return get_services().decision_engine.evaluate(frame)


@router.post("/ai/ask")
def ask_deepseek_analyst(req: DeepSeekAskRequest):
    return get_services().deepseek.ask(
        question=req.question,
        api_key_override=req.api_key,
        model_override=req.model,
    )


@router.post("/ai/text2sql")
def run_text_to_sql(req: TextToSQLRequest):
    return get_services().deepseek.text_to_sql(
        question=req.question,
        api_key_override=req.api_key,
        model_override=req.model,
        max_retries=req.max_retries,
        limit=req.limit,
    )


@router.post("/ai/stream")
def stream_deepseek_analyst(req: DeepSeekAskRequest):
    svc = get_services()

    def _event_gen():
        for ev in svc.deepseek.stream_ask(
            question=req.question,
            api_key_override=req.api_key,
            model_override=req.model,
        ):
            yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'], ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/ai/report-narrative")
def generate_report_narrative(req: ReportNarrativeRequest):
    svc = get_services()
    kpi = svc.deepseek._dispatch_tool("get_executive_kpi_snapshot", {})
    causal = svc.cached("causal_v3", lambda: svc.deepseek._dispatch_tool("get_causal_findings", {}))
    elast = svc.cached("elasticity_v3_tool", lambda: svc.deepseek._dispatch_tool("get_price_elasticity", {}))
    return svc.deepseek.generate_executive_narrative(
        {"kpi": kpi, "causal": {"sla_breach_aipw_uplift": causal.get("aipw", causal.get("sla_breach_aipw_uplift", {})), "correios_crisis_did": causal.get("did", causal.get("correios_crisis_did", {}))}, "elasticity": elast},
        api_key_override=req.api_key,
    )
