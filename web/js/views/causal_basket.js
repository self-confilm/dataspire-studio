import { apiGet, fmtNum } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderCausalBasket(container) {
  const [causal, elast, basket] = await Promise.all([
    apiGet("/api/analytics/causal"),
    apiGet("/api/analytics/elasticity"),
    apiGet("/api/analytics/basket"),
  ]);

  const aipw = causal.sla_breach_aipw_uplift || {};
  const did = causal.correios_crisis_did || {};
  const pooled = elast.pooled || {};
  const rules = (basket.order_level?.rules || []).slice(0, 12);

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">AIPW 履约违约因果效应 (ATE)</div><div class="kpi-value" style="color:#f87171">+${aipw.aipw_ate_pp} pp</div><div class="kpi-sub">95% CI [${(aipw.aipw_ci95_pp || []).join(", ")}] · RRR ${aipw.preventable_relative_risk_reduction_pct}%</div></div>
      <div class="card"><div class="kpi-label">Correios 危机延迟 DID</div><div class="kpi-value" style="color:#fbbf24">+${did.delay_rate_did_pp} pp</div><div class="kpi-sub">差评 DID +${did.low_review_did_pp} pp (p=${did.delay_rate_p_value})</div></div>
      <div class="card"><div class="kpi-label">平行趋势安慰剂检验</div><div class="kpi-value" style="color:${did.parallel_trends_passed ? "#4ade80" : "#f87171"}">${did.parallel_trends_passed ? "PASS ✓" : "WARN"}</div><div class="kpi-sub">Jan vs Dec: ${did.pre_trend_placebo_jan_vs_dec_pp} pp (p=${did.pre_trend_placebo_p_value})</div></div>
      <div class="card"><div class="kpi-label">双向 FE 合并价格弹性</div><div class="kpi-value">${pooled.elasticity}</div><div class="kpi-sub">95% CI [${(pooled.ci95 || []).join(", ")}] · ${fmtNum(pooled.products)} SKU</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>📉 2018-02..03 Correios 物流危机 DID 事件研究（长途跨州 vs 同州短途）</h3>
        <div class="chart-wrap"><canvas id="did-event-chart"></canvas></div>
      </div>
      <div class="card">
        <h3>💲 核心品类需求价格弹性（Two-Way Fixed Effects Log-Log OLS）</h3>
        <div class="chart-wrap"><canvas id="elast-bar-chart"></canvas></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>🎯 CATE 异质性因果提升分层（按客单价四分位）</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>客单价分层</th><th>订单量</th><th>平均 CATE (pp)</th><th>预期可挽回差评风险</th></tr></thead>
            <tbody>
              ${(aipw.cate_by_value_quartile || []).map(q => `
                <tr>
                  <td><b>${q.quartile || q.tier || q.segment}</b></td>
                  <td>${fmtNum(q.orders || q.count)}</td>
                  <td style="color:#f87171">+${q.mean_cate_pp ?? q.cate_pp} pp</td>
                  <td>${q.delayed_share_pct ?? "-"}% 延迟占比</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>🛒 同订单跨品类关联规则 Top 12（Support / Confidence / Lift）</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>前件品类 (Antecedent)</th><th>后件品类 (Consequent)</th><th>共现单数</th><th>置信度</th><th>Lift 提升度</th></tr></thead>
            <tbody>
              ${rules.map(r => `
                <tr>
                  <td><code>${r.antecedent}</code></td>
                  <td><code>${r.consequent}</code></td>
                  <td>${fmtNum(r.pair_count)}</td>
                  <td>${r.confidence_pct}%</td>
                  <td><span class="badge ${r.lift >= 2 ? "badge-low" : "badge-medium"}">${r.lift}x</span></td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  const es = did.event_study || [];
  renderChart("did-event-chart", {
    type: "line",
    data: {
      labels: es.map(r => r.month),
      datasets: [
        { label: "长途跨州延迟率 (%)", data: es.map(r => r.treated_delay_pct), borderColor: "#ef4444", borderWidth: 2.4, tension: 0.25 },
        { label: "同州短途延迟率 (%)", data: es.map(r => r.control_delay_pct), borderColor: "#38bdf8", borderWidth: 2.2, tension: 0.25 },
        { label: "延迟率组间差 Gap (pp)", data: es.map(r => r.gap_delay_pp), borderColor: "#f59e0b", borderDash: [5, 4], borderWidth: 2, tension: 0.25 },
      ],
    },
  });

  const cats = (elast.by_category || []).slice(0, 12);
  renderChart("elast-bar-chart", {
    type: "bar",
    data: {
      labels: cats.map(c => c.category),
      datasets: [{
        label: "价格弹性系数 (负值越低越敏感)",
        data: cats.map(c => c.elasticity),
        backgroundColor: cats.map(c => c.elasticity < -1 ? "rgba(239,68,68,0.75)" : "rgba(56,189,248,0.75)"),
      }],
    },
    options: { indexAxis: "y" },
  });
}
