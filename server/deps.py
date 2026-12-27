"""Shared service singletons & dependency container for FastAPI routers."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from engine.ai.deepseek_agent import DeepSeekAnalyst
from engine.config import DEFAULT_DB_PATH, ROOT_DIR
from engine.ml.churn_model import RiskModelService
from engine.ml.decision_engine import DecisionEngine
from engine.streaming.simulator import OrderStreamSimulator
from engine.warehouse import Warehouse


def _load_dotenv_if_present() -> None:
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


_load_dotenv_if_present()


class ServiceContainer:
    """Centralized runtime services with clean lifecycle & test override support."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.warehouse = Warehouse(db_path=db_path or DEFAULT_DB_PATH)
        self.risk_service = RiskModelService(self.warehouse)
        self.decision_engine = DecisionEngine(self.risk_service)
        self.simulator = OrderStreamSimulator(self.warehouse, self.decision_engine)
        self.deepseek = DeepSeekAnalyst(self.warehouse)
        self._cache: dict = {}

    def cached(self, key: str, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def clear_cache(self) -> None:
        self._cache.clear()


@lru_cache(maxsize=1)
def get_services() -> ServiceContainer:
    return ServiceContainer()
