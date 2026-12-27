"""SQLite Warehouse Manager, Safe Read-Only SQL Sandbox, and Curated Query Registry."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pandas as pd

from engine.config import DEFAULT_DB_PATH, GUARDRAILS, SQL_DIR

# Strictly disallow mutating/dangerous SQL keywords in user-supplied sandbox queries
_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|TRIGGER|EXEC)\b",
    re.IGNORECASE,
)


@dataclass
class CuratedQuery:
    name: str
    description: str
    sql: str


class SQLSandboxError(ValueError):
    """Raised when a user query violates read-only sandbox rules."""


class Warehouse:
    """Thread-safe SQLite WAL warehouse wrapper with query sandboxing & metadata."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH

    def exists(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    @contextmanager
    def connect(self, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        if readonly:
            uri = f"file:{self.db_path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=10.0, check_same_thread=False)
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA temp_store = MEMORY;")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def execute_script_file(self, sql_file: Path) -> None:
        script = sql_file.read_text(encoding="utf-8")
        with self.connect(readonly=False) as conn:
            conn.executescript(script)
            conn.commit()

    def query_df(self, sql: str, params: Tuple[Any, ...] = ()) -> pd.DataFrame:
        with self.connect(readonly=True) as conn:
            return pd.read_sql_query(sql, conn, params=params)

    def query_records(self, sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
        with self.connect(readonly=True) as conn:
            cur = conn.execute(sql, params)
            cols = [d[0] for d in cur.description] if cur.description else []
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def query_scalar(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        with self.connect(readonly=True) as conn:
            row = conn.execute(sql, params).fetchone()
            return row[0] if row else None

    @staticmethod
    def validate_readonly_sql(sql: str) -> str:
        cleaned = sql.strip()
        # Strip leading comments
        lines = [ln for ln in cleaned.splitlines() if not ln.strip().startswith("--")]
        body = "\n".join(lines).strip().rstrip(";").strip()
        if not body:
            raise SQLSandboxError("SQL query cannot be empty.")
        # Block multi-statement execution
        if ";" in body:
            raise SQLSandboxError("Multi-statement SQL is blocked in sandbox mode.")
        first_token = body.split(None, 1)[0].upper()
        if first_token not in ("SELECT", "WITH", "EXPLAIN"):
            raise SQLSandboxError(f"Only read-only SELECT/WITH queries are allowed (got '{first_token}').")
        match = _FORBIDDEN_SQL_PATTERN.search(body)
        if match:
            raise SQLSandboxError(f"Forbidden SQL keyword detected in sandbox: {match.group(1).upper()}")
        return body

    def execute_sandbox_query(self, sql: str, limit: int = 200) -> Dict[str, Any]:
        """Execute a validated read-only SQL query with row limit and timing."""
        safe_sql = self.validate_readonly_sql(sql)
        effective_limit = min(max(1, int(limit)), GUARDRAILS.max_sql_rows)
        wrapped_sql = f"SELECT * FROM ({safe_sql}) AS _sandbox_subq LIMIT {effective_limit + 1}"
        if safe_sql.upper().startswith("EXPLAIN"):
            wrapped_sql = safe_sql

        t0 = time.perf_counter()
        with self.connect(readonly=True) as conn:
            # Enforce query timeout via progress handler
            deadline = t0 + GUARDRAILS.sql_timeout_ms / 1000.0

            def _progress() -> int:
                return 1 if time.perf_counter() > deadline else 0

            conn.set_progress_handler(_progress, 10000)
            try:
                cur = conn.execute(wrapped_sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                raw_rows = cur.fetchall()
            except sqlite3.OperationalError as exc:
                if "interrupted" in str(exc).lower():
                    raise SQLSandboxError(f"Query exceeded {GUARDRAILS.sql_timeout_ms}ms timeout.") from exc
                raise SQLSandboxError(f"SQL execution error: {exc}") from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        truncated = len(raw_rows) > effective_limit
        rows = [dict(zip(cols, r)) for r in raw_rows[:effective_limit]]
        q_hash = hashlib.sha256(safe_sql.encode("utf-8")).hexdigest()[:12]
        return {
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "elapsed_ms": elapsed_ms,
            "query_hash": q_hash,
        }

    def list_schema(self) -> List[Dict[str, Any]]:
        """Inspect all tables and views with column definitions and row counts."""
        objects = self.query_records(
            "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        )
        schema_info = []
        with self.connect(readonly=True) as conn:
            for obj in objects:
                name = obj["name"]
                cols = [
                    {"name": r["name"], "type": r["type"] or "TEXT"}
                    for r in conn.execute(f"PRAGMA table_info('{name}')").fetchall()
                ]
                try:
                    cnt = conn.execute(f"SELECT COUNT(*) FROM '{name}'").fetchone()[0]
                except Exception:
                    cnt = None
                layer = (
                    "ODS" if name.startswith("ods_")
                    else "DWD" if name.startswith("dwd_")
                    else "DWS" if name.startswith("dws_")
                    else "ADS" if name.startswith("vw_")
                    else "META"
                )
                schema_info.append({
                    "name": name,
                    "type": obj["type"],
                    "layer": layer,
                    "row_count": cnt,
                    "columns": cols,
                })
        return schema_info

    @staticmethod
    def load_curated_queries(sql_path: Optional[Path] = None) -> Dict[str, CuratedQuery]:
        """Parse `-- @name:` / `-- @desc:` tagged queries from SQL library."""
        path = sql_path or (SQL_DIR / "04_analytical_queries.sql")
        text = path.read_text(encoding="utf-8")
        queries: Dict[str, CuratedQuery] = {}
        current_name: Optional[str] = None
        current_desc = ""
        buf: List[str] = []

        def _flush() -> None:
            if current_name:
                sql_text = "\n".join(buf).strip().rstrip(";").strip()
                if sql_text:
                    queries[current_name] = CuratedQuery(
                        name=current_name,
                        description=current_desc.strip(),
                        sql=sql_text,
                    )

        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("-- @name:"):
                _flush()
                current_name = stripped.split(":", 1)[1].strip()
                current_desc = ""
                buf = []
            elif stripped.startswith("-- @desc:") and current_name:
                current_desc = stripped.split(":", 1)[1].strip()
            elif current_name:
                buf.append(line)
        _flush()
        return queries
