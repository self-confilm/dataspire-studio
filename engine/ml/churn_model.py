"""Compatibility facade pointing to the v3 leakage-free training & calibrated SHAP risk service."""

from __future__ import annotations

from engine.ml.features import NUMERIC_FEATURES as FEATURE_COLUMNS
from engine.ml.training import (
    ARTIFACT_PATH as MODEL_ARTIFACT_PATH,
    META_PATH as MODEL_META_PATH,
    RiskModelService,
    train_and_select as train_risk_model,
)

__all__ = [
    "FEATURE_COLUMNS",
    "MODEL_ARTIFACT_PATH",
    "MODEL_META_PATH",
    "RiskModelService",
    "train_risk_model",
]
