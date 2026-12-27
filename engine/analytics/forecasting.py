"""Daily demand forecasting with rolling-origin backtesting.

Models (all implemented with numpy / scikit-learn, no heavy time-series dependency):
* seasonal_naive  — value of the same weekday one week earlier (baseline to beat)
* holt_winters    — additive level + trend + weekly seasonality, parameters grid-searched on
                    one-step-ahead in-sample error
* ridge_calendar  — Ridge regression on log1p(y) with trend, weekday and event features
"""

from __future__ import annotations

from itertools import product
from typing import Any, Callable, Dict, List, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from engine.warehouse import Warehouse

SEASON = 7
SERIES_START = "2017-01-01"
SERIES_END = "2018-08-20"  # the raw dataset tails off sharply after ~2018-08-20 (incomplete capture)
EVENT_DATES = ["2017-11-24"]  # Black Friday (Brazil) inside the training horizon


def load_daily_series(wh: Warehouse, metric: str = "order_count") -> pd.Series:
    if metric not in ("order_count", "gmv"):
        metric = "order_count"
    df = wh.query_df(
        f"SELECT order_date, {metric} AS y FROM dws_daily_gmv WHERE order_date >= ? AND order_date <= ? ORDER BY order_date",
        (SERIES_START, SERIES_END),
    )
    s = df.set_index(pd.to_datetime(df["order_date"]))["y"].astype(float)
    full = pd.date_range(s.index.min(), s.index.max(), freq="D")
    return s.reindex(full).interpolate().bfill()


# ----------------------------------------------------------------------------- models
def seasonal_naive(train: np.ndarray, horizon: int, **_: Any) -> np.ndarray:
    last_week = train[-SEASON:]
    return np.array([last_week[i % SEASON] for i in range(horizon)])


def _hw_fit(y: np.ndarray, alpha: float, beta: float, gamma: float) -> Tuple[float, float, np.ndarray, float]:
    n = len(y)
    season = y[:SEASON] - y[:SEASON].mean()
    level = y[:SEASON].mean()
    trend = (y[SEASON:2 * SEASON].mean() - y[:SEASON].mean()) / SEASON
    s = list(season)
    sse = 0.0
    for t in range(SEASON, n):
        st = s[t - SEASON]
        pred = level + trend + st
        sse += (y[t] - pred) ** 2
        new_level = alpha * (y[t] - st) + (1 - alpha) * (level + trend)
        trend = beta * (new_level - level) + (1 - beta) * trend
        level = new_level
        s.append(gamma * (y[t] - level) + (1 - gamma) * st)
    return level, trend, np.array(s[-SEASON:]), sse


def holt_winters(train: np.ndarray, horizon: int, **_: Any) -> np.ndarray:
    best = None
    for a, b, g in product((0.1, 0.2, 0.3, 0.5), (0.0, 0.01, 0.05), (0.05, 0.15, 0.3)):
        fit = _hw_fit(train, a, b, g)
        if best is None or fit[3] < best[3]:
            best = fit
    level, trend, season, _ = best  # type: ignore[misc]
    # Damp the trend over the horizon to avoid runaway extrapolation.
    damp = np.cumsum(0.97 ** np.arange(1, horizon + 1))
    return np.maximum(0.0, level + trend * damp + np.array([season[i % SEASON] for i in range(horizon)]))


def _calendar_matrix(dates: pd.DatetimeIndex, t0: pd.Timestamp) -> np.ndarray:
    t = (dates - t0).days.to_numpy(dtype=float) / 365.0
    dow = np.eye(7)[dates.dayofweek][:, 1:]
    events = pd.to_datetime(EVENT_DATES)
    ev = np.zeros(len(dates))
    for e in events:
        dist = np.abs((dates - e).days.to_numpy())
        ev += np.where(dist == 0, 1.0, np.where(dist <= 3, 0.35, 0.0))
    month_end = (dates.days_in_month - dates.day <= 2).astype(float)
    return np.column_stack([t, t ** 2, dow, ev, month_end])


def ridge_calendar(train: np.ndarray, horizon: int, dates: pd.DatetimeIndex = None, **_: Any) -> np.ndarray:
    train_dates = dates[: len(train)]
    future = pd.date_range(train_dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    t0 = train_dates[0]
    model = Ridge(alpha=1.0).fit(_calendar_matrix(train_dates, t0), np.log1p(train))
    return np.maximum(0.0, np.expm1(model.predict(_calendar_matrix(future, t0))))


MODELS: Dict[str, Callable[..., np.ndarray]] = {
    "seasonal_naive": seasonal_naive,
    "holt_winters": holt_winters,
    "ridge_calendar": ridge_calendar,
}


# ----------------------------------------------------------------------------- evaluation
def _metrics(actual: np.ndarray, pred: np.ndarray) -> Dict[str, float]:
    err = actual - pred
    denom = np.where(actual == 0, 1.0, actual)
    return {
        "mae": round(float(np.mean(np.abs(err))), 2),
        "mape_pct": round(float(np.mean(np.abs(err) / np.abs(denom))) * 100, 2),
        "smape_pct": round(float(np.mean(2 * np.abs(err) / (np.abs(actual) + np.abs(pred) + 1e-9))) * 100, 2),
        "bias_pct": round(float(np.sum(pred - actual) / max(np.sum(actual), 1e-9)) * 100, 2),
    }


def run_forecast(wh: Warehouse, metric: str = "order_count", horizon: int = 28, folds: int = 4) -> Dict[str, Any]:
    s = load_daily_series(wh, metric)
    y = s.to_numpy()
    dates = s.index

    backtest: Dict[str, List[Dict[str, float]]] = {m: [] for m in MODELS}
    for k in range(folds, 0, -1):
        cut = len(y) - k * horizon
        actual = y[cut: cut + horizon]
        for name, fn in MODELS.items():
            pred = fn(y[:cut], horizon, dates=dates)
            row = _metrics(actual, pred)
            row["origin"] = str(dates[cut].date())
            backtest[name].append(row)

    summary = []
    for name, rows in backtest.items():
        summary.append({
            "model": name,
            "mean_mape_pct": round(float(np.mean([r["mape_pct"] for r in rows])), 2),
            "mean_smape_pct": round(float(np.mean([r["smape_pct"] for r in rows])), 2),
            "mean_mae": round(float(np.mean([r["mae"] for r in rows])), 2),
            "folds": rows,
        })
    summary.sort(key=lambda r: r["mean_smape_pct"])
    best = summary[0]["model"]
    baseline = next(r for r in summary if r["model"] == "seasonal_naive")

    # Empirical prediction intervals from the champion's backtest residuals.
    resid = []
    for k in range(folds, 0, -1):
        cut = len(y) - k * horizon
        resid.extend((y[cut: cut + horizon] - MODELS[best](y[:cut], horizon, dates=dates)).tolist())
    lo_q, hi_q = np.quantile(resid, [0.1, 0.9])

    fc = MODELS[best](y, horizon, dates=dates)
    future = pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    history_tail = s.iloc[-120:]
    return {
        "metric": metric,
        "horizon_days": horizon,
        "series_range": [str(dates[0].date()), str(dates[-1].date())],
        "champion": best,
        "skill_vs_seasonal_naive_pct": round((1 - summary[0]["mean_smape_pct"] / max(baseline["mean_smape_pct"], 1e-9)) * 100, 2),
        "backtest": summary,
        "history": [{"date": str(d.date()), "value": round(float(v), 2)} for d, v in history_tail.items()],
        "forecast": [
            {"date": str(d.date()), "value": round(float(v), 2),
             "lower_80": round(float(max(0.0, v + lo_q)), 2), "upper_80": round(float(v + hi_q), 2)}
            for d, v in zip(future, fc)
        ],
        "notes": [
            f"Series truncated at {SERIES_END}: raw Olist capture is incomplete after this date.",
            "Prediction band = empirical 10th–90th percentile of rolling-origin backtest residuals.",
        ],
    }
