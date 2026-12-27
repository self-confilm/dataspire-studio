import { apiGet, fmtBRL, fmtNum } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderCustomers(container) {
  const [rfm, cohort] = await Promise.all([
    apiGet("/api/analytics/rfm?clusters=5"),
    apiGet("/api/analytics/cohort?max_months=8"),
  ]);

  const months = Array.from({ length: cohort.max_months + 1 }, (_, i) => `M${i}`);

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">聚类覆盖客户数</div><div class="kpi-value">${fmtNum(rfm.total_customers)}</div><div class="kpi-sub">K-Means (K=${rfm.n_clusters})</div></div>
      <div class="card"><div class="kpi-label">轮廓系数 Silhouette</div><div class="kpi-value">${rfm.silhouette_score}</div><div class="kpi-sub">聚类分离度指标</div></div>
      <div class="card"><div class="kpi-label">次月平均留存 (M1)</div><div class="kpi-value">${cohort.summary.avg_m1_retention_pct}%</div><div class="kpi-sub">覆盖 ${cohort.cohort_count} 个获客队列</div></div>
      <div class="card"><div class="kpi-label">第 3 月平均留存 (M3)</div><div class="kpi-value">${cohort.summary.avg_m3_retention_pct}%</div><div class="kpi-sub">追踪用户 ${fmtNum(cohort.summary.total_tracked_users)}</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>RFM 各层级客户占比 vs GMV 贡献</h3>
        <div class="chart-wrap"><canvas id="chart-rfm-share"></canvas></div>
      </div>
      <div class="card">
        <h3>RFM 客户画像与精细化运营策略</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>分层画像</th><th>人数占比</th><th>GMV 占比</th><th>均客单</th><th>复购率</th><th>建议动作</th></tr></thead>
            <tbody>
              ${rfm.segments.map(s => `
                <tr>
                  <td><b>${s.persona}</b></td>
                  <td>${fmtNum(s.customers)} (${s.customer_share_pct}%)</td>
                  <td>${fmtBRL(s.total_gmv)} (${s.gmv_share_pct}%)</td>
                  <td>R$ ${s.avg_monetary}</td>
                  <td>${s.repeat_rate_pct}%</td>
                  <td>${s.recommended_strategy}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>月度获客队列留存热力图 (Cohort Retention %)</h3>
      <div class="table-scroll">
        <table>
          <thead><tr><th>获客月份</th><th>队列人数</th>${months.map(m => `<th>${m}</th>`).join("")}</tr></thead>
          <tbody>
            ${cohort.cohorts.map(c => `
              <tr>
                <td><b>${c.cohort_month}</b></td>
                <td>${fmtNum(c.cohort_size)}</td>
                ${months.map(m => {
                  const v = c.retention_pct[m];
                  if (v === undefined) return "<td>-</td>";
                  const alpha = m === "M0" ? 0.25 : Math.min(0.85, Math.max(0.08, v / 1.5));
                  const bg = m === "M0" ? "rgba(148,163,184,0.18)" : `rgba(56,189,248,${alpha.toFixed(2)})`;
                  return `<td class="heatmap-cell" style="background:${bg}">${v}%</td>`;
                }).join("")}
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  renderChart("chart-rfm-share", {
    type: "bar",
    data: {
      labels: rfm.segments.map(s => s.persona.split(" / ")[0]),
      datasets: [
        { label: "客户数占比 (%)", data: rfm.segments.map(s => s.customer_share_pct), backgroundColor: "#818cf8" },
        { label: "GMV 贡献占比 (%)", data: rfm.segments.map(s => s.gmv_share_pct), backgroundColor: "#38bdf8" },
      ],
    },
  });
}
