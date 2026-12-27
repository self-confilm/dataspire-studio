import { apiGet, apiPost, fmtBRL, riskBadge } from "../api.js";
import { renderChart } from "../charts.js";

let activeWs = null;

export function closeDecisionStream() {
  if (activeWs) {
    activeWs.close();
    activeWs = null;
  }
}

export async function renderDecisionHud(container) {
  closeDecisionStream();
  const meta = await apiGet("/api/ml/model-info");

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="card"><div class="kpi-label">风控模型 ROC-AUC</div><div class="kpi-value">${meta.roc_auc}</div><div class="kpi-sub">版本: ${meta.model_version} · PR-AUC ${meta.pr_auc}</div></div>
      <div class="card"><div class="kpi-label">Top 10% 风险捕获 Lift</div><div class="kpi-value" style="color:#38bdf8">${meta.top_decile_lift}x</div><div class="kpi-sub">基准差评率: ${meta.positive_base_rate_pct}%</div></div>
      <div class="card"><div class="kpi-label">实时流已处理订单</div><div class="kpi-value" id="hud-emitted">0</div><div class="kpi-sub" id="hud-high-risk">高风险占比: 0%</div></div>
      <div class="card"><div class="kpi-label">实时引擎累计预期挽损 ROI</div><div class="kpi-value" style="color:#4ade80" id="hud-roi">R$ 0</div><div class="kpi-sub" id="hud-gmv">流式 GMV: R$ 0</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>
          <span>⚡ 实时订单流决策 HUD (WebSocket)</span>
          <span style="display:flex;gap:6px">
            <button class="btn-secondary" id="ws-play">▶ 继续</button>
            <button class="btn-secondary" id="ws-pause">⏸ 暂停</button>
            <button class="btn-secondary" id="ws-reset">↺ 重置</button>
          </span>
        </h3>
        <div class="stream-feed" id="stream-feed">
          <div class="loading-box">正在连接 /ws/telemetry 实时订单流...</div>
        </div>
      </div>

      <div class="card">
        <h3>🎯 单笔订单实时决策模拟器 (What-If + Guardrails)</h3>
        <div class="form-grid">
          <div class="field"><label>订单金额 (BRL)</label><input id="sim-val" type="number" value="380" /></div>
          <div class="field"><label>运费 (BRL)</label><input id="sim-frt" type="number" value="48" /></div>
          <div class="field"><label>预计送达天数</label><input id="sim-days" type="number" value="28" /></div>
          <div class="field"><label>商家历史延迟率 (%)</label><input id="sim-sdelay" type="number" value="26" /></div>
          <div class="field"><label>商家历史均分</label><input id="sim-srev" type="number" step="0.1" value="3.2" /></div>
          <div class="field"><label>同州履约 (1=是,0=跨州)</label><input id="sim-same" type="number" min="0" max="1" value="0" /></div>
        </div>
        <button class="btn" id="btn-sim-eval">毫秒级推理 &amp; 生成 Top-K 决策</button>
        <div id="sim-output" style="margin-top:14px"></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>模型全局 SHAP 特征重要性 (${meta.explainability_method || "SHAP"})</h3>
        <div class="chart-wrap"><canvas id="chart-feat-imp"></canvas></div>
      </div>
      <div class="card">
        <h3>v3 概率校准曲线 (Reliability Curve · ECE=${meta.ece ?? "-"})</h3>
        <div class="chart-wrap"><canvas id="chart-decile"></canvas></div>
      </div>
    </div>

    <div class="card">
      <h3>🏆 v3 无泄漏时间切分多模型对比 (LogReg vs HistGBDT vs LightGBM)</h3>
      <div class="table-scroll">
        <table>
          <thead><tr><th>模型</th><th>验证集 PR-AUC</th><th>测试集 ROC-AUC</th><th>测试集 PR-AUC</th><th>Brier</th><th>ECE</th><th>Top-Decile Lift</th></tr></thead>
          <tbody>
            ${(meta.model_comparison || []).map(c => `
              <tr>
                <td><b>${c.model}</b>${c.model === meta.champion ? ' <span class="badge badge-low">Champion</span>' : ""}</td>
                <td>${c.calibration_pr_auc}</td>
                <td>${c.test_calibrated.roc_auc}</td>
                <td>${c.test_calibrated.pr_auc}</td>
                <td>${c.test_calibrated.brier}</td>
                <td>${c.test_calibrated.ece}</td>
                <td>${c.test_calibrated.top_decile_lift}x</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  renderChart("chart-feat-imp", {
    type: "bar",
    data: {
      labels: (meta.feature_importances || []).slice(0, 12).map(f => f.feature),
      datasets: [{ label: "Mean |SHAP|", data: (meta.feature_importances || []).slice(0, 12).map(f => f.importance), backgroundColor: "#818cf8" }],
    },
    options: { indexAxis: "y" },
  });

  const rel = meta.reliability_curve || [];
  renderChart("chart-decile", {
    type: "line",
    data: {
      labels: rel.map(d => `B${d.bin}`),
      datasets: [
        { label: "校准预测风险 (%)", data: rel.map(d => d.mean_pred_pct), borderColor: "#38bdf8", tension: 0.3 },
        { label: "实际差评率 (%)", data: rel.map(d => d.observed_pct), borderColor: "#ef4444", tension: 0.3 },
      ],
    },
  });

  const runSim = async () => {
    const res = await apiPost("/api/decision/evaluate", {
      order_id: "WHAT-IF-01",
      order_value: +document.getElementById("sim-val").value,
      freight_value: +document.getElementById("sim-frt").value,
      estimated_days: +document.getElementById("sim-days").value,
      seller_delay_rate_pct: +document.getElementById("sim-sdelay").value,
      seller_avg_review: +document.getElementById("sim-srev").value,
      is_same_state: +document.getElementById("sim-same").value,
    });
    document.getElementById("sim-output").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
        <div>风险等级: ${riskBadge(res.risk_tier)} · 差评概率 <b>${(res.low_review_risk_prob * 100).toFixed(1)}%</b> · 预期损失 <b>R$ ${res.expected_loss_brl}</b></div>
        <span class="pill">${res.latency_ms} ms</span>
      </div>
      <table>
        <thead><tr><th>#</th><th>推荐决策动作</th><th>预期净 ROI</th><th>成本</th><th>护栏状态</th></tr></thead>
        <tbody>
          ${res.top_actions.map(a => `
            <tr>
              <td><b>#${a.rank}</b></td>
              <td><b>${a.label}</b><div style="font-size:11px;color:#94a3b8">${a.rationale}</div></td>
              <td style="color:${a.expected_roi_brl >= 0 ? '#4ade80' : '#f87171'}"><b>R$ ${a.expected_roi_brl}</b></td>
              <td>R$ ${a.estimated_cost_brl}</td>
              <td><span class="badge ${a.guardrail_status === 'PASS' ? 'badge-low' : 'badge-medium'}">${a.guardrail_status}</span></td>
            </tr>`).join("")}
        </tbody>
      </table>
      <div style="margin-top:8px;font-size:12px;color:#94a3b8"><b>局部 SHAP 风险归因：</b> ${(res.feature_drivers || []).slice(0, 5).map(d => `<span class="pill" style="margin-right:4px">${d}</span>`).join("")}</div>`;
  };
  document.getElementById("btn-sim-eval").addEventListener("click", runSim);
  runSim();

  document.getElementById("ws-play").onclick = () => apiPost("/api/stream/control", { action: "play" });
  document.getElementById("ws-pause").onclick = () => apiPost("/api/stream/control", { action: "pause" });
  document.getElementById("ws-reset").onclick = () => {
    apiPost("/api/stream/control", { action: "reset" });
    document.getElementById("stream-feed").innerHTML = "";
  };

  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  activeWs = new WebSocket(`${proto}//${location.host}/ws/telemetry`);
  const feed = document.getElementById("stream-feed");
  let first = true;
  activeWs.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (!msg.rolling_stats) return;
    if (first) { feed.innerHTML = ""; first = false; }
    document.getElementById("hud-emitted").textContent = msg.rolling_stats.total_emitted;
    document.getElementById("hud-high-risk").textContent = `高风险占比: ${msg.rolling_stats.high_risk_rate_pct}%`;
    document.getElementById("hud-roi").textContent = fmtBRL(msg.rolling_stats.cumulative_expected_roi_brl);
    document.getElementById("hud-gmv").textContent = `流式 GMV: ${fmtBRL(msg.rolling_stats.total_gmv_brl)}`;

    const row = document.createElement("div");
    row.className = "stream-row";
    row.innerHTML = `
      <div>
        <div><b>#${msg.seq}</b> <code>${msg.order_id}</code> · ${msg.category} · ${msg.route} · <b>R$ ${msg.order_value}</b></div>
        <div style="font-size:11.5px;color:#94a3b8">Top-1 推荐: <b style="color:#38bdf8">${msg.top_action?.label || "-"}</b> (ROI R$ ${msg.top_action?.expected_roi_brl ?? 0} · ${msg.latency_ms}ms)</div>
      </div>
      <div>${riskBadge(msg.risk_tier)} <b>${(msg.risk_prob * 100).toFixed(0)}%</b></div>`;
    feed.prepend(row);
    while (feed.children.length > 25) feed.removeChild(feed.lastChild);
  };
}
