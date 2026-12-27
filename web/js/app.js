import { apiGet } from "./api.js";
import { destroyAllCharts } from "./charts.js";
import { renderOverview } from "./views/overview.js";
import { renderCustomers } from "./views/customers.js";
import { renderOperations } from "./views/operations.js";
import { renderExperiments } from "./views/experiments.js";
import { renderForecastGeo } from "./views/forecast_geo.js";
import { renderCausalBasket } from "./views/causal_basket.js";
import { renderDecisionHud, closeDecisionStream } from "./views/decision_hud.js";
import { renderSqlAndAi } from "./views/sql_ai.js";

const VIEWS = {
  overview: { title: "经营大盘 Overview", sub: "真实公开 Olist 10 万级 9 表电商数仓 · 月度 GMV、品类帕累托与州级矩阵", fn: renderOverview },
  customers: { title: "客户分层 RFM & Cohort", sub: "K-Means 5 层客户画像 + 月度获客队列留存热力图", fn: renderCustomers },
  operations: { title: "履约漏斗 & 异常雷达", sub: "6 阶段履约漏斗 · 延迟差评归因显著性检验 · EWMA/Z-Score 时序异常检测", fn: renderOperations },
  experiments: { title: "归因拆解 & A/B 实验台", sub: "Shapley GMV 量价拆解 + 频率学派/贝叶斯 A/B 检验与净 ROI 评估", fn: renderExperiments },
  forecast_geo: { title: "需求预测 & 地理物流热力", sub: "4-Fold 滚动回测时序预测 (80% 置信带) + 巴西 1°×1° 经纬度物流延迟热力与跨州走廊", fn: renderForecastGeo },
  causal_basket: { title: "因果推断 & 价格弹性/关联", sub: "双重稳健 AIPW/CATE + 2018 Correios 危机 DID 准实验 + 双向 FE 价格弹性 + 关联规则", fn: renderCausalBasket },
  decision: { title: "实时决策 HUD & v3 风控模型", sub: "WebSocket 实时订单流 + 无泄漏多模型对比 + 概率校准 + 局部 SHAP 归因", fn: renderDecisionHud },
  sql_ai: { title: "SQL 工作台 & DeepSeek AI", sub: "只读安全沙箱 + 自愈式 NL2SQL + DeepSeek 8 工具 SSE 流式分析", fn: renderSqlAndAi },
};

async function loadView(key) {
  const cfg = VIEWS[key] || VIEWS.overview;
  closeDecisionStream();
  destroyAllCharts();

  document.querySelectorAll(".nav-item").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.view === key);
  });
  document.getElementById("page-title").textContent = cfg.title;
  document.getElementById("page-subtitle").textContent = cfg.sub;
  const container = document.getElementById("view-container");
  container.innerHTML = `<div class="loading-box">正在计算与渲染 ${cfg.title}...</div>`;

  try {
    await cfg.fn(container);
  } catch (err) {
    container.innerHTML = `<div class="card" style="color:#f87171">加载失败：${err.message}</div>`;
  }
}

async function initHealth() {
  try {
    const h = await apiGet("/api/overview/health");
    const badge = document.getElementById("health-badge");
    const text = document.getElementById("health-text");
    if (h.status === "ok") {
      badge.classList.add("ok");
      text.textContent = `数仓在线 · ${h.latest_etl?.total_orders?.toLocaleString() || ""} 单`;
    } else {
      text.textContent = "数仓未初始化";
    }
    document.getElementById("topbar-meta").innerHTML = `
      <span class="pill">Schema v${h.schema_version}</span>
      <span class="pill">DeepSeek: ${h.deepseek_live_configured ? "Live API" : "SQL 离线模式"}</span>
    `;
  } catch {
    document.getElementById("health-text").textContent = "API 连接失败";
  }
}

document.getElementById("nav-menu").addEventListener("click", (e) => {
  const btn = e.target.closest(".nav-item");
  if (btn) loadView(btn.dataset.view);
});

document.getElementById("btn-export-report").addEventListener("click", () => {
  window.open("/api/reports/latest/html", "_blank");
});

initHealth();
loadView("overview");
