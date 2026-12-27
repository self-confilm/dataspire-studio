# DataSpire Studio v3 — 全链路电商增长分析与实时决策智能平台

基于真实公开 **Olist Brazilian E-Commerce 9 表数据集**（99,441 笔订单 / 112,650 订单项 / 94,990 独立买家）构建的企业级 **Python + SQL + 机器学习/因果推断 + DeepSeek AI** 全栈数据分析与实时决策平台。

## 核心架构升级（v3.0）

| 模块层 | 核心能力 | 关键文件 |
|---|---|---|
| **SQL 分层数仓** | ODS(9表) → DWD(2事实表) → DWS(5汇总表) → ADS(4视图) → `ml_order_features` 点在时刻特征表 + 15 条语义查询 + 只读安全沙箱 | `sql/01..04*.sql`, `engine/warehouse.py`, `engine/etl.py` |
| **无泄漏风控与 SHAP** | `merge_asof(..., allow_exact_matches=False)` 严格杜绝未来泄漏；时间切分（Train / Val / Test）；LogReg vs HistGBDT vs LightGBM 多模型对比；5-Fold OOF Platt 校准；Linear/TreeSHAP 全局+局部解释 | `engine/ml/features.py`, `engine/ml/training.py`, `engine/ml/decision_engine.py` |
| **高阶统计与因果** | 4-Fold 滚动回测需求预测（80% 经验置信带）；跨品类关联规则；1°×1° 巴西地理热力与跨州走廊；双向固定效应（SKU+月）聚类稳健价格弹性；双重稳健 AIPW/CATE + 2018 Correios 危机准实验 DID | `engine/analytics/{forecasting,basket,geo,elasticity,causal}.py` |
| **DeepSeek AI 引擎** | 8 工具 Function Calling；自愈式 NL2SQL（SQLite 报错自动重试 3 次）；SSE 实时流式推送；AI 商业诊断报告生成；无 Key 自动无缝降级数仓实证模式 | `engine/ai/{tools_registry,nl2sql,deepseek_agent}.py` |
| **全栈服务与工程化** | FastAPI + WebSocket 实时订单流 + 8 视图现代暗色 SPA + `X-Request-ID` 结构化日志 + YAML 配置中心 + 统一 CLI + Docker/Compose + GitHub Actions CI | `server/`, `web/`, `engine/{cli,observability}.py`, `Dockerfile` |

## 实证基准指标（基于真实 99,441 订单全量跑通）

- **数仓质量**：邮编前导零修复后地理坐标匹配率由 48.79% 提升至 **98.72%**，ETL 质量评分 **100.0%**。
- **无泄漏风控模型（时间外测试集 2018-04..09）**：
  - 冠军 `logistic_regression`：**ROC-AUC = 0.6386**，**PR-AUC = 0.2387**，**Top-Decile Lift = 2.476x**，5-Fold OOF Platt 校准 **ECE = 0.0578**、**Brier = 0.1012**（`LinearExplainer` 原生 SHAP）。
  - 正则化 `lightgbm`：ROC-AUC = 0.6217，PR-AUC = 0.2296，Top-Decile Lift = 2.258x。
- **因果推断三角验证**：
  - **AIPW 双重稳健 ATE**：履约违约导致差评率因果上升 **+47.85 pp**（95% CI `[46.22, 49.49]`，可防相对风险降幅 **84.0%**）。
  - **2018-02..03 Correios 跨州危机 DID**：平行趋势安慰剂检验（Jan vs Dec）`p = 0.1333`（**PASS**），危机导致长途跨州延迟率上升 **+12.20 pp**、差评率上升 **+6.62 pp**（`p < 0.0001`）。
- **价格弹性与预测**：
  - **双向固定效应价格弹性**：覆盖 3,299 SKU / 17,124 条月度观测，合并弹性 **-0.743**（95% CI `[-0.854, -0.632]`，聚类稳健 SE = 0.057）。
  - **需求预测（4-Fold 滚动回测）**：订单量冠军 `ridge_calendar`（sMAPE 24.95%，较季节朴素基线 **+10.67% Skill**）；GMV 冠军 `holt_winters`。

## 快速启动

```powershell
# 1. 一键运行（自动建库、训模、启动 8765 端口 SPA）
.\scripts\bootstrap_and_run.ps1

# 2. 统一 CLI
.\.venv\Scripts\python.exe -m engine.cli status
.\.venv\Scripts\python.exe -m engine.cli etl
.\.venv\Scripts\python.exe -m engine.cli train
.\.venv\Scripts\python.exe -m engine.cli report
.\.venv\Scripts\python.exe -m engine.cli serve --port 8765

# 3. 运行全套自动化验证
.\scripts\verify_project.ps1
```

### Docker 启动

```bash
cp .env.example .env  # 可选填入 DEEPSEEK_API_KEY
docker compose up --build
```
