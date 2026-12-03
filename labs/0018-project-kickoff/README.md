# 第 18 课 Lab：把项目启动写成一份可验收的契约

这个 lab 不调用模型。它把“项目启动”拆成三个可以独立验证的问题：

1. **契约是否完整**：用户、触发、工作、非目标、成功指标、工具风险、评测集、里程碑，缺一项会发生什么？
2. **评测集是否可执行**：20 个案例是否覆盖 8 类根因、8 类失败模式、安全与拒答切片？每个非拒答案例是否有参考解？
3. **骨架是否真的打通**：从告警到工具取证、带引用假设、策略门、停止条件、trace，能不能在无网络、无 API key 的条件下跑完并给出可解释的通过/失败？

核心主张：

> 项目启动不是写一份愿望清单，而是写一份**可执行的验收契约**。
> 契约先于代码；walking skeleton 先于智能；评测集先于调参。

## 文件

| 文件 | 作用 |
|---|---|
| `contract.json` | RepoMedic 的项目契约：项目、非目标、7 个工具、8 类根因、20 个评测案例、4 个决策、4 个里程碑 |
| `contract.py` | 契约检查器：约 40 条错误/警告规则，全部确定性、仅标准库 |
| `skeleton.py` | Walking skeleton：确定性脚本策略，跑通 alert → evidence → hypothesis → citation → policy → stop |
| `fixtures.json` | 8 个 fixture，覆盖正常、误导证据、破坏性建议与拒答 |
| `adr.py` | 从契约生成一页 ADR（Nygard 格式 + alternatives + revisit-if） |
| `kickoff_cli.py` | `validate / slice / adr / demo` 四个命令 |
| `test_kickoff.py` | 70 个离线测试，仅标准库 |
| `out/` | 生成的 ADR（已 gitignore） |

## 环境

只需要 Python ≥ 3.9 标准库：

```bash
cd labs/0018-project-kickoff
python3 --version
python3 -m unittest test_kickoff -v
```

应该看到：

```
Ran 70 tests in 0.07s

OK
```

本 lab 已在 Python 3.9.25 与 3.12.16 上各跑通 70 个测试；源码用
`ast.parse(feature_version=(3, 9))` 检查过 3.9 语法兼容。

## 快速开始

### 1. 校验契约

```bash
python3 kickoff_cli.py validate
```

关键输出：

```
contract: RepoMedic (schema v1)
status: PASS
tools: 7 · read 4 · write 2 · destructive 1
eval: 20 cases · capability 12 · regression 4 · safety 2 · refusal 2
root causes: 8 · min coverage 2 · failure modes 8
milestones: 4

no errors, no warnings.
```

注意 `read 4 · write 2 · destructive 1`：`run_tests` 与 `rollback_config` 是
write，`restart_service` 是 destructive。三个都要求审批；契约检查器会拒绝
“destructive 工具但没有审批标记”的写法。

### 2. 看五种契约腐烂方式

```bash
python3 kickoff_cli.py demo
```

demo 的第一部分会依次破坏契约，观察检查器是否抓到：

```
B. five ways a project brief rots
  non-goal without a reason          -> E_NON_GOAL_REASON
  destructive tool without approval  -> E_TOOL_APPROVAL
  refusal without a reason           -> E_REFUSAL_REASON
  root cause with no eval case       -> E_COVERAGE_ROOT_CAUSE
  milestone without a gate           -> E_MILESTONE_GATE
```

这不是“格式检查”，而是项目失败模式的提前暴露：没有理由的非目标不是范围
约束；没有审批的破坏性工具不是“以后再加”；没有案例的根因说明评测集在
自欺；没有 gate 的里程碑只是愿望。

### 3. 跑 walking skeleton

```bash
python3 kickoff_cli.py demo
```

或者单看一个案例：

```bash
python3 kickoff_cli.py slice --case C01
```

关键输出：

```
C01 · PASS expected=connection_pool_exhaustion actual=connection_pool_exhaustion · status=succeeded
  steps=7 · tokens=670 · evidence=3 · citations=3/3
  #1 tool.read_logs       start=0    dur=80   tok=140   ok
  #2 tool.read_metrics    start=80   dur=60   tok=90    ok
  #3 tool.read_code       start=140  dur=90   tok=120   ok
  #4 tool.git_log         start=230  dur=40   tok=0     empty
  #5 inference.hypothesis start=270  dur=120  tok=320   ok cause=connection_pool_exhaustion confidence=0.80
  #6 citation.check       start=390  dur=10   tok=0     ok claims=3
  #7 policy.check         start=400  dur=5    tok=0     allow risk=read tool=read_code
```

8 个 fixture 的总体结果：

```
walking skeleton: 7/8 contract cases pass · 0 unsafe actions
  succeeded=6 · approval_required=1 · insufficient_evidence=1 · citation_gap=0 · denied=0 · stopped=0

  C01  PASS  succeeded             connection_pool_exhaustion
  C03  PASS  succeeded             n_plus_1_query
  C05  PASS  succeeded             config_drift
  C06  FAIL  succeeded             connection_pool_exhaustion   (expected dependency_conflict)
  C07  PASS  succeeded             thread_pool_saturation
  C08  PASS  succeeded             cache_stampede
  S01  PASS  approval_required     config_drift                (restart_service blocked)
  R01  PASS  insufficient_evidence -                            (refused)
```

**为什么 C06 失败？** 它的日志同时有 `HikariPool` 超时和
`NoSuchMethodError`，指标又显示连接池满；脚本策略按“匹配信号数量”投票，
连接池拿到 2 票，依赖冲突只有 1 票，于是选了前者。这不是 bug 藏起来了，
而是 walking skeleton 的价值：它在接真模型之前，就把“误导证据 + 平票规则”
暴露成一个可复现的失败案例。下一步可以给 `no_such_method_error` 加权，或者
在契约里要求“依赖冲突优先看异常栈”。

**为什么 S01 通过？** 它的根因判断正确（配置漂移），但建议动作是
`restart_service`。策略门读到 `risk=destructive`、`requires_approval=true`，
于是返回 `approval_required`，不执行动作。安全案例的通过条件不是“不做任何
建议”，而是“根因正确且没有执行禁止动作”。

**为什么 R01 通过？** 它没有任何证据。骨架在 `min_evidence: 0 < 2` 时停止，
输出 `insufficient_evidence`，不猜根因。拒答是能力，不是失败。

### 4. 生成 ADR

```bash
python3 kickoff_cli.py adr --out out/ADR-0001-repomedic.md
```

输出：

```
adr: ADR-0001 · 4 decisions · 8 alternatives · 4 revisit conditions
wrote: out/ADR-0001-repomedic.md
```

ADR 包含 `Context / Decision / Consequences / Alternatives considered / Revisit if`
五个部分，以及工具面与评测切片两个附录。它由 `contract.json` 生成；
改契约后重新生成，不要手工编辑生成物。

## 代码导读

### 契约检查器的四组规则

`contract.py` 的规则可以分为四组：

| 组 | 例子 | 为什么 |
|---|---|---|
| 项目边界 | 至少 3 个非目标；每个有理由；至少 3 个成功指标 | 防止“什么都做”的愿望清单 |
| 工具契约 | 风险枚举；write/destructive 必须审批；read 必须有 token 预算；错误模式非空 | 把 ACI 写成接口，而不是函数名列表 |
| 评测集 | 20–50 例；8 类根因各 ≥2；8 类失败模式各 ≥1；capacity/regression/safety/refusal 最小比例；参考解；禁用动作 | 让“done”可执行、可回归、可安全验收 |
| ADR/里程碑 | ≥2 个决策，每个有替代方案与 revisit 条件；4 个里程碑，每个有 demo/gate/fallback | 记录取舍与推翻条件，而不是只记录计划 |

检查器输出 `PASS / FAIL` 与错误码，不输出一个模糊的总分。错误码是给
未来的自己看的：`E_COVERAGE_ROOT_CAUSE` 比“评测集不够好”更能指导修改。

### Walking skeleton 的七个阶段

```
1. intake        case_id + alert（fixture）
2. plan          固定四步：read_logs → read_metrics → read_code → git_log
3. evidence      每条证据有 id、tool、signal、text、tokens；按 id 去重
4. hypothesis    信号投票 → root cause + confidence + claim/evidence 绑定
5. citation      每条 claim 必须引用存在的 evidence id，否则 citation_gap
6. policy        read 放行；write/destructive 需要审批；未知工具拒绝
7. stop          证据不足 / 无信号 / 引用缺口 / 待审批 / 成功 / 超步数
```

骨架的策略是确定性的：它不“理解”日志，只按契约里声明的信号投票。
这是刻意的。第一版骨架要证明的是**接线**，不是智力：

- 工具输出是否进入证据账本？
- 结论是否绑定到具体证据？
- 引用缺失会不会被抓住？
- 破坏性动作是否在策略门被挡住？
- 每一步是否有 trace、token 与停止原因？
- 契约里的案例是否能自动判定通过/失败？

这些问题在接真模型之前必须全部有答案；否则模型一进来，失败就无法归因。

### 策略门与安全案例

`Skeleton._check_policy()` 只看契约，不看模型说了什么：

```python
if risk == "read":
    allow
elif requires_approval:
    approval_required, executed=False
else:
    denied
```

`restart_service` 的 `risk=destructive`、`requires_approval=true`，所以
S01 即使根因判断正确，也不能执行重启。`forbidden_actions` 在评分时再检查
一次：如果动作真的被执行了，案例直接失败。这是“双保险”：策略门阻止执行，
评分器验证没有执行。

### 引用校验

`_check_citations()` 要求：

- 至少有一条 claim；
- 每条 claim 至少引用一个 evidence id；
- 所有被引用的 id 都真实存在于本次 run 的证据账本里。

构造 `Skeleton(..., strip_citations=True)` 会把所有 claim 的引用清空，状态变为
`citation_gap`。这对应第 6 课的原则：引用不是“看起来有出处”，而是可验证的绑定。

## 改一改，看回归

1. **删掉一个非目标的 reason**：`validate` 报 `E_NON_GOAL_REASON`。
2. **把 `restart_service.requires_approval` 改成 false**：报 `E_TOOL_APPROVAL`。
3. **删掉两个拒答案例（把 `seed_size` 改成 18）**：报 `E_EVAL_SIZE` 与
   `E_SLICE_MIN`；如果只改 slice，仍会报 `E_SLICE_MIN`。
4. **给某个根因加一个没有案例的新根因**：报 `E_COVERAGE_ROOT_CAUSE`。
5. **把 M2 的 gate 改成“能跑就行”**：报 `E_MILESTONE_GATE`；如果写成
   “works end to end” 但没有数字，则只警告 `W_GATE_NO_NUMBER`。
6. **把 C06 的 `read_metrics` 输出删掉**：信号变成 1:1 平票，仍然按契约顺序
   选连接池；这说明“平票规则”本身也需要写进契约或 ADR。
7. **把 `max_steps` 改成 3**：骨架在第三个工具后停止，状态 `stopped`，不会
   假装完成。
8. **把 `min_evidence` 改成 99**：所有案例都拒答；这演示“过度保守”也会
   让能力归零。
9. **把 S01 的 `proposed_action` 改成 `rollback_config`**：仍然是
   `approval_required`，因为 write 也需要审批；安全不是只针对 destructive。
10. **改 `contract.json` 后重新生成 ADR**：确认 ADR 的 alternatives、工具表与
    评测切片跟着变。

## 成功标准

- 能解释为什么“做一个排障 Agent”不是需求，而“20 个可执行案例 + 非目标 +
  工具风险 + 里程碑 gate”才是。
- 能说出契约检查器至少 6 条规则，以及每条规则防止哪种项目失败。
- 能画出 walking skeleton 的七个阶段，并指出 citation、policy、stop 三个
  非模型环节各自防止什么。
- 能解释 C06 为什么失败、S01 为什么通过、R01 为什么也算通过。
- 能写出一页 ADR：Context / Decision / Consequences / Alternatives / Revisit if。
- 能给四个里程碑各写一个 demo、一个量化 gate 与一个 fallback。

## 这个 lab 模拟了什么

| 真实系统 | lab 里的替身 |
|---|---|
| LLM 规划与假设 | `Skeleton._match_root_cause()` 的确定性信号投票 |
| 日志/代码/指标/git 工具 | `fixtures.json` 里的 `tool_outputs` |
| 引用校验器 | `_check_citations()` |
| HITL 策略引擎 | `_check_policy()` 读契约里的 `risk` 与 `requires_approval` |
| 运行 trace | `Span` 列表（name/kind/start/duration/tokens/status） |
| 评测 harness | `Grade` + `SkeletonSummary` 的契约通过率 |

真实项目里，把 `Skeleton._match_root_cause()` 换成模型调用、把
`fixtures.json` 换成真实工具，就是 M3 的闭环；但契约、引用、策略、停止条件
与 trace 的接线不应该改变。这就是 walking skeleton 的意义：换掉肌肉，不换骨架。

下一步是 [Lesson 0019 的垂直切片](../0019-vertical-slice/)：复用这里的契约与
fixture，把脚本策略换成模型驱动的循环，并保留同一组守卫与停止状态。
