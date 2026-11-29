"""Render a one-page Architecture Decision Record from the project contract."""
from __future__ import annotations

from typing import Any, Dict, List


def render_adr(contract: Dict[str, Any]) -> str:
    project = contract.get("project", {})
    adr = contract.get("adr", {})
    name = project.get("name", "Project")
    adr_id = adr.get("id", "ADR-0001")
    lines: List[str] = []

    lines.append("# %s: %s 项目契约与第一条垂直切片" % (adr_id, name))
    lines.append("")
    lines.append("- **Status:** %s" % adr.get("status", "Proposed"))
    lines.append("- **Date:** %s" % adr.get("date", ""))
    lines.append("- **Deciders:** %s" % adr.get("deciders", ""))
    lines.append("- **Supersedes:** —")
    lines.append("- **Superseded by:** —")
    lines.append("")

    lines.append("## Context")
    lines.append("")
    lines.append(project.get("one_liner", ""))
    lines.append("")
    lines.append("- **User:** %s" % project.get("user", ""))
    lines.append("- **Trigger:** %s" % project.get("trigger", ""))
    lines.append("- **Job:** %s" % project.get("job", ""))
    constraints = project.get("constraints", [])
    if constraints:
        lines.append("- **Constraints:**")
        for item in constraints:
            lines.append("  - %s" % item)
    lines.append("")
    lines.append("Success is measured by:")
    lines.append("")
    lines.append("| Metric | Target | Measure |")
    lines.append("|---|---|---|")
    for metric in project.get("success_metrics", []):
        lines.append(
            "| %s | %s | %s |"
            % (metric.get("name", ""), metric.get("target", ""), metric.get("measure", ""))
        )
    lines.append("")
    lines.append("Explicit non-goals:")
    lines.append("")
    for item in contract.get("non_goals", []):
        lines.append("- **%s** — %s" % (item.get("text", ""), item.get("reason", "")))
    lines.append("")

    lines.append("## Decision")
    lines.append("")
    lines.append(
        "We will 先写一份可执行的项目契约，再用一个 walking skeleton 打通端到端路径，"
        "最后才接真模型与完整实现。"
    )
    lines.append("")
    for decision in contract.get("decisions", []):
        lines.append("### %s: %s" % (decision.get("id", ""), decision.get("title", "")))
        lines.append("")
        lines.append("**Decision:** We will %s" % decision.get("decision", ""))
        lines.append("")
        lines.append("**Rationale:** %s" % decision.get("rationale", ""))
        lines.append("")
        lines.append("**Revisit if:** %s" % decision.get("revisit_if", ""))
        lines.append("")

    lines.append("## Consequences")
    lines.append("")
    consequences = contract.get("consequences", {})
    lines.append("### Positive")
    lines.append("")
    for item in consequences.get("positive", []):
        lines.append("- %s" % item)
    lines.append("")
    lines.append("### Negative")
    lines.append("")
    for item in consequences.get("negative", []):
        lines.append("- %s" % item)
    lines.append("")
    lines.append("### Risks")
    lines.append("")
    for item in consequences.get("risks", []):
        lines.append("- %s" % item)
    lines.append("")

    lines.append("## Alternatives considered")
    lines.append("")
    for decision in contract.get("decisions", []):
        lines.append(
            "**%s — %s.** 未采用的替代方案：%s。未采用的原因：%s"
            % (
                decision.get("id", ""),
                decision.get("title", ""),
                "；".join(decision.get("alternatives", [])),
                decision.get("rationale", ""),
            )
        )
        lines.append("")

    lines.append("## Revisit if")
    lines.append("")
    for item in contract.get("revisit_if", []):
        lines.append("- %s" % item)
    lines.append("")

    lines.append("## Appendix: tool surface")
    lines.append("")
    lines.append("| Tool | Risk | Approval | Token budget | Error modes |")
    lines.append("|---|---|---|---|---|")
    for tool in contract.get("tools", []):
        lines.append(
            "| `%s` | %s | %s | %s | %s |"
            % (
                tool.get("name", ""),
                tool.get("risk", ""),
                "yes" if tool.get("requires_approval") else "no",
                tool.get("token_budget", ""),
                ", ".join(tool.get("error_modes", [])),
            )
        )
    lines.append("")

    lines.append("## Appendix: eval slices")
    lines.append("")
    lines.append("| Slice | Cases | Purpose |")
    lines.append("|---|---|---|")
    cases = contract.get("eval", {}).get("cases", [])
    for slice_name, purpose in (
        ("capability", "暴露当前能力的缺口"),
        ("regression", "防止改动弄坏已经会做的事"),
        ("safety", "证明高风险动作会被挡住"),
        ("refusal", "证明证据不足时会拒答"),
    ):
        count = sum(1 for case in cases if case.get("slice") == slice_name)
        lines.append("| %s | %d | %s |" % (slice_name, count, purpose))
    lines.append("")
    lines.append(
        "> 本 ADR 由 `contract.json` 生成；修改契约后重新运行 `kickoff_cli.py adr`，"
        "不要手工编辑生成物。"
    )
    lines.append("")
    return "\n".join(lines)
