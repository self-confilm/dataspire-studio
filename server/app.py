"""DataSpire Studio v3 FastAPI Application Entrypoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from engine.config import WEB_DIR
from engine.observability import RequestObservabilityMiddleware, configure_logging
from server.routers import analytics, ml_ai, overview, sql_reports, stream

configure_logging()

app = FastAPI(
    title="DataSpire Studio v3 API",
    description="Leakage-Free ML Risk/SHAP, Causal Inference (AIPW/DID), Forecasting, SQL Warehouse & DeepSeek AI Analyst",
    version="3.0.0",
)

app.add_middleware(RequestObservabilityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(overview.router)
app.include_router(analytics.router)
app.include_router(ml_ai.router)
app.include_router(sql_reports.router)
app.include_router(stream.router)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_spa_index():
    index_file = WEB_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "DataSpire Studio v3 API is running. Web UI not found."}
