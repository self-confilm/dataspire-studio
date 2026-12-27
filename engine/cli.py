"""Unified CLI entrypoint: python -m engine.cli {etl,train,report,serve,status}."""

from __future__ import annotations

import argparse
import json
import sys

from engine.config import DEFAULT_DB_PATH, PROTOCOL_VERSION, SCHEMA_VERSION
from engine.observability import configure_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dataspire", description="DataSpire Studio v3 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_etl = sub.add_parser("etl", help="Download Olist 9-table dataset and build ODS/DWD/DWS/ML warehouse")
    p_etl.add_argument("--force-download", action="store_true")

    sub.add_parser("train", help="Train v3 leakage-free multi-model suite + OOF Platt calibration + SHAP")
    sub.add_parser("report", help="Generate full v3 HTML & Markdown executive report")
    sub.add_parser("status", help="Print warehouse, ML model, and DeepSeek readiness JSON")

    p_srv = sub.add_parser("serve", help="Start FastAPI + WebSocket + Web SPA server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)
    p_srv.add_argument("--reload", action="store_true")

    args = parser.parse_args(argv)
    configure_logging()

    from engine.warehouse import Warehouse
    wh = Warehouse()

    if args.cmd == "etl":
        from engine.etl import run_full_etl
        res = run_full_etl(force_download=args.force_download)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "train":
        from engine.ml.training import train_and_select
        meta = train_and_select(wh)
        print(json.dumps({k: meta[k] for k in ("champion", "roc_auc", "pr_auc", "ece", "brier_score", "explainability_method")}, indent=2))
        return 0

    if args.cmd == "report":
        from engine.ml.training import RiskModelService
        from engine.reporting.report_builder import generate_executive_report
        res = generate_executive_report(wh, RiskModelService(wh))
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "status":
        from engine.ai.deepseek_agent import DeepSeekAnalyst
        from engine.ml.training import RiskModelService
        info = {
            "schema_version": SCHEMA_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "db_path": str(DEFAULT_DB_PATH),
            "db_exists": wh.exists(),
            "deepseek_live": DeepSeekAnalyst(wh).is_live_enabled(),
        }
        if wh.exists():
            info["orders"] = wh.query_scalar("SELECT COUNT(*) FROM dwd_order_fact")
            info["ml_features"] = wh.query_scalar("SELECT COUNT(*) FROM ml_order_features")
            m = RiskModelService(wh).get_metadata()
            info["ml_champion"] = m["champion"]
            info["ml_roc_auc"] = m["roc_auc"]
            info["ml_ece"] = m["ece"]
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("server.app:app", host=args.host, port=args.port, reload=args.reload)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
