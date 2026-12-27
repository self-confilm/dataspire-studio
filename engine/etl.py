"""End-to-End Olist Public Dataset Downloader, 3-Stage Warehouse ETL, and Data Quality Auditor."""

from __future__ import annotations

import csv
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

from engine.config import (
    DEFAULT_DB_PATH,
    OLIST_BASE_URL,
    OLIST_FILES,
    RAW_DIR,
    SCHEMA_VERSION,
    SQL_DIR,
    ensure_directories,
)
from engine.warehouse import Warehouse

logger = logging.getLogger("dataspire.etl")


OLIST_MIRRORS = [
    OLIST_BASE_URL,
    "https://cdn.jsdelivr.net/gh/olist/work-at-olist-data@master/datasets",
    "https://fastly.jsdelivr.net/gh/olist/work-at-olist-data@master/datasets",
]


def download_olist_dataset(raw_dir: Path = RAW_DIR, force: bool = False, timeout: int = 45) -> Dict[str, Path]:
    """Download all 9 authentic Olist CSVs with multi-mirror failover, retry & local cache."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": "DataSpireStudio/2.0 (Educational Analytics)"})
    downloaded: Dict[str, Path] = {}

    for table_name, filename in OLIST_FILES.items():
        target = raw_dir / filename
        if target.exists() and target.stat().st_size > 100 and not force:
            logger.info("Using cached %s (%.2f MB)", filename, target.stat().st_size / 1e6)
            downloaded[table_name] = target
            continue

        last_err: Optional[Exception] = None
        for attempt in range(1, 7):
            mirror = OLIST_MIRRORS[(attempt - 1) % len(OLIST_MIRRORS)]
            url = f"{mirror}/{filename}"
            try:
                logger.info("Downloading %s via %s (attempt %d/6)...", filename, mirror.split("/")[2], attempt)
                with session.get(url, stream=True, timeout=timeout) as resp:
                    resp.raise_for_status()
                    tmp_path = target.with_suffix(".tmp")
                    with open(tmp_path, "wb") as f:
                        for chunk in resp.iter_content(chunk_size=1 << 16):
                            if chunk:
                                f.write(chunk)
                    tmp_path.replace(target)
                logger.info("Downloaded %s -> %.2f MB", filename, target.stat().st_size / 1e6)
                downloaded[table_name] = target
                last_err = None
                break
            except Exception as exc:
                last_err = exc
                logger.warning("Download failed for %s (%s): %s", filename, mirror.split("/")[2], exc)
                time.sleep(min(1.5 * attempt, 6.0))

        if last_err is not None:
            raise RuntimeError(f"Failed to download {filename} across all mirrors: {last_err}") from last_err

    return downloaded


def _load_csv_to_sqlite(conn, table_name: str, csv_path: Path) -> int:
    """Stream CSV into SQLite ODS table with clean type coercion & deduplication."""
    if table_name == "ods_geolocation":
        # Geolocation has ~1M duplicate zip rows; aggregate to unique zip-code centroids
        seen: Dict[str, tuple] = {}
        with open(csv_path, "r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                zp = (row.get("geolocation_zip_code_prefix") or "").strip().zfill(5)
                if not zp.strip("0") or zp in seen:
                    continue
                try:
                    lat = float(row["geolocation_lat"])
                    lng = float(row["geolocation_lng"])
                except (ValueError, TypeError):
                    continue
                seen[zp] = (zp, lat, lng, row.get("geolocation_city", ""), row.get("geolocation_state", ""))
        conn.executemany(
            "INSERT OR IGNORE INTO ods_geolocation VALUES (?, ?, ?, ?, ?)",
            list(seen.values()),
        )
        return len(seen)

    df = pd.read_csv(csv_path, dtype=str, keep_default_na=True)
    # Numeric columns per table
    float_cols = {
        "ods_products": ["product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"],
        "ods_order_items": ["price", "freight_value"],
        "ods_order_payments": ["payment_value"],
    }
    int_cols = {
        "ods_products": ["product_name_lenght", "product_description_lenght", "product_photos_qty"],
        "ods_order_items": ["order_item_id"],
        "ods_order_payments": ["payment_sequential", "payment_installments"],
        "ods_order_reviews": ["review_score"],
    }
    # Data-quality fix: customer/seller CSVs drop leading zeros from zip prefixes ("9790") while the
    # geolocation CSV keeps them ("09790"). Normalize to 5 digits so geo joins do not silently fail.
    for zip_col in ("customer_zip_code_prefix", "seller_zip_code_prefix"):
        if zip_col in df.columns:
            df[zip_col] = df[zip_col].astype(str).str.strip().str.zfill(5)

    for col in float_cols.get(table_name, []):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in int_cols.get(table_name, []):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # Drop primary key duplicates cleanly if any
    pk_map = {
        "ods_customers": ["customer_id"],
        "ods_sellers": ["seller_id"],
        "ods_category_translation": ["product_category_name"],
        "ods_products": ["product_id"],
        "ods_orders": ["order_id"],
        "ods_order_items": ["order_id", "order_item_id"],
        "ods_order_payments": ["order_id", "payment_sequential"],
    }
    if table_name in pk_map:
        df = df.drop_duplicates(subset=pk_map[table_name], keep="first")

    df.to_sql(table_name, conn, if_exists="append", index=False, chunksize=5000)
    return len(df)


def run_data_quality_audit(wh: Warehouse) -> Dict[str, Any]:
    """Run automated warehouse quality assertions across ODS & DWD layers."""
    checks: List[Dict[str, Any]] = []

    total_orders = wh.query_scalar("SELECT COUNT(*) FROM dwd_order_fact") or 0
    total_items = wh.query_scalar("SELECT COUNT(*) FROM dwd_item_fact") or 0
    total_customers = wh.query_scalar("SELECT COUNT(*) FROM dws_customer_profile") or 0
    null_cust_orders = wh.query_scalar(
        "SELECT COUNT(*) FROM dwd_order_fact WHERE customer_unique_id IS NULL"
    ) or 0
    neg_payments = wh.query_scalar(
        "SELECT COUNT(*) FROM dwd_order_fact WHERE payment_total < 0"
    ) or 0
    delivered_with_date = wh.query_scalar(
        "SELECT COUNT(*) FROM dwd_order_fact WHERE order_status = 'delivered' AND delivery_days IS NOT NULL"
    ) or 0
    delivered_total = wh.query_scalar(
        "SELECT COUNT(*) FROM dwd_order_fact WHERE order_status = 'delivered'"
    ) or 1
    date_bounds = wh.query_records(
        "SELECT MIN(order_date) AS min_date, MAX(order_date) AS max_date FROM dwd_order_fact"
    )[0]

    checks.append({
        "check": "order_customer_fk_integrity",
        "passed": null_cust_orders == 0,
        "detail": f"{null_cust_orders} orphan orders without customer_unique_id",
    })
    checks.append({
        "check": "non_negative_payment_invariant",
        "passed": neg_payments == 0,
        "detail": f"{neg_payments} orders with negative payment_total",
    })
    delivery_completeness = round(delivered_with_date * 100.0 / max(delivered_total, 1), 2)
    checks.append({
        "check": "delivered_timestamp_completeness",
        "passed": delivery_completeness >= 99.0,
        "detail": f"{delivery_completeness}% delivered orders have valid delivery_days",
    })
    geo_cov = wh.query_scalar(
        "SELECT ROUND(AVG(CASE WHEN g.geolocation_zip_code_prefix IS NOT NULL THEN 100.0 ELSE 0 END), 2) "
        "FROM ods_customers c LEFT JOIN ods_geolocation g ON c.customer_zip_code_prefix = g.geolocation_zip_code_prefix"
    ) or 0.0
    checks.append({
        "check": "customer_geolocation_join_coverage",
        "passed": geo_cov >= 95.0,
        "detail": f"{geo_cov}% customers matched to a geolocation centroid (zip prefixes zero-padded)",
    })
    checks.append({
        "check": "minimum_scale_threshold",
        "passed": total_orders >= 50000 and total_items >= 50000,
        "detail": f"{total_orders:,} orders, {total_items:,} line items, {total_customers:,} unique customers",
    })

    passed_count = sum(1 for c in checks if c["passed"])
    quality_score = round(passed_count * 100.0 / len(checks), 1)
    return {
        "quality_score": quality_score,
        "total_orders": total_orders,
        "total_items": total_items,
        "total_customers": total_customers,
        "date_range": date_bounds,
        "checks": checks,
    }


def run_full_etl(
    db_path: Path = DEFAULT_DB_PATH,
    raw_dir: Path = RAW_DIR,
    force_download: bool = False,
) -> Dict[str, Any]:
    """Execute full 3-stage ETL: Download -> ODS Load -> DWD/DWS Materialize -> Views -> Audit."""
    ensure_directories()
    t0 = time.perf_counter()
    started_at = datetime.now(timezone.utc).isoformat()
    run_id = f"etl-{uuid.uuid4().hex[:10]}"

    csv_map = download_olist_dataset(raw_dir=raw_dir, force=force_download)
    wh = Warehouse(db_path=db_path)

    logger.info("Stage 1/4: Creating ODS schema...")
    wh.execute_script_file(SQL_DIR / "01_ods_schema.sql")

    logger.info("Stage 2/4: Loading 9 Olist CSVs into ODS...")
    row_counts: Dict[str, int] = {}
    with wh.connect(readonly=False) as conn:
        for table_name, csv_path in csv_map.items():
            cnt = _load_csv_to_sqlite(conn, table_name, csv_path)
            row_counts[table_name] = cnt
            logger.info("  Loaded %-26s : %9d rows", table_name, cnt)
        conn.commit()

    logger.info("Stage 3/4: Materializing DWD & DWS marts...")
    wh.execute_script_file(SQL_DIR / "02_dwd_dws_schema.sql")

    logger.info("Stage 4/4: Creating ADS semantic views & running quality audit...")
    wh.execute_script_file(SQL_DIR / "03_semantic_views.sql")
    audit = run_data_quality_audit(wh)

    logger.info("Stage 5/5: Materializing point-in-time ML feature table...")
    from engine.ml.features import materialize_feature_table
    feat_rows, feat_coverage = materialize_feature_table(wh)
    audit["feature_table_rows"] = feat_rows
    audit["feature_coverage_pct"] = feat_coverage

    finished_at = datetime.now(timezone.utc).isoformat()
    elapsed_sec = round(time.perf_counter() - t0, 2)
    audit["ods_row_counts"] = row_counts
    audit["elapsed_sec"] = elapsed_sec

    with wh.connect(readonly=False) as conn:
        conn.execute(
            "INSERT INTO meta_etl_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                started_at,
                finished_at,
                SCHEMA_VERSION,
                "OLIST_PUBLIC_GITHUB",
                audit["total_orders"],
                audit["total_items"],
                audit["total_customers"],
                audit["quality_score"],
                json.dumps(audit, ensure_ascii=False),
            ),
        )
        conn.commit()

    logger.info(
        "ETL complete in %.2fs | Orders=%d | Items=%d | Customers=%d | Quality=%.1f%%",
        elapsed_sec,
        audit["total_orders"],
        audit["total_items"],
        audit["total_customers"],
        audit["quality_score"],
    )
    return {"run_id": run_id, **audit}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    summary = run_full_etl()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
