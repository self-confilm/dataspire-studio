import { apiGet, fmtNum } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderOperations(container) {
  const [sla, anom] = await Promise.all([
    apiGet("/api/analytics/funnel-sla"),
    apiGet("/api/analytics/anomalies?metric=gmv&window=21&z_threshold=2.8"),
  ]);
  const st = sla.sla_statistical_test;

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">准时达均分 / 差评率</div><div class="kpi-value">${st.on_time_avg_review} ★</div><div class="kpi-sub">差评率仅 ${st.on_time_low_review_pct}%</div></div>
      <div class="card"><div class="kpi-label">延迟单均分 / 差评率</div><div class="kpi-value" style="color:#f87171">${st.delayed_avg_review} ★</div><div class="kpi-sub">差评率飙升至 ${st.delayed_low_review_pct}%</div></div>
      <div class="card"><div class="kpi-label">延迟差评风险倍率</div><div class="kpi-value" style="color:#fbbf24">${st.low_review_risk_multiplier}x</div><div class="kpi-sub">Welch t = ${st.welch_t_stat} (p=${st.p_value})</div></div>
      <div class="card"><div class="kpi-label">日级 GMV 异常点数</div><div class="kpi-value">${anom.anomaly_count} 天</div><div class="kpi-sub">检测周期 ${anom.total_days} 天 (|Z|≥${anom.z_threshold})</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>6 阶段全链路履约转化漏斗</h3>
        <div class="chart-wrap"><canvas id="chart-funnel"></canvas></div>
      </div>
      <div class="card">
        <h3>物流延迟分箱对 1-2 星差评率的冲击</h3>
        <div class="chart-wrap"><canvas id="chart-delay-curve"></canvas></div>
      </div>
    </div>

    <div class="card" style="margin-bottom:18px">
      <h3>
        <span>时序异常检测雷达 (Rolling Z-Score + EWMA 控制带)</span>
        <span style="display:flex;gap:8px;align-items:center">
          <select id="anom-metric" style="background:#18233c;color:#e2e8f0;border:1px solid #24324d;padding:4px 8px;border-radius:6px">
            <option value="gmv" selected>日 GMV</option>
            <option value="order_count">日订单量</option>
            <option value="delay_rate_pct">日延迟率 %</option>
            <option value="low_review_rate_pct">日差评率 %</option>
          </select>
        </span>
      </h3>
      <div class="chart-wrap"><canvas id="chart-anomaly"></canvas></div>
    </div>

    <div class="card">
      <h3>Top 异常日期根因下钻 (Top 贡献品类)</h3>
      <div class="table-scroll">
        <table>
          <thead><tr><th>日期</th><th>方向</th><th>实测值</th><th>期望值</th><th>Z-Score</th><th>订单数</th><th>Top 驱动品类</th></tr></thead>
          <tbody id="anom-table-body"></tbody>
        </table>
      </div>
    </div>
  `;

  renderChart("chart-funnel", {
    type: "bar",
    data: {
      labels: sla.funnel.map(f => f.label),
      datasets: [{ label: "订单数", data: sla.funnel.map(f => f.count), backgroundColor: "#38bdf8" }],
    },
    options: { indexAxis: "y" },
  });

  renderChart("chart-delay-curve", {
    type: "bar",
    data: {
      labels: sla.delay_curve.map(d => d.delay_bucket),
      datasets: [{
        label: "1-2星差评率 (%)",
        data: sla.delay_curve.map(d => d.low_review_pct),
        backgroundColor: sla.delay_curve.map(d => d.low_review_pct < 12 ? "#22c55e" : d.low_review_pct < 35 ? "#f59e0b" : "#ef4444"),
      }],
    },
  });

  const drawAnomaly = (res) => {
    renderChart("chart-anomaly", {
      type: "line",
      data: {
        labels: res.series.map(p => p.date),
        datasets: [
          { label: res.metric, data: res.series.map(p => p.value), borderColor: "#38bdf8", pointRadius: res.series.map(p => p.is_anomaly ? 4 : 0), pointBackgroundColor: "#ef4444", tension: 0.2 },
          { label: "EWMA 基线", data: res.series.map(p => p.ewma), borderColor: "#94a3b8", borderDash: [5, 5], pointRadius: 0 },
          { label: "上控制线", data: res.series.map(p => p.upper_band), borderColor: "rgba(239,68,68,0.45)", pointRadius: 0 },
        ],
      },
    });
    document.getElementById("anom-table-body").innerHTML = res.anomalies.map(a => `
      <tr>
        <td><b>${a.date}</b></td>
        <td><span class="badge ${a.direction === "SPIKE" ? "badge-medium" : "badge-high"}">${a.direction}</span></td>
        <td>${fmtNum(a.value)}</td><td>${fmtNum(a.expected)}</td><td><b>${a.z_score}</b></td>
        <td>${fmtNum(a.order_count)}</td>
        <td>${a.top_drivers.map(d => `${d.category} (${d.orders}单)`).join(", ")}</td>
      </tr>`).join("");
  };

  drawAnomaly(anom);
  document.getElementById("anom-metric").addEventListener("change", async (e) => {
    const next = await apiGet(`/api/analytics/anomalies?metric=${e.target.value}&window=21&z_threshold=2.8`);
    drawAnomaly(next);
  });
}
