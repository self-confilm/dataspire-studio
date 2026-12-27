"""Generates publication-grade standalone HTML & Markdown business reports with embedded charts."""

from __future__ import annotations

import base64
import io
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from engine.analytics.funnel_sla import compute_funnel_and_sla
from engine.analytics.rfm import compute_rfm_segmentation
from engine.config import REPORTS_DIR, ensure_directories
from engine.ml.churn_model import RiskModelService
from engine.reporting.v3_sections import build_v3_report_sections
from engine.warehouse import Warehouse

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


def _fig_to_base64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=140, bbox_inches="tight", facecolor="#0f172a")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generate_executive_report(
    wh: Warehouse, risk_service: RiskModelService, api_key_override: str | None = None
) -> Dict[str, Any]:
    """Compile KPIs, RFM, SLA attribution, ML calibration, and charts into HTML & Markdown reports."""
    ensure_directories()
    kpi = wh.query_records(
        """
        SELECT
            COUNT(*) AS total_orders,
            COUNT(DISTINCT customer_unique_id) AS unique_customers,
            ROUND(SUM(payment_total), 2) AS total_gmv,
            ROUND(AVG(payment_total), 2) AS aov,
            ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
            ROUND(AVG(CASE WHEN order_status = 'delivered' THEN is_delayed * 100.0 END), 2) AS delay_rate_pct,
            ROUND(AVG(review_score), 3) AS avg_review_score,
            ROUND(AVG(CASE WHEN review_score IS NOT NULL THEN is_low_review * 100.0 END), 2) AS low_review_pct
        FROM dwd_order_fact
        """
    )[0]
    monthly = wh.query_records("SELECT * FROM vw_monthly_kpi WHERE order_count >= 100")
    rfm = compute_rfm_segmentation(wh, n_clusters=5)
    sla = compute_funnel_and_sla(wh)
    model_meta = risk_service.get_metadata()

    # Chart 1: Monthly GMV Trend
    fig, ax = plt.subplots(figsize=(9, 3.6), facecolor="#0f172a")
    ax.set_facecolor("#1e293b")
    months = [m["order_month"] for m in monthly]
    gmvs = [m["gmv"] / 1000.0 for m in monthly]
    ax.plot(months, gmvs, color="#38bdf8", linewidth=2.4, marker="o", markersize=4)
    ax.fill_between(months, gmvs, color="#38bdf8", alpha=0.15)
    ax.set_title("Monthly GMV Trajectory (Thousand BRL)", color="#f8fafc", fontsize=11, pad=10)
    ax.tick_params(colors="#cbd5e1", labelsize=8)
    plt.xticks(rotation=45, ha="right")
    ax.grid(color="#334155", linestyle="--", alpha=0.5)
    chart_gmv = _fig_to_base64(fig)

    # Chart 2: Delay Bucket vs Low-Review Rate
    fig2, ax2 = plt.subplots(figsize=(9, 3.6), facecolor="#0f172a")
    ax2.set_facecolor("#1e293b")
    buckets = [d["delay_bucket"] for d in sla["delay_curve"]]
    low_rates = [d["low_review_pct"] for d in sla["delay_curve"]]
    colors = ["#22c55e" if r < 12 else "#f59e0b" if r < 35 else "#ef4444" for r in low_rates]
    ax2.bar(buckets, low_rates, color=colors, width=0.6)
    ax2.set_title("Logistics Delay Impact on Low-Review Rate (1-2 Stars %)", color="#f8fafc", fontsize=11, pad=10)
    ax2.tick_params(colors="#cbd5e1", labelsize=8)
    plt.xticks(rotation=20, ha="right")
    ax2.grid(axis="y", color="#334155", linestyle="--", alpha=0.5)
    chart_sla = _fig_to_base64(fig2)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stat = sla["sla_statistical_test"]

    rfm_rows_html = "".join(
        f"<tr><td>{s['persona']}</td><td>{s['customers']:,} ({s['customer_share_pct']}%)</td>"
        f"<td>R$ {s['total_gmv']:,.0f} ({s['gmv_share_pct']}%)</td>"
        f"<td>{s['avg_recency_days']}d</td><td>R$ {s['avg_monetary']:.2f}</td><td>{s['recommended_strategy']}</td></tr>"
        for s in rfm["segments"]
    )

    v3_html, v3_md, v3_meta = build_v3_report_sections(wh, model_meta, kpi, api_key_override=api_key_override)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>DataSpire Studio — 全链路电商商业分析报告</title>
<style>
  body {{ font-family: 'Microsoft YaHei', system-ui, sans-serif; background: #0f172a; color: #e2e8f0; max-width: 1080px; margin: 0 auto; padding: 32px; line-height: 1.6; }}
  h1, h2 {{ color: #38bdf8; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 20px 0; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 16px; }}
  .card .label {{ font-size: 12px; color: #94a3b8; }}
  .card .val {{ font-size: 22px; font-weight: 700; color: #f8fafc; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 13px; }}
  th, td {{ border: 1px solid #334155; padding: 8px 10px; text-align: left; }}
  th {{ background: #1e293b; color: #38bdf8; }}
  img {{ width: 100%; border-radius: 8px; border: 1px solid #334155; margin: 12px 0; }}
</style>
</head>
<body>
  <h1>DataSpire Studio — 全链路电商增长与履约决策报告</h1>
  <p>生成时间：{ts} | 数据来源：Olist Brazilian E-Commerce 9 表公开数仓（{kpi['total_orders']:,} 订单）</p>
  <div class="kpi-grid">
    <div class="card"><div class="label">总 GMV (BRL)</div><div class="val">R$ {kpi['total_gmv']:,.0f}</div></div>
    <div class="card"><div class="label">总订单量</div><div class="val">{kpi['total_orders']:,}</div></div>
    <div class="card"><div class="label">整体物流延迟率</div><div class="val">{kpi['delay_rate_pct']}%</div></div>
    <div class="card"><div class="label">平均评分 / 差评率</div><div class="val">{kpi['avg_review_score']} ★ ({kpi['low_review_pct']}%)</div></div>
  </div>
  <h2>一、月度 GMV 增长轨迹</h2>
  <img src="data:image/png;base64,{chart_gmv}" alt="GMV Trend" />
  <h2>二、物流履约 SLA 归因与显著性检验</h2>
  <p>准时达订单平均评分 <b>{stat['on_time_avg_review']} ★</b>（差评率 {stat['on_time_low_review_pct']}%），延迟订单平均评分骤降至 <b>{stat['delayed_avg_review']} ★</b>（差评率 <b>{stat['delayed_low_review_pct']}%</b>），差评风险放大 <b>{stat['low_review_risk_multiplier']}x</b>（Welch t = {stat['welch_t_stat']}, p = {stat['p_value']}）。</p>
  <img src="data:image/png;base64,{chart_sla}" alt="Delay Impact" />
  <h2>三、RFM + K-Means 客户价值分层（Silhouette = {rfm['silhouette_score']}）</h2>
  <table>
    <thead><tr><th>客户层级</th><th>用户数占比</th><th>GMV 贡献</th><th>平均 R</th><th>平均消费</th><th>运营策略</th></tr></thead>
    <tbody>{rfm_rows_html}</tbody>
  </table>
  <h2>四、机器学习风险模型与实时决策引擎指标</h2>
  <p>模型版本：<code>{model_meta['model_version']}</code> | 测试集 ROC-AUC：<b>{model_meta['roc_auc']}</b> | PR-AUC：<b>{model_meta['pr_auc']}</b> | Top 10% 高风险十分位 Lift：<b>{model_meta['top_decile_lift']}x</b> | ECE：<b>{model_meta['ece']}</b>。</p>
  {v3_html}
</body>
</html>"""

    md = (
        f"# DataSpire Studio v3 — 全链路电商商业分析报告\n\n"
        f"- **生成时间**: {ts}\n"
        f"- **总订单数**: {kpi['total_orders']:,} | **独立买家**: {kpi['unique_customers']:,} | **总 GMV**: R$ {kpi['total_gmv']:,.2f}\n"
        f"- **平均送达**: {kpi['avg_delivery_days']} 天 | **延迟率**: {kpi['delay_rate_pct']}% | **均分**: {kpi['avg_review_score']} ★\n\n"
        f"## 关键统计归因\n"
        f"- 延迟订单差评率 **{stat['delayed_low_review_pct']}%** vs 准时达 **{stat['on_time_low_review_pct']}%**（风险放大 **{stat['low_review_risk_multiplier']}x**, Welch t={stat['welch_t_stat']}）。\n"
        f"- 机器学习风控模型 ROC-AUC = **{model_meta['roc_auc']}**，ECE = **{model_meta['ece']}**，Top-Decile Lift = **{model_meta['top_decile_lift']}x**。\n"
        f"{v3_md}"
    )

    html_path = REPORTS_DIR / "executive_report.html"
    md_path = REPORTS_DIR / "executive_report.md"
    html_path.write_text(html, encoding="utf-8")
    md_path.write_text(md, encoding="utf-8")

    return {
        "generated_at": ts,
        "html_path": str(html_path),
        "md_path": str(md_path),
        "html_size_kb": round(html_path.stat().st_size / 1024.0, 1),
        **v3_meta,
    }
