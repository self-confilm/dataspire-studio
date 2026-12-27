import { apiGet, fmtBRL, fmtNum } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderOverview(container) {
  const data = await apiGet("/api/overview/kpis");
  const s = data.summary;

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">总 GMV (BRL)</div><div class="kpi-value">${fmtBRL(s.total_gmv)}</div><div class="kpi-sub">客单价 AOV: R$ ${s.avg_order_value}</div></div>
      <div class="card"><div class="kpi-label">总订单量</div><div class="kpi-value">${fmtNum(s.total_orders)}</div><div class="kpi-sub">独立买家: ${fmtNum(s.unique_customers)}</div></div>
      <div class="card"><div class="kpi-label">平均履约时长</div><div class="kpi-value">${s.avg_delivery_days} 天</div><div class="kpi-sub">延迟率: ${s.delay_rate_pct}%</div></div>
      <div class="card"><div class="kpi-label">平均满意度评分</div><div class="kpi-value">${s.avg_review_score} ★</div><div class="kpi-sub">1-2星差评率: ${s.low_review_rate_pct}%</div></div>
      <div class="card"><div class="kpi-label">用户复购率</div><div class="kpi-value">${s.repeat_buyer_rate_pct}%</div><div class="kpi-sub">典型低频耐用品电商特征</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>月度 GMV 与订单量趋势</h3>
        <div class="chart-wrap"><canvas id="chart-monthly-gmv"></canvas></div>
      </div>
      <div class="card">
        <h3>Top 12 品类营收分布 (Pareto)</h3>
        <div class="chart-wrap"><canvas id="chart-top-cats"></canvas></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>各州 GMV 与履约时效矩阵 (Top 12)</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>州</th><th>订单数</th><th>GMV</th><th>同州占比</th><th>平均时效</th><th>延迟率</th><th>评分</th></tr></thead>
            <tbody>
              ${data.top_states.map(r => `
                <tr>
                  <td><b>${r.state}</b></td><td>${fmtNum(r.order_count)}</td><td>${fmtBRL(r.gmv)}</td>
                  <td>${r.same_state_fulfillment_pct}%</td><td>${r.avg_delivery_days}d</td>
                  <td>${r.delay_rate_pct}%</td><td>${r.avg_review_score} ★</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
      <div class="card">
        <h3>支付结构与分期客单价分析</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>支付方式</th><th>订单占比</th><th>GMV 占比</th><th>平均客单</th><th>平均分期</th><th>评分</th></tr></thead>
            <tbody>
              ${data.payment_mix.map(p => `
                <tr>
                  <td><b>${p.payment_type}</b></td><td>${p.order_share_pct}%</td><td>${p.gmv_share_pct}%</td>
                  <td>R$ ${p.aov}</td><td>${p.avg_installments}x</td><td>${p.avg_review_score} ★</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  renderChart("chart-monthly-gmv", {
    type: "line",
    data: {
      labels: data.monthly.map(m => m.order_month),
      datasets: [
        { label: "GMV (千 BRL)", data: data.monthly.map(m => +(m.gmv / 1000).toFixed(1)), borderColor: "#38bdf8", backgroundColor: "rgba(56,189,248,0.14)", fill: true, tension: 0.3 },
        { label: "订单量", data: data.monthly.map(m => m.order_count), borderColor: "#818cf8", tension: 0.3, yAxisID: "y1" },
      ],
    },
    options: {
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.3)" } },
        y: { position: "left", ticks: { color: "#38bdf8" }, grid: { color: "rgba(51,65,85,0.3)" } },
        y1: { position: "right", ticks: { color: "#818cf8" }, grid: { drawOnChartArea: false } },
      },
    },
  });

  renderChart("chart-top-cats", {
    type: "bar",
    data: {
      labels: data.top_categories.map(c => c.category),
      datasets: [{ label: "营收 (千 BRL)", data: data.top_categories.map(c => +(c.revenue / 1000).toFixed(1)), backgroundColor: "#38bdf8" }],
    },
  });
}
