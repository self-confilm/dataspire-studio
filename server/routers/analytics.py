"""Core statistical analytics, attribution, anomaly detection, A/B testing & v3 advanced endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Query

from engine.analytics.ab_testing import evaluate_ab_test
from engine.analytics.anomaly import detect_daily_anomalies
from engine.analytics.attribution import compute_gmv_attribution
from engine.analytics.basket import compute_category_associations
from engine.analytics.causal import compute_causal_diagnostics
from engine.analytics.cohort import compute_cohort_retention
from engine.analytics.elasticity import compute_price_elasticity
from engine.analytics.forecasting import run_forecast
from engine.analytics.funnel_sla import compute_funnel_and_sla
from engine.analytics.geo import compute_geo_logistics
from engine.analytics.rfm import compute_rfm_segmentation
from engine.protocol import ABTestRequest
from server.deps import get_services

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/rfm")
def get_rfm(clusters: int = Query(default=5, ge=3, le=8)):
    svc = get_services()
    return svc.cached(f"rfm_{clusters}", lambda: compute_rfm_segmentation(svc.warehouse, n_clusters=clusters))


@router.get("/cohort")
def get_cohort(max_months: int = Query(default=10, ge=3, le=15)):
    svc = get_services()
    return svc.cached(f"cohort_{max_months}", lambda: compute_cohort_retention(svc.warehouse, max_months=max_months))


@router.get("/funnel-sla")
def get_funnel_sla():
    svc = get_services()
    return svc.cached("funnel_sla", lambda: compute_funnel_and_sla(svc.warehouse))


@router.get("/anomalies")
def get_anomalies(
    metric: str = Query(default="gmv"),
    window: int = Query(default=21, ge=7, le=60),
    z_threshold: float = Query(default=2.8, ge=1.5, le=5.0),
):
    svc = get_services()
    return detect_daily_anomalies(svc.warehouse, metric=metric, window=window, z_threshold=z_threshold)


@router.get("/attribution")
def get_attribution(
    base_month: str = Query(default="2017-10"),
    target_month: str = Query(default="2017-11"),
):
    svc = get_services()
    return compute_gmv_attribution(svc.warehouse, base_month=base_month, target_month=target_month)


@router.post("/ab-test")
def run_ab_test(req: ABTestRequest):
    return evaluate_ab_test(req)


@router.get("/forecast")
def get_demand_forecast(
    metric: str = Query(default="gmv", pattern="^(gmv|order_count)$"),
    horizon: int = Query(default=28, ge=7, le=60),
    folds: int = Query(default=4, ge=2, le=6),
):
    svc = get_services()
    return svc.cached(f"fc_{metric}_{horizon}_{folds}", lambda: run_forecast(svc.warehouse, metric=metric, horizon=horizon, folds=folds))


@router.get("/basket")
def get_category_basket():
    svc = get_services()
    return svc.cached("basket_v3", lambda: compute_category_associations(svc.warehouse))


@router.get("/geo")
def get_geo_logistics(grid_deg: float = Query(default=1.0, ge=0.5, le=3.0)):
    svc = get_services()
    return svc.cached(f"geo_{grid_deg}", lambda: compute_geo_logistics(svc.warehouse, grid_deg=grid_deg))


@router.get("/elasticity")
def get_price_elasticity():
    svc = get_services()
    return svc.cached("elasticity_v3", lambda: compute_price_elasticity(svc.warehouse))


@router.get("/causal")
def get_causal_diagnostics():
    svc = get_services()
    return svc.cached("causal_v3", lambda: compute_causal_diagnostics(svc.warehouse))
