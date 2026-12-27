import { apiGet, apiPost, fmtNum } from "../api.js";

function renderTable(wrap, res) {
  wrap.innerHTML = `
    <table>
      <thead><tr>${res.columns.map(c => `<th>${c}</th>`).join("")}</tr></thead>
      <tbody>${res.rows.map(r => `<tr>${res.columns.map(c => `<td>${r[c] ?? ""}</td>`).join("")}</tr>`).join("")}</tbody>
    </table>`;
}

export async function renderSqlAndAi(container) {
  const [presetsRes, schemaRes] = await Promise.all([apiGet("/api/sql/presets"), apiGet("/api/sql/schema")]);
  const presets = presetsRes.presets || [];

  container.innerHTML = `
    <div class="grid-2">
      <div class="card">
        <h3>
          <span>🗄️ 只读 SQL 分析工作台 &amp; NL2SQL 自愈</span>
          <select id="sql-preset-select" style="max-width:250px;background:#18233c;color:#e2e8f0;border:1px solid #24324d;padding:5px 8px;border-radius:6px">
            ${presets.map((p, i) => `<option value="${i}">${p.name} — ${p.description.slice(0, 20)}</option>`).join("")}
          </select>
        </h3>
        <div style="display:flex;gap:8px;margin-bottom:8px">
          <input id="nl2sql-input" style="flex:1;background:#0f172a;color:#e2e8f0;border:1px solid #24324d;padding:7px 10px;border-radius:6px" placeholder="用自然语言问数仓，例如：哪个州的物流延迟率最高？" />
          <button class="btn" id="btn-nl2sql">✨ NL2SQL 自愈生成</button>
        </div>
        <textarea id="sql-input" class="sql-editor">${presets[0]?.sql || "SELECT * FROM vw_monthly_kpi LIMIT 20"}</textarea>
        <div style="display:flex;gap:10px;align-items:center;margin-top:10px">
          <button class="btn" id="btn-exec-sql">▶ 运行 SQL</button>
          <span id="sql-meta" style="font-size:12px;color:#94a3b8"></span>
        </div>
        <div class="table-scroll" id="sql-result-wrap" style="margin-top:12px"></div>
      </div>

      <div class="card">
        <h3>🧠 DeepSeek AI 商业分析师 (8 工具 + SSE 流式输出)</h3>
        <div class="form-grid" style="margin-bottom:10px">
          <div class="field"><label>DeepSeek API Key (留空用 .env 或离线引擎)</label><input id="ds-key" type="password" placeholder="sk-... (可选)" /></div>
          <div class="field">
            <label>模型选择</label>
            <select id="ds-model">
              <option value="deepseek-chat" selected>deepseek-chat (8 工具 Function Calling)</option>
              <option value="deepseek-reasoner">deepseek-reasoner (深度推理)</option>
            </select>
          </div>
        </div>
        <div class="field" style="margin-bottom:10px">
          <label>向 DeepSeek 提问（支持自主查数仓、因果 DID、需求预测与风控模型）</label>
          <textarea id="ds-question" style="min-height:70px">请结合因果推断 DID 与价格弹性结果，分析为什么应优先优化跨州履约而不是全平台降价。</textarea>
        </div>
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px">
          <button class="btn" id="btn-stream-ds">⚡ 流式分析 (SSE)</button>
          <button class="btn" id="btn-ask-ds" style="background:#334155">🚀 标准问答</button>
          <span id="ds-status" style="font-size:12px;color:#94a3b8"></span>
        </div>
        <div id="ds-answer" class="ai-answer">点击上方「流式分析 (SSE)」体验实时 Token 推送与工具链轨迹。</div>
      </div>
    </div>

    <div class="card">
      <h3>📚 数仓元数据目录 (ODS / DWD / DWS / ADS / ML 特征表)</h3>
      <div class="table-scroll">
        <table>
          <thead><tr><th>层级</th><th>对象名</th><th>类型</th><th>记录数</th><th>主要字段</th></tr></thead>
          <tbody>
            ${schemaRes.objects.map(o => `
              <tr>
                <td><span class="badge badge-low">${o.layer}</span></td>
                <td><code>${o.name}</code></td><td>${o.type}</td><td>${fmtNum(o.row_count)}</td>
                <td style="font-size:11.5px;color:#94a3b8">${o.columns.slice(0, 8).map(c => c.name).join(", ")}${o.columns.length > 8 ? " ..." : ""}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  const metaEl = document.getElementById("sql-meta");
  const wrap = document.getElementById("sql-result-wrap");
  const runSql = async () => {
    metaEl.textContent = "查询中...";
    try {
      const res = await apiPost("/api/sql/execute", { sql: document.getElementById("sql-input").value, limit: 100 });
      metaEl.textContent = `返回 ${res.row_count} 行 · ${res.elapsed_ms} ms · Hash ${res.query_hash}`;
      renderTable(wrap, res);
    } catch (err) {
      metaEl.textContent = `拦截/报错: ${err.message}`;
      wrap.innerHTML = `<div style="color:#f87171;padding:10px">${err.message}</div>`;
    }
  };

  document.getElementById("sql-preset-select").addEventListener("change", e => {
    const p = presets[+e.target.value];
    if (p) { document.getElementById("sql-input").value = p.sql; runSql(); }
  });
  document.getElementById("btn-exec-sql").addEventListener("click", runSql);
  document.getElementById("btn-nl2sql").addEventListener("click", async () => {
    const q = document.getElementById("nl2sql-input").value.trim() || "哪个州的物流延迟率最高？";
    metaEl.textContent = "NL2SQL 生成与沙箱验证中...";
    try {
      const res = await apiPost("/api/ai/text2sql", { question: q, api_key: document.getElementById("ds-key").value.trim() || null, model: document.getElementById("ds-model").value });
      document.getElementById("sql-input").value = res.sql || "";
      metaEl.textContent = `${res.mode} · 尝试 ${res.attempts.length} 次${res.healed ? " (自动自愈✓)" : ""} · ${res.elapsed_ms}ms`;
      if (res.result) renderTable(wrap, res.result);
    } catch (err) { metaEl.textContent = `NL2SQL 失败: ${err.message}`; }
  });
  runSql();

  const status = document.getElementById("ds-status");
  const box = document.getElementById("ds-answer");
  const getReq = () => ({ question: document.getElementById("ds-question").value, api_key: document.getElementById("ds-key").value.trim() || null, model: document.getElementById("ds-model").value });

  document.getElementById("btn-ask-ds").addEventListener("click", async () => {
    status.textContent = "DeepSeek 正在调用工具分析...";
    try {
      const res = await apiPost("/api/ai/ask", getReq());
      status.textContent = `${res.mode} | ${res.model} | ${res.elapsed_ms}ms | 工具: ${(res.tool_trace || []).map(t => t.tool).join(" → ") || "无"}`;
      box.textContent = res.answer;
    } catch (err) { status.textContent = `失败: ${err.message}`; }
  });

  document.getElementById("btn-stream-ds").addEventListener("click", async () => {
    status.textContent = "SSE 流式连接中...";
    box.textContent = "";
    const tools = [];
    try {
      const resp = await fetch("/api/ai/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(getReq()) });
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop() || "";
        for (const f of frames) {
          const ev = (f.match(/^event:\s*(.+)$/m) || [])[1];
          const raw = (f.match(/^data:\s*(.+)$/m) || [])[1];
          if (!raw) continue;
          const data = JSON.parse(raw);
          if (ev === "delta") box.textContent += data.text || "";
          if (ev === "tool_result") tools.push(data.tool);
          if (ev === "done") status.textContent = `SSE 完成 (${data.mode}) · ${data.elapsed_ms}ms · 工具: ${tools.join(" → ") || "无"}`;
        }
      }
    } catch (err) { status.textContent = `流式失败: ${err.message}`; }
  });
}
