import { apiGet, fmtBRL, fmtNum } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderForecastGeo(container) {
  const [fc, geo] = await Promise.all([
    apiGet("/api/analytics/forecast?metric=gmv&horizon=28"),
    apiGet("/api/analytics/geo?grid_deg=1.0"),
  ]);

  const totalFc = (fc.forecast || []).reduce((s, p) => s + Number(p.value || 0), 0);
  const champRow = (fc.backtest || []).find(b => b.model === fc.champion) || {};

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">预测冠军模型</div><div class="kpi-value">${fc.champion}</div><div class="kpi-sub">4-Fold 滚动时间回测</div></div>
      <div class="card"><div class="kpi-label">相对季节朴素基线 Skill</div><div class="kpi-value" style="color:#4ade80">+${fc.skill_vs_seasonal_naive_pct}%</div><div class="kpi-sub">sMAPE ${champRow.mean_smape_pct ?? "-"}%</div></div>
      <div class="card"><div class="kpi-label">未来 28 天预测 GMV</div><div class="kpi-value">${fmtBRL(totalFc)}</div><div class="kpi-sub">含经验 80% 预测置信区间</div></div>
      <div class="card"><div class="kpi-label">地理覆盖网格 / 跨州走廊</div><div class="kpi-value">${geo.heat_grid.length} / ${geo.flows.length}</div><div class="kpi-sub">1°×1° 经纬度履约热力网格</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>📈 历史日度 GMV 与未来 28 天预测（80% 置信带）</h3>
        <div class="chart-wrap"><canvas id="fc-line-chart"></canvas></div>
      </div>
      <div class="card">
        <h3>🗺️ 巴西买家经纬度物流延迟热力分布（气泡大小=单量，色标=延迟率）</h3>
        <div class="chart-wrap"><canvas id="geo-scatter-chart"></canvas></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>🏆 时序预测滚动回测排行榜（4-Fold Rolling Origin）</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>模型</th><th>平均 sMAPE (%)</th><th>平均 MAPE (%)</th><th>平均 MAE (BRL)</th></tr></thead>
            <tbody>
              ${(fc.backtest || []).map(b => `
                <tr>
                  <td><b>${b.model}</b>${b.model === fc.champion ? ' <span class="badge badge-low">Champion</span>' : ""}</td>
                  <td>${b.mean_smape_pct}%</td>
                  <td>${b.mean_mape_pct}%</td>
                  <td>${fmtBRL(b.mean_mae)}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>🚛 跨州核心物流走廊延迟瓶颈 Top 15（卖家州 → 买家州）</h3>
        <div class="table-scroll">
          <table>
            <thead><tr><th>走廊</th><th>订单量</th><th>均运费</th><th>均送达 (天)</th><th>延迟率</th><th>均评分</th></tr></thead>
            <tbody>
              ${(geo.flows || []).slice(0, 15).map(c => `
                <tr>
                  <td><b>${c.origin} → ${c.destination}</b></td>
                  <td>${fmtNum(c.orders)}</td>
                  <td>${fmtBRL(c.avg_freight)}</td>
                  <td>${c.avg_delivery_days}d</td>
                  <td style="color:${c.delay_rate_pct > 12 ? "#f87171" : "#fbbf24"}">${c.delay_rate_pct}%</td>
                  <td>${c.avg_review} ★</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  const hist = (fc.history || []).slice(-60);
  const fpts = fc.forecast || [];
  const labels = [...hist.map(h => h.date), ...fpts.map(p => p.date)];
  const histVals = [...hist.map(h => h.value), ...fpts.map(() => null)];
  const predVals = [...hist.map(() => null), ...fpts.map(p => p.value)];
  const hiVals = [...hist.map(() => null), ...fpts.map(p => p.upper_80)];
  const loVals = [...hist.map(() => null), ...fpts.map(p => p.lower_80)];

  renderChart("fc-line-chart", {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "历史实际 GMV", data: histVals, borderColor: "#38bdf8", borderWidth: 2, pointRadius: 1.5 },
        { label: "28天点预测", data: predVals, borderColor: "#4ade80", borderWidth: 2.2, borderDash: [5, 4], pointRadius: 2 },
        { label: "80% 上界", data: hiVals, borderColor: "rgba(74,222,128,0.3)", backgroundColor: "rgba(74,222,128,0.12)", fill: "+1", pointRadius: 0 },
        { label: "80% 下界", data: loVals, borderColor: "rgba(74,222,128,0.3)", pointRadius: 0 },
      ],
    },
  });

  const pts = (geo.heat_grid || []).map(g => ({
    x: g.lng,
    y: g.lat,
    r: Math.max(3, Math.min(18, Math.sqrt(g.orders) * 0.25)),
    delay: g.delay_rate_pct,
    orders: g.orders,
  }));
  renderChart("geo-scatter-chart", {
    type: "bubble",
    data: {
      datasets: [{
        label: "地理网格 (经度 vs 纬度)",
        data: pts,
        backgroundColor: pts.map(p => p.delay > 15 ? "rgba(239,68,68,0.75)" : p.delay > 8 ? "rgba(245,158,11,0.72)" : "rgba(56,189,248,0.65)"),
      }],
    },
    options: {
      plugins: {
        tooltip: {
          callbacks: {
            label: ctx => {
              const p = ctx.raw;
              return `(${p.x.toFixed(1)}, ${p.y.toFixed(1)}) 订单:${p.orders} 延迟:${p.delay}%`;
            },
          },
        },
      },
      scales: {
        x: { title: { display: true, text: "经度 Longitude", color: "#94a3b8" }, ticks: { color: "#94a3b8" } },
        y: { title: { display: true, text: "纬度 Latitude", color: "#94a3b8" }, ticks: { color: "#94a3b8" } },
      },
    },
  });
}
