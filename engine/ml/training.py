"""Leakage-free risk model training: temporal split, multi-model comparison, isotonic calibration,
and explainability (TreeSHAP when available, permutation importance otherwise)."""

from __future__ import annotations

import json
import logging
import pickle
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from engine.config import MODELS_DIR, ensure_directories
from engine.ml.features import NUMERIC_FEATURES, load_feature_table
from engine.warehouse import Warehouse

logger = logging.getLogger("dataspire.training")

try:  # Optional high-performance learners / explainers
    import lightgbm as lgb  # type: ignore
except Exception:  # pragma: no cover
    lgb = None
try:
    import shap  # type: ignore
except Exception:  # pragma: no cover
    shap = None

ARTIFACT_PATH = MODELS_DIR / "risk_model_v3.pkl"
META_PATH = MODELS_DIR / "risk_model_v3.meta.json"

SPLITS = {
    "train": ("2017-01-01", "2018-01-01"),
    "calibration": ("2018-01-01", "2018-04-01"),
    "test": ("2018-04-01", "2018-09-01"),
}


def expected_calibration_error(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0.0, 1.0, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    ece = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            ece += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(ece)


def reliability_curve(y: np.ndarray, p: np.ndarray, bins: int = 10) -> List[Dict[str, float]]:
    order = np.argsort(p)
    chunks = np.array_split(order, bins)
    out = []
    for i, c in enumerate(chunks):
        if len(c) == 0:
            continue
        out.append({
            "bin": i + 1,
            "count": int(len(c)),
            "mean_pred_pct": round(float(p[c].mean()) * 100, 2),
            "observed_pct": round(float(y[c].mean()) * 100, 2),
        })
    return out


def evaluate(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    base = float(y.mean())
    top = np.argsort(-p)[: max(1, len(p) // 10)]
    return {
        "roc_auc": round(float(roc_auc_score(y, p)), 4),
        "pr_auc": round(float(average_precision_score(y, p)), 4),
        "brier": round(float(brier_score_loss(y, p)), 4),
        "log_loss": round(float(log_loss(y, np.clip(p, 1e-6, 1 - 1e-6))), 4),
        "ece": round(expected_calibration_error(y, p), 4),
        "top_decile_lift": round(float(y[top].mean()) / max(base, 1e-9), 3),
        "base_rate_pct": round(base * 100, 2),
    }


class PlattCalibrator:
    """Log-odds (Platt) probability calibrator fitted on out-of-fold probabilities."""

    def __init__(self) -> None:
        self._lr = LogisticRegression(C=1.0, max_iter=500)

    def fit(self, probs: np.ndarray, y: np.ndarray) -> "PlattCalibrator":
        p = np.clip(probs, 1e-6, 1 - 1e-6)
        logits = np.log(p / (1.0 - p)).reshape(-1, 1)
        self._lr.fit(logits, y)
        return self

    def predict(self, probs: np.ndarray) -> np.ndarray:
        p = np.clip(probs, 1e-6, 1 - 1e-6)
        logits = np.log(p / (1.0 - p)).reshape(-1, 1)
        return self._lr.predict_proba(logits)[:, 1]


def _candidate_models() -> Dict[str, Any]:
    models: Dict[str, Any] = {
        "logistic_regression": Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
            ("clf", LogisticRegression(C=0.25, max_iter=3000)),
        ]),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            max_iter=250, learning_rate=0.03, max_depth=4, max_leaf_nodes=15,
            min_samples_leaf=120, l2_regularization=10.0, random_state=42,
        ),
    }
    if lgb is not None:
        models["lightgbm"] = lgb.LGBMClassifier(
            n_estimators=300, learning_rate=0.025, max_depth=4, num_leaves=15,
            min_child_samples=120, subsample=0.8, subsample_freq=1,
            colsample_bytree=0.7, reg_alpha=5.0, reg_lambda=10.0,
            random_state=42, verbose=-1,
        )
    return models


def _fit_oof_calibrator(name: str, X_tr: pd.DataFrame, y_tr: np.ndarray) -> PlattCalibrator:
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    oof = np.zeros(len(y_tr), dtype=float)
    for tr_i, va_i in skf.split(X_tr, y_tr):
        m = _candidate_models()[name]
        m.fit(X_tr.iloc[tr_i], y_tr[tr_i])
        oof[va_i] = m.predict_proba(X_tr.iloc[va_i])[:, 1]
    return PlattCalibrator().fit(oof, y_tr)


def _split(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    labeled = df[df["target_low_review"].notna()]
    return {
        name: labeled[(labeled["purchase_ts"] >= lo) & (labeled["purchase_ts"] < hi)]
        for name, (lo, hi) in SPLITS.items()
    }


def _explain_global(
    name: str, model: Any, X: pd.DataFrame, y: np.ndarray, bg: pd.DataFrame
) -> Tuple[str, List[Dict[str, float]]]:
    sample = X.sample(n=min(3000, len(X)), random_state=7)
    if shap is not None:
        try:
            if name in ("lightgbm", "hist_gradient_boosting"):
                sv = shap.TreeExplainer(model).shap_values(sample)
                sv = sv[1] if isinstance(sv, list) else sv
                vals = np.abs(np.asarray(sv)).mean(axis=0)
                imp = [{"feature": f, "importance": round(float(v), 5)} for f, v in zip(X.columns, vals)]
                return "mean_abs_tree_shap_logit", sorted(imp, key=lambda d: -d["importance"])
            if name == "logistic_regression":
                x_s = model[:-1].transform(sample)
                bg_s = model[:-1].transform(bg)
                sv = shap.LinearExplainer(model.named_steps["clf"], bg_s).shap_values(x_s)
                vals = np.abs(np.asarray(sv)).mean(axis=0)
                imp = [{"feature": f, "importance": round(float(v), 5)} for f, v in zip(X.columns, vals)]
                return "mean_abs_linear_shap_logit", sorted(imp, key=lambda d: -d["importance"])
        except Exception as exc:  # pragma: no cover
            logger.warning("SHAP failed (%s), falling back to permutation importance", exc)
    ys = y[X.index.get_indexer(sample.index)]
    res = permutation_importance(model, sample, ys, scoring="average_precision", n_repeats=4, random_state=7)
    imp = [{"feature": f, "importance": round(float(v), 5)} for f, v in zip(X.columns, res.importances_mean)]
    return "permutation_importance_pr_auc", sorted(imp, key=lambda d: -d["importance"])


def train_and_select(wh: Warehouse, artifact_path: Path = ARTIFACT_PATH, meta_path: Path = META_PATH) -> Dict[str, Any]:
    ensure_directories()
    t0 = time.perf_counter()
    df = load_feature_table(wh)
    parts = _split(df)
    X = {k: v[NUMERIC_FEATURES].astype(float) for k, v in parts.items()}
    y = {k: v["target_low_review"].to_numpy(dtype=int) for k, v in parts.items()}
    for k in parts:
        if len(parts[k]) < 500:
            raise RuntimeError(f"Split '{k}' too small ({len(parts[k])} rows)")

    comparison: List[Dict[str, Any]] = []
    fitted: Dict[str, Tuple[Any, PlattCalibrator]] = {}
    for name, model in _candidate_models().items():
        ts = time.perf_counter()
        cal = _fit_oof_calibrator(name, X["train"], y["train"])
        model.fit(X["train"], y["train"])
        p_val = cal.predict(model.predict_proba(X["calibration"])[:, 1])
        p_test_raw = model.predict_proba(X["test"])[:, 1]
        p_test = cal.predict(p_test_raw)
        fitted[name] = (model, cal)
        comparison.append({
            "model": name,
            "fit_sec": round(time.perf_counter() - ts, 2),
            "calibration_pr_auc": round(float(average_precision_score(y["calibration"], p_val)), 4),
            "test_raw": evaluate(y["test"], p_test_raw),
            "test_calibrated": evaluate(y["test"], p_test),
        })
        logger.info("%s: val PR-AUC=%.4f | test AUC=%.4f ECE=%.4f", name, comparison[-1]["calibration_pr_auc"], comparison[-1]["test_calibrated"]["roc_auc"], comparison[-1]["test_calibrated"]["ece"])

    # Champion chosen on the temporal validation window ONLY; test window stays untouched.
    champion = max(comparison, key=lambda c: c["calibration_pr_auc"])["model"]
    model, cal = fitted[champion]
    p_test = cal.predict(model.predict_proba(X["test"])[:, 1])
    bg = X["train"].sample(n=min(256, len(X["train"])), random_state=42)
    method, importances = _explain_global(champion, model, X["test"], y["test"], bg)

    medians = X["train"].median().to_dict()
    with open(artifact_path, "wb") as f:
        pickle.dump({
            "model": model,
            "calibrator": cal,
            "champion": champion,
            "feature_columns": NUMERIC_FEATURES,
            "train_medians": medians,
            "shap_background": bg,
        }, f)

    champ_row = next(c for c in comparison if c["model"] == champion)
    meta = {
        "model_version": f"risk_{champion}_v3",
        "champion": champion,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "selection_rule": "max PR-AUC on calibration window (2018-01..03); test window untouched",
        "splits": {k: {"range": list(SPLITS[k]), "rows": int(len(parts[k])), "positive_rate_pct": round(float(y[k].mean()) * 100, 2)} for k in parts},
        "feature_columns": NUMERIC_FEATURES,
        "leakage_controls": [
            "Seller/category/state/customer rates use only reviews created strictly before purchase_ts",
            "Customer history counts only earlier purchases",
            "Global smoothing priors estimated on the training window",
            "Temporal train / calibration / test split (no random shuffling across time)",
        ],
        "roc_auc": champ_row["test_calibrated"]["roc_auc"],
        "pr_auc": champ_row["test_calibrated"]["pr_auc"],
        "brier_score": champ_row["test_calibrated"]["brier"],
        "ece": champ_row["test_calibrated"]["ece"],
        "top_decile_lift": champ_row["test_calibrated"]["top_decile_lift"],
        "positive_base_rate_pct": champ_row["test_calibrated"]["base_rate_pct"],
        "model_comparison": comparison,
        "explainability_method": method,
        "feature_importances": importances,
        "reliability_curve": reliability_curve(y["test"], p_test),
        "lightgbm_available": lgb is not None,
        "shap_available": shap is not None,
        "training_sec": round(time.perf_counter() - t0, 2),
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return meta


class RiskModelService:
    """Loads the calibrated champion model; provides probability + local explanations."""

    def __init__(self, wh: Warehouse, artifact_path: Path = ARTIFACT_PATH, meta_path: Path = META_PATH) -> None:
        self.wh = wh
        self.artifact_path = artifact_path
        self.meta_path = meta_path
        self._bundle: Optional[Dict[str, Any]] = None
        self._meta: Optional[Dict[str, Any]] = None
        self._explainer = None

    def ensure_loaded(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if self._bundle is not None and self._meta is not None:
            return self._bundle, self._meta
        if not self.artifact_path.exists() or not self.meta_path.exists():
            train_and_select(self.wh, self.artifact_path, self.meta_path)
        with open(self.artifact_path, "rb") as f:
            self._bundle = pickle.load(f)
        self._meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        return self._bundle, self._meta

    def get_metadata(self) -> Dict[str, Any]:
        return self.ensure_loaded()[1]

    def _vector(self, features: Dict[str, float]) -> pd.DataFrame:
        bundle, _ = self.ensure_loaded()
        cols = bundle["feature_columns"]
        row = {c: features.get(c, np.nan) for c in cols}
        return pd.DataFrame([row], columns=cols).astype(float)

    def predict_proba_vector(self, features: Dict[str, float]) -> float:
        bundle, _ = self.ensure_loaded()
        raw = bundle["model"].predict_proba(self._vector(features))[:, 1]
        return float(bundle["calibrator"].predict(raw)[0])

    def predict_many(self, frame: pd.DataFrame) -> np.ndarray:
        bundle, _ = self.ensure_loaded()
        raw = bundle["model"].predict_proba(frame[bundle["feature_columns"]].astype(float))[:, 1]
        return bundle["calibrator"].predict(raw)

    def explain(self, features: Dict[str, float], top_k: int = 6) -> List[Dict[str, Any]]:
        """Local attribution: TreeSHAP (logit space) when available, else baseline-ablation deltas."""
        bundle, _ = self.ensure_loaded()
        x = self._vector(features)
        champion = bundle["champion"]
        contribs: List[Tuple[str, float]] = []
        if shap is not None:
            try:
                if champion in ("lightgbm", "hist_gradient_boosting"):
                    if self._explainer is None:
                        self._explainer = shap.TreeExplainer(bundle["model"])
                    sv = self._explainer.shap_values(x)
                    sv = sv[1] if isinstance(sv, list) else sv
                    contribs = list(zip(x.columns, np.asarray(sv)[0].tolist()))
                    method = "tree_shap_logit"
                elif champion == "logistic_regression":
                    if self._explainer is None:
                        bg_s = bundle["model"][:-1].transform(bundle["shap_background"])
                        self._explainer = shap.LinearExplainer(bundle["model"].named_steps["clf"], bg_s)
                    x_s = bundle["model"][:-1].transform(x)
                    sv = self._explainer.shap_values(x_s)
                    contribs = list(zip(x.columns, np.asarray(sv)[0].tolist()))
                    method = "linear_shap_logit"
            except Exception:
                contribs = []
        if not contribs:
            method = "baseline_ablation_prob"
            base = self.predict_proba_vector(features)
            for col in x.columns:
                alt = dict(features)
                alt[col] = bundle["train_medians"].get(col, np.nan)
                contribs.append((col, base - self.predict_proba_vector(alt)))
        contribs.sort(key=lambda t: -abs(t[1]))
        return [
            {"feature": f, "value": None if pd.isna(x.iloc[0][f]) else round(float(x.iloc[0][f]), 4),
             "contribution": round(float(c), 4), "method": method}
            for f, c in contribs[:top_k]
        ]
