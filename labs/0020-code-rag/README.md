# 第 20 课 Lab：代码 RAG，把仓库接成证据源

这个 lab 把 RepoMedic 的知识层从“手写 fixture 里的几条代码片段”换成
“真实仓库上的检索”：结构化分块、identifier-aware tokenization、BM25 字段加权、
栈帧/文件提示、retrieve → read、行号引用与检索层评测。

核心主张：

> 代码不是自然语言。检索质量是独立的一层，必须用自己的 golden set、
> 自己的指标和自己的失败分析来衡量，不能只看最终答案对不对。

## 文件

| 文件 | 作用 |
|---|---|
| `corpus/` | 21 个文件、3 个 Java 服务 + 文档 + pom + yaml 的合成仓库 |
| `chunker.py` | 结构分块：Java 方法/类、YAML 块、Markdown 节、pom dependency；行号 1-based |
| `tokenizer.py` | CamelCase / snake_case / 缩写拆分，栈帧解析，症状 → 代码词扩展 |
| `index.py` | 字段加权 BM25；baseline 使用单词 tokenizer 与 body-only |
| `retrieval.py` | 三种 retriever：`CodeRetriever`、`BaselineRetriever`；文件过滤、rerank、去重、token 预算、no-answer |
| `citations.py` | 行号引用校验：id / path / span / quote；明确标注“不证明支持性” |
| `evaluate.py` | Recall@k、MRR、nDCG、context tokens、case pass、negative FP、Markdown 报告 |
| `code_rag_cli.py` | `index / search / evidence / eval / compare / cite` 六个命令 |
| `eval_cases.json` | 15 个检索用例：11 个常规 + 3 个 hard + 1 个 negative |
| `test_code_rag.py` | 72 个离线测试，仅标准库 |
| `out/retrieval-report.md` | `eval --out` 生成的报告（已 gitignore） |

## 环境

只需要 Python ≥ 3.9 标准库：

```bash
cd labs/0020-code-rag
python3 --version
python3 -m unittest test_code_rag -v
```

如果当前容器没有 `python3`，用本工作区的 `python3.9` / `python3.12`
（见 `NOTES.md` 的环境记录）；把上面的 `python3` 换成对应命令即可。

应该看到：

```
Ran 72 tests in 0.28s

OK
```

本 lab 已在 Python 3.9.25 与 3.12.16 上各跑通 72 个测试；
源码用 `ast.parse(feature_version=(3, 9))` 检查过 3.9 语法兼容。

## 快速开始

### 1. 看索引长什么样

```bash
python3 code_rag_cli.py index
```

关键输出：

```
files: 21
chunks: 77
kinds: java_class=15, java_method=33, markdown_section=12, xml_block=4, yaml_block=13
avg lines/chunk: 5.2
index: chunks=77 terms=496 avg_doc_len=... 
```

77 个 chunk 不是“把文件切成 40 行”。一个 Java 方法是一个 chunk，
类的字段/header 作为 context 附在方法 chunk 的 `header` 里；
YAML 按 `spring.datasource` 这样的 key path 切；Markdown 的每个 `##` 节只拥有
自己的正文，不吞掉子节。

### 2. 搜一条告警

```bash
python3 code_rag_cli.py search "Trace: at com.example.product.ProductService.enrich(ProductService.java:28). List page p99 180ms -> 2.4s, one request logged 500 SELECT * FROM sku WHERE id=?"
```

你会看到 top-5、score、BM25 分、命中的 field、行号与 reasons：

```
 1. score=... bm25=...  product-service/.../ProductService.java · ProductService.enrich  L24-32  [bm25,stack_class,stack_method,stack_file,stack_line,term_coverage]
 2. ...
```

`reasons` 是这一层的“可解释性”：不是“模型觉得相关”，而是
`stack_class`、`identifier_symbol`、`kind_yaml`、`file_hint`、`term_coverage`
这些确定性信号在起作用。

### 3. 看证据包（retrieve → read）

```bash
python3 code_rag_cli.py evidence "Where is maximumPoolSize configured for checkout-api's Hikari datasource?" --lines 6
```

每个 evidence 有系统分配的 `E1`、`E2`、`path`、`symbol`、`start_line`、`end_line`、
`text`、`context`、`tokens`。`context` 是类 header/package/imports；
`text` 只包含可引用的行——这正是 0019 的 evidence ledger 需要的格式。

### 4. 跑检索评测

```bash
python3 code_rag_cli.py eval --out out/retrieval-report.md
```

当前读数（15 个 case，top-5）：

```
baseline  R@5=0.929 · MRR=0.723 · nDCG=0.745 · ctx=778 tok · pass=0.867 · negative_FP=1
candidate R@5=1.000 · MRR=0.893 · nDCG=0.924 · ctx=419 tok · pass=1.000 · negative_FP=0
```

读法不是“candidate 更好”四个字：

- **Recall 都接近 1.0**：这个语料很小，40 行固定窗口也能覆盖很多文件。
  不要用一个 recall 数字宣布代码 RAG 成功。
- **candidate 的 context 约一半**：419 vs 778 token；固定窗口把整段 40 行都塞进上下文，
  结构分块只带方法 + 类 header。这是上下文预算的真实收益。
- **baseline 的 negative FP = 1**：它没有 no-answer gate，对“Kafka consumer lag”
  也会返回 top-5 代码。candidate 返回 0 条证据并停在 `no_answer`。
- **candidate 的 MRR/nDCG 仍不是 1.0**：Q13、Q14 的 top-1 是 runbook，不是配置/依赖文件。
  见下一节。

报告里有两类“失败”要分开看：`Failures`（recall 没到 1）与
`Top-1 misses`（recall 到了，但第一条不是期望证据）。Q13/Q14 属于后者：
期望证据在 rank 4，所以 MRR=0.25。

### 5. 做 ablation：哪一层挣到了指标

```bash
python3 code_rag_cli.py compare
python3 code_rag_cli.py eval --ablate split
python3 code_rag_cli.py eval --ablate rerank
python3 code_rag_cli.py eval --ablate file_filter
python3 code_rag_cli.py eval --ablate kind_hint
```

当前读数：

| ablation | R@5 | MRR | nDCG | 说明 |
|---|---:|---:|---:|---|
| full | 1.000 | 0.893 | 0.924 | 全部层 |
| `split` | 1.000 | 0.832 | 0.877 | 不拆 identifier，BM25 只能匹配整词 |
| `rerank` | 1.000 | 0.800 | 0.854 | 只用 BM25，不解析栈帧/文件/符号 |
| `file_filter` | 1.000 | 0.845 | 0.888 | 忽略查询里的 `application.yml` / `pom.xml` |
| `kind_hint` | 0.964 | 0.854 | 0.878 | 忽略“配置/依赖/runbook/Java”的意图 |

这些 delta 不大，因为 15 个 case 是种子集，不是 benchmark。它们的价值是告诉你
“哪一层在起作用”，以及“去掉它之后哪条 case 掉了”。真实项目要按同样方法扩到
40–100 个 case，并加入真实仓库的长文件、生成代码、注释噪声与多仓库场景。

### 6. 引用校验：存在 ≠ 支持

```bash
python3 code_rag_cli.py cite
```

输出五种结果：

```
valid span           ok=True  issues=- support_checked=False
unknown id           ok=False issues=['unknown_evidence']
wrong file           ok=False issues=['path_mismatch']
span out of bounds   ok=False issues=['span_out_of_bounds']
quote not found      ok=False issues=['quote_not_found']
```

`ok=True` 只证明 id、文件、行号范围与 quote 都在账本里。
它**不证明**这段代码支持结论；支持性需要 NLI / LLM judge / 人工。
第 19 课的 citation guard 也是同一个边界。

## 和 0019 的接线

`retrieval.py` 的 `Evidence.as_dict()` 已经对齐 0019 的 tool message 结构。
下一步是在 0019 的 `toolbox.py` 里加一个只读工具：

```json
{
  "name": "search_code",
  "purpose": "按自然语言症状、错误类名或栈帧检索代码/配置/runbook",
  "inputs": ["query", "kind", "path_glob", "top_k"],
  "outputs": ["evidence"],
  "risk": "read",
  "idempotent": true
}
```

工具返回的 evidence 必须由系统分配 id、携带 path/start_line/end_line，
模型只负责引用 id。模型不应该看到 `expected`、`reference` 或本 lab 的 `eval_cases.json`。

## 设计判断与边界

- **为什么不用真正的 Java parser**：教学 lab 要零依赖、可离线。生产环境应使用
  tree-sitter / JavaParser / Spoon；本 lab 的 chunker 只保留“方法边界 + 行号 + symbol”
  这个契约，换实现不影响 retrieval/citation/eval 的接口。
- **为什么默认是 BM25，不是 embedding**：代码检索里精确标识符（类名、错误码、配置键）
  是强信号；BM25 可解释、无网络、确定性强。生产上应做 hybrid + rerank，
  但先证明 sparse 层与评测层是通的。
- **为什么文件提示是硬过滤**：查询里出现 `application.yml` / `pom.xml` 时，
  这是用户给出的强约束；过滤后只在该文件里排序。代价是文件名写错就返回空，
  所以 CLI 把 `file_filter` 写进 diagnostics，便于发现“过滤太狠”。
- **为什么 no-answer 用 term coverage**：本 lab 没有训练集，用一个保守的覆盖率阈值
  做演示。生产上要用校准过的分类器/阈值，并单独报 false positive / false negative。
- **为什么 evidence 是方法级而不是行级**：行级 chunk 会丢控制流；方法级 chunk
  保留可读上下文，引用时再精确到行。过大的方法要再切，但不能切在语句中间。
- **corpus 是合成的**：它覆盖 8 类根因，但不是真实仓库。M3 要把 `corpus/` 换成
  真实 Java 服务（可脱敏），并用真实告警重跑同一套 eval。

## 练习

1. 把 `corpus/order-api/pom.xml` 的 2.1.0 改成 2.0.0，重跑 `eval`，看 Q03/Q14 的
   期望 matcher 与结果怎么变。
2. 给 `ProductService` 加一个 120 行的 `exportReport()`，把 `enrich()` 挤到文件中间，
   再跑 `eval --ablate split`，观察固定窗口 baseline 的 recall/MRR 变化。
3. 把 `min_coverage` 从 0.15 调到 0.30，跑 `eval`，看 Q12 是否仍拒答、
   哪些正常 case 被误拒。
4. 在 `eval_cases.json` 里加一个“注释里出现过但代码里没有”的查询，
   验证 retrieval 不会把注释当实现。
5. 把 `CodeRetriever._rerank` 的 `file_hint` 从 +10 改成 0，观察 Q02/Q03 的 top-1
   如何退回 runbook/调用点；再把 `file_filter` 重新打开，比较两种策略。
