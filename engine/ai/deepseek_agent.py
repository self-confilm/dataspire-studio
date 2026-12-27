"""DeepSeek AI Analyst v3: 8-tool Function Calling, Self-Healing NL2SQL, SSE Streaming & Report AI."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Iterator, List, Optional

from engine.ai.nl2sql import NL2SQLEngine
from engine.ai.tools_registry import DEEPSEEK_TOOLS_SPEC, dispatch_tool
from engine.warehouse import Warehouse

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover
    OpenAI = None  # type: ignore

SYSTEM_PROMPT = (
    "你是 DataSpire Studio v3 的首席数据科学家与商业增长架构师，精通 SQLite SQL、因果推断、需求预测与风险建模。"
    "可调用 8 个数仓/算法工具自主查询 Olist 10 万级 9 表电商数仓与实证模型结果。\n"
    "要求：1. 严禁编造数字，一切结论以工具返回为准；2. 明确区分相关性与因果证据；3. 给出可量化 ROI 的落地建议。"
)


class DeepSeekAnalyst:
    """DeepSeek API agent with 8 tools, self-healing NL2SQL, SSE streaming & offline fallback."""

    def __init__(self, wh: Warehouse, api_key: Optional[str] = None, base_url: Optional[str] = None, model: Optional[str] = None) -> None:
        self.wh = wh
        self.api_key = (api_key or os.environ.get("DEEPSEEK_API_KEY", "")).strip()
        self.base_url = (base_url or os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")).strip()
        self.model = (model or os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")).strip()
        self.nl2sql = NL2SQLEngine(wh)

    def _resolve_client(self, api_key_override: Optional[str] = None, model_override: Optional[str] = None):
        key = (api_key_override or self.api_key).strip()
        mdl = (model_override or self.model).strip()
        live = bool(key and key != "your_deepseek_api_key_here" and OpenAI is not None)
        return (OpenAI(api_key=key, base_url=self.base_url, timeout=45.0) if live else None), mdl

    def is_live_enabled(self) -> bool:
        return self._resolve_client()[0] is not None

    def _dispatch_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return dispatch_tool(self.wh, name, arguments)

    def text_to_sql(self, question: str, api_key_override: Optional[str] = None, model_override: Optional[str] = None, max_retries: int = 3, limit: int = 100) -> Dict[str, Any]:
        client, mdl = self._resolve_client(api_key_override, model_override)
        if client is None:
            return self.nl2sql.generate_and_execute(question, llm_caller=None, max_retries=max_retries, limit=limit)
        def _call(msgs: List[Dict[str, str]]) -> str:
            resp = client.chat.completions.create(model=mdl, messages=msgs, temperature=0.0)
            return resp.choices[0].message.content or ""
        try:
            return self.nl2sql.generate_and_execute(question, llm_caller=_call, max_retries=max_retries, limit=limit)
        except Exception as exc:
            fb = self.nl2sql.generate_and_execute(question, llm_caller=None, limit=limit)
            fb["api_error"] = str(exc)
            return fb

    def ask(self, question: str, api_key_override: Optional[str] = None, model_override: Optional[str] = None, max_tool_rounds: int = 4) -> Dict[str, Any]:
        t0 = time.perf_counter()
        client, mdl = self._resolve_client(api_key_override, model_override)
        if client is None:
            return self._offline_grounded_answer(question, t0)
        messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
        trace: List[Dict[str, Any]] = []
        try:
            for _ in range(max_tool_rounds):
                resp = client.chat.completions.create(model=mdl, messages=messages, tools=DEEPSEEK_TOOLS_SPEC, tool_choice="auto", temperature=0.2)
                msg = resp.choices[0].message
                tcs = getattr(msg, "tool_calls", None) or []
                if not tcs:
                    return {"mode": "deepseek_live", "model": mdl, "answer": msg.content or "", "tool_trace": trace, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
                messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [{"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}} for tc in tcs]})
                for tc in tcs:
                    args = json.loads(tc.function.arguments or "{}") if tc.function.arguments else {}
                    res = self._dispatch_tool(tc.function.name, args)
                    trace.append({"tool": tc.function.name, "arguments": args, "row_count": res.get("row_count") if isinstance(res, dict) else None})
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(res, ensure_ascii=False)[:7000]})
            fin = client.chat.completions.create(model=mdl, messages=messages, temperature=0.2)
            return {"mode": "deepseek_live", "model": mdl, "answer": fin.choices[0].message.content or "", "tool_trace": trace, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
        except Exception as exc:
            fb = self._offline_grounded_answer(question, t0)
            fb["mode"], fb["api_error"] = "fallback_after_api_error", str(exc)
            return fb

    def stream_ask(self, question: str, api_key_override: Optional[str] = None, model_override: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """Yield SSE-ready events: meta, tool_start, tool_result, delta, done."""
        t0 = time.perf_counter()
        client, mdl = self._resolve_client(api_key_override, model_override)
        if client is None:
            res = self._offline_grounded_answer(question, t0)
            yield {"event": "meta", "data": {"mode": res["mode"], "model": res["model"]}}
            for tr in res["tool_trace"]:
                yield {"event": "tool_result", "data": tr}
            text = res["answer"]
            for i in range(0, len(text), 48):
                yield {"event": "delta", "data": {"text": text[i : i + 48]}}
            yield {"event": "done", "data": {"elapsed_ms": res["elapsed_ms"], "mode": res["mode"]}}
            return

        yield {"event": "meta", "data": {"mode": "deepseek_live_stream", "model": mdl}}
        messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
        try:
            for _ in range(3):
                resp = client.chat.completions.create(model=mdl, messages=messages, tools=DEEPSEEK_TOOLS_SPEC, tool_choice="auto", temperature=0.2)
                msg = resp.choices[0].message
                tcs = getattr(msg, "tool_calls", None) or []
                if not tcs:
                    break
                messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [{"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}} for tc in tcs]})
                for tc in tcs:
                    args = json.loads(tc.function.arguments or "{}") if tc.function.arguments else {}
                    yield {"event": "tool_start", "data": {"tool": tc.function.name, "arguments": args}}
                    r = self._dispatch_tool(tc.function.name, args)
                    yield {"event": "tool_result", "data": {"tool": tc.function.name, "row_count": r.get("row_count") if isinstance(r, dict) else None}}
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(r, ensure_ascii=False)[:7000]})
            stream = client.chat.completions.create(model=mdl, messages=messages, temperature=0.2, stream=True)
            for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield {"event": "delta", "data": {"text": delta}}
            yield {"event": "done", "data": {"elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2), "mode": "deepseek_live_stream"}}
        except Exception as exc:
            fb = self._offline_grounded_answer(question, t0)
            yield {"event": "delta", "data": {"text": f"\n[API 异常已降级离线模式: {exc}]\n\n" + fb["answer"]}}
            yield {"event": "done", "data": {"elapsed_ms": fb["elapsed_ms"], "mode": "fallback_after_api_error"}}

    def generate_executive_narrative(self, summary_ctx: Dict[str, Any], api_key_override: Optional[str] = None) -> Dict[str, Any]:
        client, mdl = self._resolve_client(api_key_override)
        if client is not None:
            try:
                prompt = "基于以下 Olist 电商数仓与因果/预测/风控实证指标 JSON，撰写 300-450 字高管级商业诊断与行动建议（Markdown）：\n" + json.dumps(summary_ctx, ensure_ascii=False)[:6000]
                resp = client.chat.completions.create(model=mdl, messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}], temperature=0.3)
                return {"mode": "deepseek_live", "model": mdl, "narrative_md": resp.choices[0].message.content or ""}
            except Exception:
                pass
        kpi, causal, elast = summary_ctx.get("kpi", {}), summary_ctx.get("causal", {}), summary_ctx.get("elasticity", {})
        aipw = causal.get("sla_breach_aipw_uplift", {})
        did = causal.get("correios_crisis_did", {})
        pooled = elast.get("pooled", {})
        md = (
            f"### AI 商业诊断总评（离线实证合成）\n\n"
            f"- **规模与履约基本盘**：全仓覆盖 **{kpi.get('total_orders', 0):,}** 笔订单，GMV **R$ {kpi.get('total_gmv_brl', 0):,.2f}**，整体延迟率 **{kpi.get('delay_rate_pct', 0)}%**。\n"
            f"- **因果证据三角验证**：双重稳健 AIPW 显示履约违约导致差评率因果上升 **+{aipw.get('aipw_ate_pp', 0)} pp**；"
            f"2018-02..03 Correios 跨州危机 DID（平行趋势检验 `p={did.get('pre_trend_placebo_p_value', 0)}`）进一步证实延迟上升 **+{did.get('delay_rate_did_pp', 0)} pp**、差评上升 **+{did.get('low_review_did_pp', 0)} pp**。\n"
            f"- **定价与风控杠杆**：双向固定效应需求价格弹性为 **{pooled.get('elasticity', 0)}**（缺乏弹性区间），优先以履约提速而非普惠降价提升留存。"
        )
        return {"mode": "offline_sql_grounded", "model": "sql-grounded-synthesizer", "narrative_md": md}

    def _offline_grounded_answer(self, question: str, t0: float) -> Dict[str, Any]:
        kpi = self._dispatch_tool("get_executive_kpi_snapshot", {})
        top_cats = self.wh.query_records("SELECT category, order_count, revenue, delay_rate_pct, avg_review_score FROM dws_category_perf ORDER BY revenue DESC LIMIT 5")
        cat_lines = "\n".join(f"- **{c['category']}**：营收 R$ {c['revenue']:,.0f}（{c['order_count']:,} 单），延迟率 {c['delay_rate_pct']}%，均分 {c['avg_review_score']}" for c in top_cats)
        answer = (
            f"### DataSpire v3 数仓实证分析（离线引擎模式）\n\n"
            f"> 当前未配置 `DEEPSEEK_API_KEY`，已切换数仓 SQL 实证模式；配置后可激活 8 工具 Function Calling 与流式归因。\n\n"
            f"针对「{question}」：\n"
            f"1. **经营大盘**：累计 **{kpi['total_orders']:,}** 单、**{kpi['unique_customers']:,}** 位买家，总 GMV **R$ {kpi['total_gmv_brl']:,.2f}**，客单价 **R$ {kpi['avg_order_value_brl']:.2f}**。\n"
            f"2. **履约与口碑**：平均送达 **{kpi['avg_delivery_days']} 天**，延迟率 **{kpi['delay_rate_pct']}%**，差评率 **{kpi['low_review_rate_pct']}%**。\n"
            f"3. **Top 5 核心品类**：\n{cat_lines}"
        )
        return {"mode": "offline_sql_grounded", "model": "sql-grounded-synthesizer", "answer": answer, "tool_trace": [{"tool": "get_executive_kpi_snapshot", "arguments": {}, "row_count": 1}, {"tool": "dws_category_perf_top5", "arguments": {}, "row_count": len(top_cats)}], "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
