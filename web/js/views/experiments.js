import { apiGet, apiPost, fmtBRL } from "../api.js";
import { renderChart } from "../charts.js";

export async function renderExperiments(container) {
  const attr = await apiGet("/api/analytics/attribution?base_month=2017-10&target_month=2017-11");

  container.innerHTML = `
    <div class="card" style="margin-bottom:18px">
      <h3>
        <span>GMV 环比增量方差归因拆解 (Shapley 量价分解：订单量效应 vs 客单价效应)</span>
        <span style="display:flex;gap:8px;align-items:center">
          <input id="attr-base" value="2017-10" style="width:92px;background:#18233c;color:#e2e8f0;border:1px solid #24324d;padding:5px 8px;border-radius:6px" />
          <span>→</span>
          <input id="attr-target" value="2017-11" style="width:92px;background:#18233c;color:#e2e8f0;border:1px solid #24324d;padding:5px 8px;border-radius:6px" />
          <button class="btn-secondary" id="btn-run-attr">重新拆解</button>
        </span>
      </h3>
      <div class="kpi-grid" id="attr-kpis"></div>
      <div class="grid-2">
        <div class="chart-wrap"><canvas id="chart-attr-cats"></canvas></div>
        <div class="table-scroll" id="attr-table"></div>
      </div>
    </div>

    <div class="card">
      <h3>A/B 实验统计检验与净 ROI 决策台 (频率学派 Z 检验 + 贝叶斯 Beta-Binomial)</h3>
      <div class="form-grid">
        <div class="field"><label>对照组访客数</label><input id="ab-nc" type="number" value="25000" /></div>
        <div class="field"><label>对照组转化数</label><input id="ab-xc" type="number" value="850" /></div>
        <div class="field"><label>实验组访客数</label><input id="ab-nv" type="number" value="25000" /></div>
        <div class="field"><label>实验组转化数</label><input id="ab-xv" type="number" value="965" /></div>
        <div class="field"><label>对照组客单 (BRL)</label><input id="ab-ac" type="number" value="155" /></div>
        <div class="field"><label>实验组客单 (BRL)</label><input id="ab-av" type="number" value="162" /></div>
        <div class="field"><label>单单补贴成本 (BRL)</label><input id="ab-cost" type="number" value="6" /></div>
      </div>
      <button class="btn" id="btn-run-ab">运行 A/B 检验与 ROI 评估</button>
      <div id="ab-result" style="margin-top:16px"></div>
    </div>
  `;

  const paintAttr = (res) => {
    const s = res.summary;
    document.getElementById("attr-kpis").innerHTML = `
      <div class="card"><div class="kpi-label">${res.base_month} → ${res.target_month} GMV 增量</div><div class="kpi-value">${fmtBRL(s.total_delta)}</div><div class="kpi-sub">增速 ${s.growth_pct}%</div></div>
      <div class="card"><div class="kpi-label">订单量驱动效应 (Volume)</div><div class="kpi-value" style="color:#38bdf8">${fmtBRL(s.volume_effect_brl)}</div><div class="kpi-sub">贡献占比 ${s.volume_share_pct}%</div></div>
      <div class="card"><div class="kpi-label">客单价驱动效应 (AOV)</div><div class="kpi-value" style="color:#818cf8">${fmtBRL(s.aov_effect_brl)}</div><div class="kpi-sub">贡献占比 ${s.aov_share_pct}%</div></div>
    `;
    renderChart("chart-attr-cats", {
      type: "bar",
      data: {
        labels: res.top_positive_categories.map(c => c.category),
        datasets: [{ label: "品类 GMV 增量 (BRL)", data: res.top_positive_categories.map(c => c.gmv_delta), backgroundColor: "#22c55e" }],
      },
      options: { indexAxis: "y" },
    });
    document.getElementById("attr-table").innerHTML = `
      <table>
        <thead><tr><th>Top 增长品类</th><th>基期 GMV</th><th>目标期 GMV</th><th>增量</th><th>贡献占比</th></tr></thead>
        <tbody>
          ${res.top_positive_categories.map(c => `
            <tr><td><b>${c.category}</b></td><td>${fmtBRL(c.base_gmv)}</td><td>${fmtBRL(c.target_gmv)}</td><td style="color:#4ade80">+${fmtBRL(c.gmv_delta)}</td><td>${c.contribution_pct}%</td></tr>`).join("")}
        </tbody>
      </table>`;
  };

  paintAttr(attr);
  document.getElementById("btn-run-attr").addEventListener("click", async () => {
    const b = document.getElementById("attr-base").value.trim();
    const t = document.getElementById("attr-target").value.trim();
    paintAttr(await apiGet(`/api/analytics/attribution?base_month=${b}&target_month=${t}`));
  });

  const runAB = async () => {
    const res = await apiPost("/api/analytics/ab-test", {
      control_visitors: +document.getElementById("ab-nc").value,
      control_conversions: +document.getElementById("ab-xc").value,
      variant_visitors: +document.getElementById("ab-nv").value,
      variant_conversions: +document.getElementById("ab-xv").value,
      control_avg_order_value: +document.getElementById("ab-ac").value,
      variant_avg_order_value: +document.getElementById("ab-av").value,
      subsidy_cost_per_order: +document.getElementById("ab-cost").value,
    });
    document.getElementById("ab-result").innerHTML = `
      <div class="kpi-grid">
        <div class="card"><div class="kpi-label">转化率对比 (A vs B)</div><div class="kpi-value">${res.control_rate_pct}% → ${res.variant_rate_pct}%</div><div class="kpi-sub">相对提升 ${res.relative_lift_pct}% (p=${res.p_value})</div></div>
        <div class="card"><div class="kpi-label">贝叶斯胜出概率 P(B&gt;A)</div><div class="kpi-value" style="color:#38bdf8">${res.bayesian_prob_variant_better_pct}%</div><div class="kpi-sub">统计功效 Power: ${res.statistical_power_pct}%</div></div>
        <div class="card"><div class="kpi-label">10 万访客净增量收益</div><div class="kpi-value" style="color:${res.projected_100k_visitors_net_brl >= 0 ? '#4ade80' : '#f87171'}">${fmtBRL(res.projected_100k_visitors_net_brl)}</div><div class="kpi-sub">单访客净 RPV 变化: R$ ${res.rpv_delta_brl}</div></div>
        <div class="card"><div class="kpi-label">决策建议</div><div class="kpi-value" style="font-size:15px">${res.verdict}</div><div class="kpi-sub">${res.verdict_cn}</div></div>
      </div>`;
  };
  document.getElementById("btn-run-ab").addEventListener("click", runAB);
  runAB();
}
