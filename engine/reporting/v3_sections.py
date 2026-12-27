"""Builds v3 executive report sections: multi-model comparison, forecast, elasticity, causal DID & AI narrative."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from engine.ai.deepseek_agent import DeepSeekAnalyst
from engine.analytics.causal import compute_causal_diagnostics
from engine.analytics.elasticity import compute_price_elasticity
from engine.analytics.forecasting import run_forecast
from engine.warehouse import Warehouse


def build_v3_report_sections(
    wh: Warehouse,
    model_meta: Dict[str, Any],
    kpi: Dict[str, Any],
    api_key_override: Optional[str] = None,
) -> Tuple[str, str, Dict[str, Any]]:
    """Return (html_fragment, md_fragment, meta_summary) covering v3 ML, forecast, elasticity, causal & AI."""
    forecast = run_forecast(wh, metric="gmv", horizon=28)
    forecast_total_gmv = round(sum(float(p["value"]) for p in forecast["forecast"]), 2)
    elasticity = compute_price_elasticity(wh)
    causal = compute_causal_diagnostics(wh)

    ai_ctx = {
        "kpi": {
            "total_orders": kpi["total_orders"],
            "total_gmv_brl": kpi["total_gmv"],
            "delay_rate_pct": kpi["delay_rate_pct"],
            "low_review_pct": kpi["low_review_pct"],
        },
        "model": {"champion": model_meta["champion"], "roc_auc": model_meta["roc_auc"], "ece": model_meta["ece"]},
        "forecast": {"champion": forecast["champion"], "forecast_total_gmv": forecast_total_gmv},
        "elasticity": {"pooled": elasticity["pooled"]},
        "causal": causal,
    }
    narrative = DeepSeekAnalyst(wh).generate_executive_narrative(ai_ctx, api_key_override=api_key_override)

    comp_rows = "".join(
        f"<tr><td>{c['model']}{' (Champion)' if c['model'] == model_meta['champion'] else ''}</td>"
        f"<td>{c['calibration_pr_auc']}</td>"
        f"<td>{c['test_calibrated']['roc_auc']}</td>"
        f"<td>{c['test_calibrated']['pr_auc']}</td>"
        f"<td>{c['test_calibrated']['brier']}</td>"
        f"<td>{c['test_calibrated']['ece']}</td>"
        f"<td>{c['test_calibrated']['top_decile_lift']}x</td></tr>"
        for c in model_meta.get("model_comparison", [])
    )
    aipw = causal["sla_breach_aipw_uplift"]
    did = causal["correios_crisis_did"]
    pooled = elasticity["pooled"]
    best_fc = next((b for b in forecast["backtest"] if b["model"] == forecast["champion"]), {})

    html_frag = f"""
  <h2>五、v3 无泄漏多模型对比与概率校准（{model_meta.get('explainability_method', 'SHAP')}）</h2>
  <table>
    <thead><tr><th>模型</th><th>验证集 PR-AUC</th><th>测试集 ROC-AUC</th><th>测试集 PR-AUC</th><th>Brier</th><th>ECE</th><th>Top-Decile Lift</th></tr></thead>
    <tbody>{comp_rows}</tbody>
  </table>
  <h2>六、高阶实证分析：需求预测、价格弹性与因果推断</h2>
  <ul>
    <li><b>28 天 GMV 需求预测</b>：冠军模型 <code>{forecast['champion']}</code>（4-Fold 滚动回测 sMAPE = <b>{best_fc.get('mean_smape_pct', '-')}%</b>，较季节朴素基线提升 <b>+{forecast.get('skill_vs_seasonal_naive_pct', 0)}%</b>），未来 28 天预计 GMV <b>R$ {forecast_total_gmv:,.0f}</b>。</li>
    <li><b>双向固定效应价格弹性</b>：覆盖 {pooled['products']:,} 个 SKU / {pooled['observations']:,} 条月度观测，合并需求价格弹性 <b>{pooled['elasticity']}</b>（95% CI {pooled['ci95']}，聚类稳健 SE = {pooled['std_error']}）。</li>
    <li><b>因果推断（AIPW + DID 三角验证）</b>：双重稳健 AIPW 估计履约延迟导致差评率因果上升 <b>+{aipw['aipw_ate_pp']} pp</b>（95% CI {aipw['aipw_ci95_pp']}）；2018-02..03 Correios 跨州危机 DID（平行趋势安慰剂检验 <code>p = {did['pre_trend_placebo_p_value']}</code>）证实延迟上升 <b>+{did['delay_rate_did_pp']} pp</b>、差评上升 <b>+{did['low_review_did_pp']} pp</b>。</li>
  </ul>
  <h2>七、AI 高管商业诊断总评（{narrative['mode']}）</h2>
  <div class="card"><pre style="white-space:pre-wrap;font-family:inherit;margin:0">{narrative['narrative_md']}</pre></div>
"""

    md_frag = (
        f"\n## v3 因果推断、价格弹性与需求预测\n"
        f"- **需求预测冠军**：`{forecast['champion']}`，未来 28 天预计 GMV R$ {forecast_total_gmv:,.0f}。\n"
        f"- **价格弹性（Two-Way FE）**：**{pooled['elasticity']}** (95% CI {pooled['ci95']})。\n"
        f"- **因果 AIPW ATE**：**+{aipw['aipw_ate_pp']} pp**；**Correios 危机 DID**：延迟 **+{did['delay_rate_did_pp']} pp**，差评 **+{did['low_review_did_pp']} pp**（平行趋势 `p={did['pre_trend_placebo_p_value']}`）。\n\n"
        f"{narrative['narrative_md']}\n"
    )
    return html_frag, md_frag, {"narrative_mode": narrative["mode"], "forecast_champion": forecast["champion"]}
