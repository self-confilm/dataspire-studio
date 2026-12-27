"""Centralized configuration, paths, schema constants, and business guardrails."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.yaml"
SQL_DIR = ROOT_DIR / "sql"
DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
WAREHOUSE_DIR = DATA_DIR / "warehouse"
MODELS_DIR = DATA_DIR / "models"
REPORTS_DIR = DATA_DIR / "reports"
WEB_DIR = ROOT_DIR / "web"

DEFAULT_DB_PATH = Path(os.environ.get("DATASPIRE_DB_PATH", str(WAREHOUSE_DIR / "dataspire.db")))
SCHEMA_VERSION = "3.0.0"
PROTOCOL_VERSION = "3.0"


def load_settings() -> dict:
    """Load optional YAML settings center with graceful fallback when PyYAML is absent."""
    if not SETTINGS_FILE.exists():
        return {}
    try:
        import yaml  # type: ignore
        return yaml.safe_load(SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


SETTINGS = load_settings()

# Official Olist Brazilian E-Commerce Public Dataset (GitHub raw mirror)
OLIST_BASE_URL = "https://raw.githubusercontent.com/olist/work-at-olist-data/master/datasets"
OLIST_FILES = {
    "ods_customers": "olist_customers_dataset.csv",
    "ods_sellers": "olist_sellers_dataset.csv",
    "ods_category_translation": "product_category_name_translation.csv",
    "ods_products": "olist_products_dataset.csv",
    "ods_orders": "olist_orders_dataset.csv",
    "ods_order_items": "olist_order_items_dataset.csv",
    "ods_order_payments": "olist_order_payments_dataset.csv",
    "ods_order_reviews": "olist_order_reviews_dataset.csv",
    "ods_geolocation": "olist_geolocation_dataset.csv",
}


@dataclass(frozen=True)
class GuardrailConfig:
    """Business guardrails for the Real-Time Decision Engine (analogous to UXGuard)."""

    max_subsidy_ratio: float = 0.25          # Never subsidize >25% of order value
    min_order_value_for_vip: float = 250.0   # VIP concierge threshold (BRL)
    high_delay_risk_threshold: float = 0.45  # Trigger proactive logistics intervention
    critical_risk_threshold: float = 0.70    # Escalate to priority carrier + voucher
    max_sql_rows: int = 1000                 # Sandbox row limit for SQL Workbench
    sql_timeout_ms: int = 5000               # Query timeout guard


GUARDRAILS = GuardrailConfig()


def ensure_directories() -> None:
    """Create all runtime data directories if absent."""
    for d in (DATA_DIR, RAW_DIR, WAREHOUSE_DIR, MODELS_DIR, REPORTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
