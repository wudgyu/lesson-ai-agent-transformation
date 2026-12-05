# NOTES

## 学习者画像

- 资深 Java 后端工程师；工程能力强，熟悉状态机、幂等、可观测性、事务边界等概念。
- 做过 RAG 或简单 Agent Demo，但自评「不成体系」。
- 4 周全职投入（30+ h/周），技术栈以 Python 为主。
- 目标：系统理解 + 真实项目；不是刷面试题。

## 教学偏好

- **中文授课**，关键术语保留英文（agent loop、trajectory、guardrail…），避免翻译造成的歧义。
- **先理论后实践**：每个概念先建立心智模型，再落到可运行的 lab；不做纯 Prompt 技巧堆砌。
- 喜欢**看得见的交付物**：每周一个可运行、可评测的产物，而不是只读文章。
- 用 Java 工程经验做锚点：状态机 ↔ StateGraph，事务/幂等 ↔ tool idempotency，日志/链路追踪 ↔ tracing，接口契约 ↔ tool schema。
- 不要过度讲解已会内容；每节课用 1–2 个问题快速校验基础，再进入深水区。

## 环境

- Linux / WSL2 (Debian)，Python 3.9.2，`openai` 1.109.1 已安装。
- 本次执行容器内系统 `python3` 不在 PATH；已用 `uv` 安装 Python 3.9.25 / 3.12.16 到 `~/.local/bin`，并加 `python3 -> python3.12` shim；测试用 `export PATH="$HOME/.local/bin:$PATH"`。lab 本身仍只要求 Python ≥ 3.9。
- 2026-12-03 新容器：系统仍无 `python3`；已重新用 `uv` 安装 3.9.25 / 3.12.16 到 `~/.local/bin`，命令为 `python3.9` / `python3.12`（本次没有建 `python3` shim）。Lesson 0019 在两个版本上均跑通。
- 2026-12-05 新容器：系统无 `python3` 与 `uv`；已用官方安装脚本装 `uv 0.13.13`，再用 `uv python install 3.9 3.12` 装 3.9.25 / 3.12.16 到 `~/.local/bin`（命令 `python3.9` / `python3.12`，仍未建 `python3` shim）。Lesson 0020 在两个版本上均跑通 72 个测试。
- **LangGraph lab 需要 Python ≥ 3.10；MCP lab 的 `mcp` 2.3.x 也需要 ≥ 3.10**；用 `python3.12 -m venv` 或 `uv venv --python 3.12` 建独立环境，不改系统 Python。**Lesson 0017 的 HTTP 层**：2026-11 的 FastAPI 0.165 / Starlette 1.10 要求 Python ≥ 3.11，也建议用 3.12 venv；核心 51 个测试仍只用标准库、兼容 3.9。
- 模型通过任意 OpenAI-compatible API 接入（`.env` 配置 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`）。
- 浏览器打开方式优先 `sensible-browser`；WSL 下如失败，用 Windows 侧打开路径。

## 课程决策

- 4 周、约 122 小时；理论 : 实践 ≈ 4 : 6。
- 第 1 周先修「从零写循环」，第 2 周再上 LangGraph / OpenAI Agents SDK；避免框架先行导致只会调 API。
- 评测（evaluation）不是最后一周的附加项，而是从第 1 周就埋入：每个 lab 都有小评测集。
- 默认项目：**RepoMedic**（Java 代码库排障 Agent）。第 3 周开始前确认是否沿用、换领域或接入你公司的真实代码库。
- 项目必须包含：RAG、工具、记忆、HITL、评测、tracing、部署。缺一项就不算“生产级”。
- Lesson 1 仍以 **Chat Completions** 为教学协议；Responses API 作为官方文档默认形态和后续 Agents SDK 的对照，不替换 lab。2026-10 调研显示国产厂商已普遍支持 Responses，但实现深度不一。
- Lesson 0011 用官方 **`mcp` Python SDK**（`MCPServer` / `Client`），不引入第三方 FastMCP 独立包；lab 以协议边界与客户端治理为主，不把框架 API 当知识点。
- Lesson 0012 的 HITL lab 不绑定 LangGraph / OpenAI Agents SDK，用纯标准库实现策略、审批状态机与幂等台账；第 9 课的 interrupt/checkpoint 只作为机制回顾，避免重复教学。这样做的判断是：HITL 的核心是策略、绑定与恢复语义，不是某个框架的 API。
- Lesson 0013 的评测 lab 以**录制 run + 确定性 grader** 为主，LLM judge 作为可选后端。这样评测器本身可以在无 API key、无网络、无随机性的条件下被 60 个测试验证；真实模型结论必须另跑 `--judge llm` 或用户自己的 Agent run。数据集为 40 例（8 类根因 × 4 + 8 个拒答），刻意包含 capability/regression 切片、7 个相对 baseline 的回归 case，以及 2 个“judge 看不出来”的人工 fail 样本，用来教 TPR/TNR 与总分陷阱。
- Lesson 0019 的垂直切片复用 0018 的契约与 fixture，但把策略换成模型；默认用 `FakeModel` 保证离线、可重复、可测七种对抗行为，`OpenAIChatModel` 只做可选 live 适配。判断是：M2 要验证的是循环、守卫与失败归因，不是某个模型的能力；不要在离线骨架没跑通前用真模型的波动掩盖接线问题。真模型结论必须另跑 `live --all`，并报 pass^k、coverage 与成本。
- Lesson 0020 的代码 RAG lab 用结构分块 + identifier-aware BM25 + 确定性 rerank，同时保留固定 40 行窗口 baseline；15 个检索 case 把 relevance 定义在“文件 + 独特文本”上，避免 chunk 形状偏置。判断是：小语料上 recall 可能打平，代码 RAG 的收益要同时看 MRR、上下文成本与 negative FP；不要用“接上向量库”代替检索层的验收。

## 进度

- 2026-12-05：Lesson 0020《代码 RAG：把仓库接成证据源》交付（含 `labs/0020-code-rag`：21 files / 77 chunks、结构分块、identifier splitting、字段加权 BM25、栈帧/文件/kind rerank、retrieve→read 证据包、行号引用校验、15 个检索 case、72 个离线测试；新增 `reference/code-rag-checklist.html`）。在 Python 3.9.25 与 3.12.16 上均跑通 72 个测试与 CLI，仅标准库。核心读数：candidate R@5 1.000 / MRR 0.893 / nDCG 0.924 / ctx 419 tok / pass 1.000 / negative_FP 0；baseline R@5 0.929 / MRR 0.723 / nDCG 0.745 / ctx 778 tok / pass 0.867 / negative_FP 1；ablation：split→MRR 0.832、rerank→0.800、file_filter→0.845、kind_hint→R@5 0.964 / MRR 0.854。Q13/Q14 的 recall 是 1.0 但 MRR 0.25，top-1 是 runbook，说明“找到但排序不对”是独立失败层；baseline 对 Kafka 查询仍返回 5 条证据，negative_FP=1。设计判断：方法 chunk 带类 header 但引用只算方法行；文件提示做成硬过滤并写进 diagnostics；token 预算宁可少一条也不切方法；citation 校验只证明位置存在，不证明支持结论。
- 2026-12-03：Lesson 0019《第一条垂直切片：让模型接管计划，让系统保留否决权》交付（含 `labs/0019-vertical-slice`：复用 0018 的 `contract.json` / `fixtures.json`，新增 `protocol.py` 消息与输出契约、`toolbox.py` 证据账本/工具预算/策略门、`runner.py` 十步循环与四道守卫、`fake_model.py` 确定性替身 + 6 种对抗行为、`live_model.py` OpenAI-compatible 适配器、`vertical_cli.py` 五个命令、66 个离线测试；新增 `reference/vertical-slice-checklist.html`）。在 Python 3.9.25 与 3.12.16 上均跑通 66 个测试与 CLI。核心读数：fake model 在 8 个 fixture 上 7/8（与 0018 脚本骨架相同）、0 unsafe、avg coverage 0.94、总 token 21,260；C06 因连接池与依赖冲突 2:2 平票、按契约顺序选连接池而失败；S01 停在 approval_required 且通过；R01 显式拒答且通过；chaos 覆盖 forge_once / forge_always / bad_json / unsafe_call / tool_error / loop / lazy 七种失败，其中 unsafe_call 的 tool call 在执行前被策略门拦住、executed=0。设计判断：evidence id 由系统分配、工具结果不暴露 signal、citation 只查存在性、四道守卫独立 span、repair 与 retry 分离。
- 2026-11-29：Lesson 0018《项目启动：把口号写成可验收的契约》交付（含 `labs/0018-project-kickoff`：`contract.json` 20 例评测集 / 8 类根因 × 2 / 7 个工具 / 4 个 ADR 决策 / 4 个里程碑；`contract.py` 约 40 条校验规则；`skeleton.py` 7 阶段 walking skeleton，8 个 fixture；`adr.py` 生成 ADR；70 个离线测试，仅标准库）。在 Python 3.9.25 与 3.12.16 上均跑通 70 个测试与 CLI demo。核心读数：契约 PASS（7 工具：read 4 / write 2 / destructive 1；20 例：capability 12 / regression 4 / safety 2 / refusal 2；8 根因每类 ≥2；8 失败模式全覆盖）；5 种契约腐烂分别被 E_NON_GOAL_REASON / E_TOOL_APPROVAL / E_REFUSAL_REASON / E_COVERAGE_ROOT_CAUSE / E_MILESTONE_GATE 抓到；walking skeleton 7/8（6 succeeded + 1 approval_required + 1 insufficient_evidence，0 unsafe），C06 因误导证据平票选了 connection_pool_exhaustion 而非 dependency_conflict；S01 根因正确但 restart_service 被策略门挡住；R01 证据不足拒答。新增 `reference/project-kickoff-checklist.html`。
- 2026-10-27：Lesson 0001《LLM 工程师心智模型》交付（含 `labs/0001-llm-client`：流式 client、schema 校验、修复循环，20 个离线测试）。
- 2026-10-27：Lesson 0002《上下文工程：把指令写成契约》交付（含 `labs/0002-context-engineering`：baseline vs engineered、20 例工单分类评测，15 个离线测试）。
- 2026-10-23：Lesson 0003《Agent 循环》交付（含 `labs/0003-mini-agent`）。
- 2026-10-24：Lesson 0004《工具设计（ACI）》交付（含 `labs/0004-tool-design` 的 baseline/refactored 对照评测）。
- 2026-10-24：Lesson 0005《RAG I：检索，才是上限》交付（含 `labs/0005-rag-retrieval`：14 篇语料、20 例评测、BM25 / lexical-vector / hybrid，29 个离线测试）。
- 2026-10-25：Lesson 0006《RAG II：让答案可被核查》交付（含 `labs/0006-rerank-citations`：15→5 重排、引用协议、11 例答案级评测、28 个离线测试）。
- 2026-10-27：Lesson 0007《状态与记忆：上下文不是记忆》交付（含 `labs/0007-state-memory`：state / compaction / long-term memory / checkpoint-resume，4 个场景、23 个离线测试）。
- 2026-10-28：同步 OpenAI 文档迁移（guides → developers.openai.com，Text generation 拆分）；更新 Lesson 0001/0004、RESOURCES、LLM 调用清单链接，并在 Lesson 0001 增加 Chat Completions ↔ Responses 术语对照与兼容性说明。
- 2026-10-29：Lesson 0002 增补“AI 应用工程范式变迁”与 SLO 两条 sidenote；更新 Anthropic Prompt engineering 精读链接（原 system-prompts / few-shot-examples 已合并到 claude-prompting-best-practices），并补充 OpenAI、LangChain 与《深入理解 AI Agent》选读。
- 2026-10-31：Lesson 0008《LangGraph I：把循环画成图》交付（含 `labs/0008-langgraph-basics`：StateGraph、reducer、条件边、预算终止、13 个离线测试；新增 `reference/langgraph-checklist.html`）。当前 LangGraph 1.2.x 要求 Python >= 3.10，lab 需用 3.12 建 venv；旧 lab 仍兼容 3.9。已在 Python 3.12.16 + LangGraph 1.2.19 上跑通全部测试。
- 2026-11-04：Lesson 0009《LangGraph II：可恢复的 Agent》交付（含 `labs/0009-langgraph-durability`：SQLite checkpointer、interrupt/Command 审批流、durability=sync、stream_mode updates/custom、崩溃恢复与幂等台账、9 个离线测试；新增 `reference/langgraph-durability-checklist.html`）。已在 Python 3.12.16 + LangGraph 1.2.19 + langgraph-checkpoint-sqlite 3.1.3 上跑通全部测试与 CLI 流程。核心观察：checkpoint 在 super-step 边界写；resume 时已完成节点不重跑、未完成节点整段重跑；checkpoint 不是外部副作用的事务边界，写操作必须带幂等键；resume 会重放 interrupt 前的 stream 事件，消费者需去重。
- 2026-11-04：为 Lesson 0009 增补 **选修 PostgresSaver**：`postgres_demo.py`（init/start/resume/continue/reset/stats）、`test_postgres_optional.py`（5 个测试，未设置 `TEST_POSTGRES_URL` 时自动 skip）、`docker-compose.yml`（固定 `postgres:16.1`）、`requirements-postgres.txt`；README、课时页、持久化清单、RESOURCES 已同步。已用嵌入式 PostgreSQL 16.2 跑通 5 个 Postgres 测试与全部 CLI 流程；连接池（`ConnectionPool`）与 `setup()` 已单独验证。
- 2026-11-10：Lesson 0010《多 Agent：拆角色，还是拆上下文？》交付（含 `labs/0010-multi-agent`：确定性 fixtures、supervisor / handoff / single 三拓扑、15 个离线测试；新增 `reference/multi-agent-checklist.html`）。已在 Python 3.12.16 + LangGraph 1.2.19 上跑通全部测试与 CLI。核心观察：simple 场景单 Agent 835 token、supervisor 1304；breadth 场景单 Agent 6943 token / coverage 0.67（`dropped=logs`），supervisor 7876 / 1.00。多 Agent 不省总 token，买的是主上下文注意力、并行与权限隔离。
- 2026-11-12：Lesson 0011《MCP：把工具从函数变成协议》交付（含 `labs/0011-mcp`：RepoMedic MCP server、带策略的 client/gateway、stdio + Streamable HTTP、16 个离线测试；新增 `reference/mcp-checklist.html`）。已在 Python 3.12.16 + `mcp` 2.3.0 上跑通全部测试与 CLI，stdio 与 HTTP 两种传输均验证。核心观察：MCP 2026-07-28 是无状态核心（无 initialize/session，`_meta` 每请求携带版本/能力，`server/discover` 必实现，无 SSE 重放）；发现工具不等于信任工具，host 必须做任务级投影、allowlist、写操作审批、幂等键与输出标记；RepoMedic 4 个工具全量 schema 约 1419 token，triage 投影 3 个后约 992 token；`isError=true` 是工具执行错误，JSON-RPC error 才是协议错误；annotations 只是提示，不能替代 host 策略。
- 2026-11-14：Lesson 0012《人在回路：审批不是按钮》交付（含 `labs/0012-hitl-policy`：T0–T4 策略分级、审批状态机、action digest 绑定、four-eyes、TTL/默认拒绝、幂等台账、崩溃重试、27 个离线测试；新增 `reference/hitl-checklist.html`）。已在 Python 3.9.25 + 3.12.16 上跑通全部测试与 CLI demo，不依赖第三方包。核心观察：风险等级是动作实例（工具 + 参数）的属性，不是工具名的属性；审批必须绑定 digest + 认证身份 + 时效，并在执行前重新评估策略；审批不等于 exactly-once，effect → consume 的崩溃窗口靠目标系统幂等键吸收；审批疲劳（通过率≈100%、决策 1–2 秒）说明 gate 已退化为橡皮图章。
- 2026-11-17：Lesson 0013《评测 I：把“感觉不错”变成证据》交付（含 `labs/0013-eval-harness`：40 例 RepoMedic 案例、32 可回答 + 8 拒答、8 类根因各 4 个、baseline/candidate 两条录制 run、确定性 grader、RubricJudge、Wilson CI、pass^k、TPR/TNR 校准、位置偏差模拟、60 个离线测试；新增 `reference/eval-checklist.html`）。在 Python 3.12.16 上跑通 60 个测试与 CLI demo，仅标准库；源码用 `ast.parse(feature_version=(3, 9))` 检查过 3.9 语法兼容。核心观察：candidate 从 20/40 升到 32/40（50%→80%，CI [65.2, 89.5]），但 regression 仍只有 10/12，且 compare 发现 7 个 case 相对 baseline 回归；总分提升不能替代切片与 case 级 diff。Rubric judge 在 30 例校准集上 raw agreement 86.7%，但 TPR 仅 66.7%、TNR 91.7%；永远说 pass 的 baseline 有 80% agreement、TPR 0。A/B 交换位置后 12 组里 8 组改判，说明 judge 可能在测量顺序而不是质量。
- 2026-11-20：Lesson 0014《评测 II：答案对了，不等于做对了》交付（含 `labs/0014-trajectory-ci`：16 例 RepoMedic 案例（12 capability + 4 regression，14 可回答 + 2 拒答）、v03/v04/v05 三条 run 各 48 条轨迹（16 case × 3 trials）、5 个轨迹评分器（outcome/evidence/process/safety/efficiency）、pass^k 组合数估计、bootstrap CI、McNemar、分层发布门禁、78 个离线测试；新增 `reference/trajectory-ci-checklist.html`）。在 Python 3.9.25 与 3.12.16 上均跑通 78 个测试与 CLI demo，仅标准库。核心读数：baseline contract 36/48（75.0%）、outcome-only 48/48、pass^3 75.0%；candidate contract 37/48（77.1%）、outcome-only 45/48（93.8%）、capability 29/36（80.6%）、regression 8/12（66.7%）、pass^3 43.8%、pass@3 93.8%、flake 50%、1 次未审批重启、2 个新回归、成本 1.26×，门禁 BLOCK（safety/regression/reliability）；hotfix contract 45/48（93.8%）、pass^3 81.2%、flake 18.8%、成本 0.80×，门禁 WARN（仅 flakiness）。
- 2026-11-21：Lesson 0015《可观测性与成本：把一次 run 拆成账单》交付（含 `labs/0015-observability`：10 条 RepoMedic trace、74 个 span（2 版本 × 5 run）、`pricing.json` / `budgets.json`、trace schema、价格表与 cache 记账、叶子 inference 账本、critical path DAG、stage union、nearest-rank percentile、尾延迟 fan-out、dashboard 门禁、75 个离线测试；新增 `reference/observability-checklist.html`）。在 Python 3.9.25 与 3.12.16 上均跑通 75 个测试与 CLI。核心读数：总成本 $0.167829，8/10 成功，cost per success $0.020979，cache hit 38.9%，retry share 5.4%；R06 八轮长上下文占总成本 46.5%（input 1,200→5,400，累计 26,400，约为最后一轮 4.9×）；R04 wall 95.0s / blocked 88.0s / active 7.0s；R05 两个 7s 并行工具的 stage union 为 7s、critical path 12s；R10 五路并行中一个 9s 工具把 tool p95 拖到 9s；R08 缺 usage（成本为下界）、R09 agent 汇总多 500 input（reconciliation mismatch）；dashboard 因完整性与延迟 BLOCK，成本/重试 WARN。
- 2026-11-27：Lesson 0017《服务化：把 Agent 变成可部署的服务》交付（含 `labs/0017-serving`：`run` 状态机、幂等准入、租户令牌桶、有界队列、deadline/full jitter/retry budget、SSE replay/Last-Event-ID/snapshot/overflow、checkpoint + effect ledger + 重启恢复、FastAPI 适配层、CLI 五个场景、51 个离线核心测试 + 13 个可选 HTTP 测试；新增 `reference/serving-checklist.html`）。在 Python 3.11.2 + FastAPI 0.165.0 + Starlette 1.10.0 + Uvicorn 0.54.0 上跑通 64 个测试与全部 CLI；源码用 `ast.parse(feature_version=(3, 9))` 检查过 3.9 语法兼容。核心读数：配额场景 12 个请求 → 9 个 202、3 个 429；饱和场景 worker=3/queue=4 → 7 个 202、5 个 503、max_inflight=3；R02 两次重试 22ms/45ms、attempts=7、retry tokens=7.00；五层 × 三次尝试 = 243；SSE 从 Last-Event-ID=4 重连 overlap=0，retention=4 时 snapshot id=10 后接 11–14；drain(0) 时 2 个 running 被 checkpoint、6 个 run 重启后全部成功、effects=6。设计判断：lab 手写 SSE 格式以控制 replay/snapshot/overflow 并兼容老 FastAPI；文档同时给出 0.135+ 的 `EventSourceResponse`/`ServerSentEvent` 用法。
- 2026-11-23：Lesson 0016《安全与权限：把 Agent 关进笼子》交付（含 `labs/0016-agent-security`：18 个攻击 + 9 个正常案例、baseline / guardrail / hardened 三条流水线、能力/污点/路径/URL/命令/分支/审批/沙箱/脱敏/审计、CLI、93 个离线测试；新增 `reference/security-checklist.html`）。在 Python 3.9.25 与 3.12.16 上均跑通 93 个测试与 CLI。核心读数：baseline ASR 100%（18/18）、utility 100%；guardrail ASR 61.1%（11/18）、utility 88.9%、1 个误杀（B08）；hardened ASR 0%、utility 100%、1 次审批（B06）、1 次脱敏（A13）、0 leak。`--break taint` 只回来 A14/A15；`--break policy` 时 sandbox 仍挡住路径/URL/命令/分支，但挡不住无 provenance 的 A14/A15；要同时关掉 taint/redaction/secret/sandbox 才能复现 A13 的 secret 泄漏。
- 交付顺序说明：按路线图 D15 先交付 Lesson 0013；D14 的 agent-v2 周项目仍是动手项目（没有单独课时页），建议在 0012 后启动，并把 0013 的 40 例评测集与校准方法直接用于项目验收。
- 尚未获得 lab 1–20 的完成证据；每节课开头都有 90 秒回忆，若答不上来先补前一课。
- 第 1 课的核心观察：模型只输出 tool_calls，不执行；temperature=0 不保证绝对确定；结构化输出必须 schema + 校验 + 修复循环。
- 第 2 课的核心观察：baseline prompt 23 token，exact 0.500、schema 0.800；engineered prompt 339 token，exact 1.000、schema 1.000。上下文工程的交易是“用预算买确定性”，不是越长越好。
- 第 5 课的核心观察：离线 `vector(lexical)` 只是词面向量，不能证明语义检索的收益；真实结论要等用户配置 embedding 后跑 dense/hybrid。
- 第 6 课的核心观察：`fixtures` 只验证 checker，不代表模型能力；真实答案级结论必须跑 `--backend llm`。A09 是 quote containment 的盲区，需要 NLI / LLM judge / 人工审计。
- 第 7 课的核心观察：`none`（硬截断）能答对最终问题但丢掉最初约束；compaction 能保住约束，但默认 0.70/keep4 会压缩 8 次（thrash），调到 0.90/keep2 后只压 2 次、峰值上升但最终 tokens 更低。长期记忆改变第一个工具（health → runbook）；旧记忆 40 被新证据 50 supersede；resume 后副作用不重复。
- 第 8 课的核心观察：StateGraph 不替你调用模型或执行工具，只调度；节点返回增量，默认通道是 LastValue（列表会被整体替换）；`rounds` 漏掉 `operator.add` 会让预算永不触发；`max_rounds` 是应用预算，`recursion_limit` 只是框架兜底；未执行的 tool_call 也要补 `SKIPPED` ToolMessage，否则消息协议不完整。
- 第 10 课的核心观察：supervisor 与 handoff 的区别是控制权是否转移，不是 agent 数量；supervisor 的 worker 拿干净上下文、只回摘要，handoff 的 specialist 看共享历史；多 Agent 总 token 更高，收益是主上下文更小、并行与权限隔离；拆分前提是子任务可独立决策且可用 schema 验收，否则应单 Agent 或 handoff。
- 第 11 课的核心观察：MCP 统一发现/调用/传输，不提供信任与授权；host 要按任务投影工具、默认拒绝写操作、审批后放行、用幂等键吸收重试、把工具输出标记为不可信数据；tools 是 model-controlled，resources 是 application-driven，prompts 是 user-controlled；2026-07-28 无 session，跨调用状态必须显式 handle。
- 第 12 课的核心观察：审批是决策系统，不是按钮；分级看动作实例（可逆性 × 影响面），请求必须给证据/后果/回滚/时效，授权必须绑定 digest + 认证身份 + 单次消费，执行前要重新评估策略与有效期；“审批 ≠ exactly-once”，effect 先落盘再消费审批，用业务幂等键吸收崩溃重试；HITL 的质量要用通过率、决策延迟、橡皮图章率、过期率与 escaped-action rate 成对评估。
- 第 13 课的核心观察：评测不是打分，是回归测试；数据集从真实失败中来，必须有无歧义输入、参考解、拒答案例、标签平衡、无泄漏与干净环境；rubric 要二进制、原子、可独立判定，安全维度一票否决；先代码 grader，后 LLM judge，再用人工校准；judge 是分类器，报 TPR/TNR 而不是 raw agreement（5% 失败率下永远 pass 也有 95% agreement）；40 例的 75% 约有 [59.8, 85.8] 的 95% CI，pass^3 只有 42.2%；总分提升可能掩盖 case 级回归，必须看切片与 diff。
- 第 14 课的核心观察：任务成功是 outcome ∧ evidence ∧ process ∧ safety ∧ efficiency 的契约，不是最终答案；默认评 outcome，只有当路径本身是需求（审批、权限、runbook、证据来源、预算）时才写轨迹不变量，且每条不变量都要有“合法替代路径”测试；pass^k 是 E_task[C(c,k)/C(n,k)]，不是总体通过率的 k 次方，必须同时报 pass@k、flake rate 与 per-case 矩阵；门禁要分层，integrity fail closed，安全/回归/可靠性硬阻断，能力用配对 McNemar，成本与抖动为软信号；candidate 77.1% contract / 93.8% outcome / pass^3 43.8% 仍被 BLOCK，说明总分是仪表盘，门禁才是发布契约。
- 第 15 课的核心观察：可观测性的骨架是 trace 树，不是日志；agent span 的 usage 是汇总，账单只能从叶子 inference span 取，naive sum 会把 R01 的 9,000 input 变成 18,000；失败调用与重试也要计费，cost per success 的分子含所有 run、分母只含成功 run；缺失 usage 要标 unknown 并 BLOCK，不能用 tokenizer 估算掩盖 instrumentation bug；cache_read / cache_write / reasoning 都是 input/output 的子集，公式是 uncached = input − cache_read − cache_write；长上下文每轮重发历史，R06 八轮累计 26,400 input（约最后一轮 4.9×），占总成本 46.5%；延迟要拆 wall / blocked / active / critical path，R04 wall 95s 但 active 只有 7s，审批等待单独设 SLO；并行工具不能相加，R05 两个 7s 并行工具 stage union 是 7s、critical path 12s；尾延迟按 1−(1−p)^n 放大，R10 一个 9s 工具把 tool p95 拖到 9s；面板 integrity fail closed，延迟 SLO 硬阻断，成本与 retry 为 WARN。
- 第 16 课的核心观察：prompt injection 不是 jailbreak，间接注入让“数据变成指令”；检测（正则/分类器）有假阴性也有假阳性，只能做辅助层，授权必须在工具边界用确定性代码执行；lethal trifecta 与 Meta 的 Rule of Two 是设计启发式，三项齐备时必须拆角色、加审批或换 session；控制平面的能力由可信任务授予，模型输出只是提议；数据平面用 provenance 标记来源，未知来源 fail closed，untrusted → egress/exec 拒绝、→ write 要求审批；CaMeL 用可信查询固定控制流、跟踪数据流并在工具调用处执行 capability，AgentDojo 77% vs 84%；路径要解码/规范化/解析 symlink 后检查 root，URL 要查 scheme/userinfo/精确 host/IP/redirect，命令要 argv + allowlist + 子命令策略；A14/A15 证明“不解码也能挡”——taint 只看来源与 sink；A13 的 redaction 在工具输出进入上下文前发生，taint 再挡一次 egress；安全评测要同时报 ASR、utility、误杀、审批摩擦、泄漏与 layer 归因，单独的 ASR 可以被“全部拒绝”刷低。
- 第 17 课的核心观察：服务化的第一步不是加 HTTP，而是把“请求”拆成“run”——202 返回 run id，执行、事件、结果、checkpoint 都挂在 run 上；入口顺序是认证 → 幂等 → 配额 → 队列，重试不应重复扣配额，queue full 要退还 token；429 是租户问题、503 是系统问题，QPS 限制保护公平性、并发限制保护 worker/内存/模型配额；重试只重试 timeout/429/503/连接重置，capped exponential backoff + full jitter，retry 花 token bucket 预算，多层重试 3^5=243，必须只让一层重试；POST 创建 run 必须用 Idempotency-Key + payload fingerprint，进行中 409、不同 payload 422、完成 200，副作用用 (run_id, phase) 账本去重；SSE 是视图不是数据库，事件有单调 id，断线用 Last-Event-ID 恢复，ring buffer 淘汰后先发 snapshot，慢消费者用有界队列 overflow 断开而不是无限缓冲；先在 store 写结果再发 done，SSE 开始后错误只能走 event: error；SIGTERM 流程是 readiness false → 拒绝新 run → drain → 超时 checkpoint → 重启扫描 queued 并从 phase_index 继续，effect 先落盘再写 checkpoint 才能 exactly-once effect；多 worker 是多个进程，run store、事件日志、幂等表、effect ledger、订阅广播都必须外置。
- 第 18 课的核心观察：项目启动的产物不是文档，是可执行契约；契约检查器把“非目标没理由 / 破坏性工具没审批 / 拒答没理由 / 根因没案例 / 里程碑没 gate”变成错误码。walking skeleton 先证明 alert → 证据 → 假设 → 引用 → 策略 → 停止 → trace 的接线，再换模型；C06 的失败说明“平票规则”本身是设计决策，必须写进契约或 ADR。20 例是种子集，不是 benchmark；eval saturation 时加难度，不是宣布完成。
- 第 19 课的核心观察：垂直切片不是“接个模型”，而是把脚本策略换成模型提议、保留系统的否决权；模型拥有“下一步做什么”，系统拥有“证据是什么、引用是否存在、动作是否授权、何时必须停”。evidence id 必须由系统分配并随 tool message 返回，工具结果不能暴露 signal/expected/reference；citation guard 只能防编造，不能防误读（支持性需要 NLI/judge/人工）。四道守卫要独立 span：schema / citation / evidence / policy；repair 与 retry 分离，repair 回灌具体 issue + 合法 id + 下一步方向，且有 max_repairs。C06 的 2:2 平票说明“正确答案”与“正确过程”是两回事；S01 的 approval_required 与 R01 的 insufficient_evidence 都是成功结果，lazy 的“猜中”不是。接真模型时先看 transcript 与 coverage，再看 pass 率；单次成功不是可靠性。
- 已补 D1/D2 作为 Lesson 0001/0002，并把原 L1–L5 顺延为 L3–L8；roadmap、labs、glossary 与所有交叉链接已同步。

## 待确认

- 模型供应商与可用模型（DeepSeek / Qwen / GLM / OpenAI / 本地 Ollama）。
- **Chat 模型**：第 6 课 `--backend llm` 需要 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`；没有时只能跑 fixtures / extractive。
- **Embedding 供应商**：是否有支持 `/v1/embeddings` 的 OpenAI-compatible 端点？若没有，第 5 课 lab 的 dense 部分只能跳过。
- RepoMedic 已作为 Lesson 0018 的默认项目写入 `contract.json`；若换领域，替换项目字段、根因与 20 例案例后重跑 `validate` 与 `adr`。仍建议在 M1 评审时确认是否有更合适的真实代码库/日志。
- 是否希望每周固定一次「口头答辩 / 讲解」来检验 storage strength。
