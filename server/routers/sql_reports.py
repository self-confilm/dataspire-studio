"""Interactive Read-Only SQL Workbench, Schema Explorer, and Report Export endpoints."""

from __future__ import annotations

from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from engine.protocol import SQLQueryRequest, SQLQueryResponse
from engine.reporting.report_builder import generate_executive_report
from engine.warehouse import SQLSandboxError
from server.deps import get_services

router = APIRouter(prefix="/api", tags=["SQL & Reports"])


@router.get("/sql/schema")
def get_warehouse_schema():
    svc = get_services()
    return {"objects": svc.warehouse.list_schema()}


@router.get("/sql/presets")
def get_sql_presets():
    svc = get_services()
    queries = svc.warehouse.load_curated_queries()
    return {
        "presets": [
            {"name": q.name, "description": q.description, "sql": q.sql}
            for q in queries.values()
        ]
    }


@router.post("/sql/execute", response_model=SQLQueryResponse)
def execute_sql(req: SQLQueryRequest):
    svc = get_services()
    try:
        return svc.warehouse.execute_sandbox_query(req.sql, limit=req.limit)
    except SQLSandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reports/generate")
def build_report():
    svc = get_services()
    return generate_executive_report(svc.warehouse, svc.risk_service)


@router.get("/reports/latest/html")
def download_html_report():
    svc = get_services()
    info = generate_executive_report(svc.warehouse, svc.risk_service)
    return FileResponse(
        path=Path(info["html_path"]),
        media_type="text/html; charset=utf-8",
        filename="DataSpire_Executive_Report.html",
    )
