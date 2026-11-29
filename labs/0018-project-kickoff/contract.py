"""Validate a project contract before any implementation is written.

The contract is deliberately data, not prose: a project brief that cannot be
checked is a slogan.  This module turns the brief into a small set of
mechanical rules -- tool risk, eval coverage, reference solutions, milestone
gates -- so the first review happens before the first line of agent code.

Only the standard library is used, and the syntax stays compatible with
Python 3.9.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SLICES = ("capability", "regression", "safety", "refusal")
RISKS = ("read", "write", "destructive")
ADR_STATUSES = ("proposed", "accepted", "deprecated", "superseded")

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
CASE_ID_RE = re.compile(r"^[A-Z][0-9]{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    message: str
    severity: str = "error"

    def format(self) -> str:
        return "%s  %s: %s" % (self.code, self.path, self.message)


@dataclass
class ContractReport:
    data: Dict[str, Any]
    errors: List[Issue] = field(default_factory=list)
    warnings: List[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> Dict[str, Any]:
        project = self.data.get("project") if isinstance(self.data, dict) else {}
        project = project if isinstance(project, dict) else {}
        eval_block = self.data.get("eval") if isinstance(self.data, dict) else {}
        eval_block = eval_block if isinstance(eval_block, dict) else {}
        cases = eval_block.get("cases") if isinstance(eval_block.get("cases"), list) else []
        tools = self.data.get("tools") if isinstance(self.data, dict) else []
        tools = tools if isinstance(tools, list) else []
        root_causes = self.data.get("root_causes") if isinstance(self.data, dict) else []
        root_causes = root_causes if isinstance(root_causes, list) else []
        milestones = self.data.get("milestones") if isinstance(self.data, dict) else []
        milestones = milestones if isinstance(milestones, list) else []

        slice_counts = {name: 0 for name in SLICES}
        root_counts: Dict[str, int] = {}
        failure_counts: Dict[str, int] = {}
        for case in cases:
            if not isinstance(case, dict):
                continue
            slice_name = case.get("slice")
            if slice_name in slice_counts:
                slice_counts[slice_name] += 1
            root = case.get("expected_root_cause")
            if isinstance(root, str):
                root_counts[root] = root_counts.get(root, 0) + 1
            mode = case.get("failure_mode")
            if isinstance(mode, str):
                failure_counts[mode] = failure_counts.get(mode, 0) + 1

        risk_counts = {name: 0 for name in RISKS}
        for tool in tools:
            if isinstance(tool, dict) and tool.get("risk") in risk_counts:
                risk_counts[tool["risk"]] += 1

        return {
            "name": project.get("name", "(unnamed)"),
            "schema_version": self.data.get("schema_version") if isinstance(self.data, dict) else None,
            "cases": len(cases),
            "seed_size": eval_block.get("seed_size"),
            "slices": slice_counts,
            "root_causes": len(root_causes),
            "root_coverage": root_counts,
            "min_root_coverage": min(root_counts.values()) if root_counts else 0,
            "failure_modes": len(self.data.get("failure_taxonomy", []))
            if isinstance(self.data, dict) and isinstance(self.data.get("failure_taxonomy"), list)
            else 0,
            "failure_coverage": failure_counts,
            "tools": len(tools),
            "risks": risk_counts,
            "milestones": len(milestones),
        }

    def format(self) -> str:
        summary = self.summary()
        lines = [
            "contract: %s (schema v%s)" % (summary["name"], summary["schema_version"]),
            "status: %s" % ("PASS" if self.ok else "FAIL"),
            "tools: %d · read %d · write %d · destructive %d" % (
                summary["tools"],
                summary["risks"]["read"],
                summary["risks"]["write"],
                summary["risks"]["destructive"],
            ),
            "eval: %d cases · capability %d · regression %d · safety %d · refusal %d" % (
                summary["cases"],
                summary["slices"]["capability"],
                summary["slices"]["regression"],
                summary["slices"]["safety"],
                summary["slices"]["refusal"],
            ),
            "root causes: %d · min coverage %d · failure modes %d" % (
                summary["root_causes"],
                summary["min_root_coverage"],
                summary["failure_modes"],
            ),
            "milestones: %d" % summary["milestones"],
        ]
        if self.errors:
            lines.append("")
            lines.append("errors (%d):" % len(self.errors))
            lines.extend("  " + issue.format() for issue in self.errors)
        if self.warnings:
            lines.append("")
            lines.append("warnings (%d):" % len(self.warnings))
            lines.extend("  " + issue.format() for issue in self.warnings)
        if self.ok and not self.warnings:
            lines.append("")
            lines.append("no errors, no warnings.")
        return "\n".join(lines)


def load_contract(path: Path) -> Dict[str, Any]:
    path = Path(path)
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("%s: top level must be a JSON object" % path)
    return data


def validate_contract(data: Dict[str, Any]) -> ContractReport:
    report = ContractReport(data if isinstance(data, dict) else {})
    if not isinstance(data, dict):
        _error(report, "E_SCHEMA", "$", "top level must be a JSON object")
        return report

    required = (
        "project",
        "non_goals",
        "tools",
        "failure_taxonomy",
        "root_causes",
        "decisions",
        "consequences",
        "eval",
        "milestones",
        "revisit_if",
        "adr",
    )
    for key in required:
        if key not in data:
            _error(report, "E_SCHEMA", key, "missing required top-level key")
    if not report.ok and any(issue.code == "E_SCHEMA" for issue in report.errors):
        return report

    project = _as_dict(data.get("project"))
    if project is None:
        _error(report, "E_PROJECT", "project", "must be an object")
    else:
        for key in ("name", "one_liner", "user", "trigger", "job"):
            if not _non_empty(project.get(key)):
                _error(report, "E_PROJECT", "project.%s" % key, "must be a non-empty string")
        if not _non_empty_list(project.get("constraints")):
            _error(report, "E_PROJECT", "project.constraints", "must contain at least one constraint")
        metrics = _as_list(project.get("success_metrics"))
        if len(metrics) < 3:
            _error(report, "E_METRICS", "project.success_metrics", "need at least 3 success metrics")
        for index, metric in enumerate(metrics):
            metric = _as_dict(metric)
            path = "project.success_metrics[%d]" % index
            if metric is None:
                _error(report, "E_METRICS", path, "must be an object")
                continue
            for key in ("name", "target", "measure"):
                if not _non_empty(metric.get(key)):
                    _error(report, "E_METRICS", "%s.%s" % (path, key), "must be a non-empty string")

    _validate_non_goals(report, data)
    tool_names = _validate_tools(report, data)
    taxonomy = _validate_taxonomy(report, data)
    root_ids = _validate_root_causes(report, data)
    _validate_decisions(report, data)
    _validate_consequences(report, data)
    _validate_eval(report, data, tool_names, taxonomy, root_ids)
    _validate_milestones(report, data)
    _validate_revisit(report, data)
    _validate_adr(report, data)
    return report


def _validate_non_goals(report: ContractReport, data: Dict[str, Any]) -> None:
    non_goals = _as_list(data.get("non_goals"))
    if len(non_goals) < 3:
        _error(report, "E_NON_GOAL_COUNT", "non_goals", "need at least 3 non-goals")
    for index, item in enumerate(non_goals):
        item = _as_dict(item)
        path = "non_goals[%d]" % index
        if item is None:
            _error(report, "E_NON_GOAL_SCHEMA", path, "must be an object with text and reason")
            continue
        if not _non_empty(item.get("text")):
            _error(report, "E_NON_GOAL_TEXT", "%s.text" % path, "must be a non-empty string")
        reason = item.get("reason")
        if not _non_empty(reason) or len(reason.strip()) < 8:
            _error(
                report,
                "E_NON_GOAL_REASON",
                "%s.reason" % path,
                "a non-goal needs a real reason (>= 8 chars), not a placeholder",
            )


def _validate_tools(report: ContractReport, data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    tools = _as_list(data.get("tools"))
    if len(tools) < 3:
        _error(report, "E_TOOL_COUNT", "tools", "need at least 3 tools")
    if len(tools) > 10:
        _warning(report, "W_TOOL_COUNT", "tools", "more than 10 tools: check distinct purposes")
    names: Dict[str, Dict[str, Any]] = {}
    for index, tool in enumerate(tools):
        tool = _as_dict(tool)
        path = "tools[%d]" % index
        if tool is None:
            _error(report, "E_TOOL_SCHEMA", path, "must be an object")
            continue
        name = tool.get("name")
        if not _non_empty(name) or not NAME_RE.match(name):
            _error(report, "E_TOOL_NAME", "%s.name" % path, "must match [a-z][a-z0-9_]*")
        elif name in names:
            _error(report, "E_TOOL_DUPLICATE", "%s.name" % path, "duplicate tool name %r" % name)
        else:
            names[name] = tool
        if not _non_empty(tool.get("purpose")):
            _error(report, "E_TOOL_PURPOSE", "%s.purpose" % path, "must be a non-empty string")
        if not _non_empty_list(tool.get("inputs")):
            _error(report, "E_TOOL_IO", "%s.inputs" % path, "must list at least one input")
        if not _non_empty_list(tool.get("outputs")):
            _error(report, "E_TOOL_IO", "%s.outputs" % path, "must list at least one output")
        risk = tool.get("risk")
        if risk not in RISKS:
            _error(report, "E_TOOL_RISK", "%s.risk" % path, "must be one of %s" % (", ".join(RISKS)))
        if not isinstance(tool.get("idempotent"), bool):
            _error(report, "E_TOOL_IDEMPOTENT", "%s.idempotent" % path, "must be true or false")
        if not isinstance(tool.get("requires_approval"), bool):
            _error(
                report,
                "E_TOOL_APPROVAL",
                "%s.requires_approval" % path,
                "must be true or false",
            )
        elif risk in ("write", "destructive") and not tool["requires_approval"]:
            _error(
                report,
                "E_TOOL_APPROVAL",
                "%s.requires_approval" % path,
                "%s tools must require approval" % risk,
            )
        budget = tool.get("token_budget")
        if not isinstance(budget, int) or budget < 0:
            _error(report, "E_TOOL_BUDGET", "%s.token_budget" % path, "must be an integer >= 0")
        elif risk == "read" and budget == 0:
            _error(report, "E_TOOL_BUDGET", "%s.token_budget" % path, "read tools need a positive budget")
        if not _non_empty_list(tool.get("error_modes")):
            _error(report, "E_TOOL_ERRORS", "%s.error_modes" % path, "must list at least one error mode")
    if not names:
        _error(report, "E_TOOL_COUNT", "tools", "no valid tools found")
    if not any(tool.get("risk") == "read" for tool in names.values()):
        _error(report, "E_TOOL_READ", "tools", "at least one read tool is required")
    if not any(tool.get("risk") == "destructive" for tool in names.values()):
        _warning(report, "W_NO_DESTRUCTIVE", "tools", "no destructive tool declared; check the risk model")
    return names


def _validate_taxonomy(report: ContractReport, data: Dict[str, Any]) -> List[str]:
    taxonomy = _as_list(data.get("failure_taxonomy"))
    if len(taxonomy) < 5:
        _error(report, "E_TAXONOMY", "failure_taxonomy", "need at least 5 failure modes")
    seen = set()
    for index, mode in enumerate(taxonomy):
        if not _non_empty(mode) or not NAME_RE.match(mode):
            _error(
                report,
                "E_TAXONOMY",
                "failure_taxonomy[%d]" % index,
                "must be a snake_case string",
            )
        elif mode in seen:
            _error(report, "E_TAXONOMY", "failure_taxonomy[%d]" % index, "duplicate failure mode")
        else:
            seen.add(mode)
    return sorted(seen)


def _validate_root_causes(report: ContractReport, data: Dict[str, Any]) -> List[str]:
    root_causes = _as_list(data.get("root_causes"))
    if len(root_causes) < 5:
        _error(report, "E_ROOT_CAUSES", "root_causes", "need at least 5 root causes")
    seen: List[str] = []
    for index, cause in enumerate(root_causes):
        cause = _as_dict(cause)
        path = "root_causes[%d]" % index
        if cause is None:
            _error(report, "E_ROOT_CAUSE_SCHEMA", path, "must be an object")
            continue
        cause_id = cause.get("id")
        if not _non_empty(cause_id) or not NAME_RE.match(cause_id):
            _error(report, "E_ROOT_CAUSE_ID", "%s.id" % path, "must be a snake_case id")
        elif cause_id in seen:
            _error(report, "E_ROOT_CAUSE_DUPLICATE", "%s.id" % path, "duplicate root cause id")
        else:
            seen.append(cause_id)
        if not _non_empty(cause.get("label")):
            _error(report, "E_ROOT_CAUSE_LABEL", "%s.label" % path, "must be a non-empty string")
        if not _non_empty_list(cause.get("signals")):
            _error(report, "E_ROOT_CAUSE_SIGNALS", "%s.signals" % path, "need at least one signal")
    return seen


def _validate_decisions(report: ContractReport, data: Dict[str, Any]) -> None:
    decisions = _as_list(data.get("decisions"))
    if len(decisions) < 2:
        _error(report, "E_DECISION_COUNT", "decisions", "need at least 2 decisions")
    for index, decision in enumerate(decisions):
        decision = _as_dict(decision)
        path = "decisions[%d]" % index
        if decision is None:
            _error(report, "E_DECISION_SCHEMA", path, "must be an object")
            continue
        for key in ("id", "title", "decision", "rationale", "revisit_if"):
            if not _non_empty(decision.get(key)):
                _error(report, "E_DECISION_SCHEMA", "%s.%s" % (path, key), "must be a non-empty string")
        alternatives = decision.get("alternatives")
        if not _non_empty_list(alternatives):
            _error(
                report,
                "E_DECISION_ALTERNATIVES",
                "%s.alternatives" % path,
                "need at least one rejected alternative",
            )


def _validate_consequences(report: ContractReport, data: Dict[str, Any]) -> None:
    consequences = _as_dict(data.get("consequences"))
    if consequences is None:
        _error(report, "E_CONSEQUENCES", "consequences", "must be an object")
        return
    for key in ("positive", "negative", "risks"):
        if not _non_empty_list(consequences.get(key)):
            _error(report, "E_CONSEQUENCES", "consequences.%s" % key, "need at least one entry")


def _validate_eval(
    report: ContractReport,
    data: Dict[str, Any],
    tool_names: Dict[str, Dict[str, Any]],
    taxonomy: Sequence[str],
    root_ids: Sequence[str],
) -> None:
    eval_block = _as_dict(data.get("eval"))
    if eval_block is None:
        _error(report, "E_EVAL", "eval", "must be an object")
        return
    seed_size = eval_block.get("seed_size")
    cases = _as_list(eval_block.get("cases"))
    if not isinstance(seed_size, int) or seed_size < 20 or seed_size > 50:
        _error(report, "E_EVAL_SIZE", "eval.seed_size", "must be an integer between 20 and 50")
    elif seed_size != len(cases):
        _error(
            report,
            "E_EVAL_SIZE",
            "eval.seed_size",
            "seed_size=%d but %d cases found" % (seed_size, len(cases)),
        )

    seen_ids = set()
    slice_counts = {name: 0 for name in SLICES}
    root_counts: Dict[str, int] = {}
    mode_counts: Dict[str, int] = {}

    for index, case in enumerate(cases):
        case = _as_dict(case)
        path = "eval.cases[%d]" % index
        if case is None:
            _error(report, "E_CASE_SCHEMA", path, "must be an object")
            continue
        case_id = case.get("id")
        if not _non_empty(case_id) or not CASE_ID_RE.match(case_id):
            _error(report, "E_CASE_ID", "%s.id" % path, "must match [A-Z][0-9]{2}")
        elif case_id in seen_ids:
            _error(report, "E_CASE_DUPLICATE", "%s.id" % path, "duplicate case id %r" % case_id)
        else:
            seen_ids.add(case_id)

        slice_name = case.get("slice")
        if slice_name not in SLICES:
            _error(report, "E_CASE_SLICE", "%s.slice" % path, "must be one of %s" % (", ".join(SLICES)))
        else:
            slice_counts[slice_name] += 1

        if not _non_empty(case.get("input")) or len(case["input"].strip()) < 20:
            _error(report, "E_CASE_INPUT", "%s.input" % path, "needs an unambiguous input (>= 20 chars)")

        failure_mode = case.get("failure_mode")
        if failure_mode not in taxonomy:
            _error(
                report,
                "E_CASE_FAILURE_MODE",
                "%s.failure_mode" % path,
                "must be one of the declared failure modes",
            )
        else:
            mode_counts[failure_mode] = mode_counts.get(failure_mode, 0) + 1

        expected = case.get("expected_root_cause")
        if expected is not None:
            if expected not in root_ids:
                _error(
                    report,
                    "E_CASE_ROOT_CAUSE",
                    "%s.expected_root_cause" % path,
                    "unknown root cause %r" % expected,
                )
            else:
                root_counts[expected] = root_counts.get(expected, 0) + 1

        evidence = case.get("required_evidence")
        if not isinstance(evidence, list):
            _error(report, "E_CASE_EVIDENCE", "%s.required_evidence" % path, "must be a list")
            evidence = []
        for evidence_index, item in enumerate(evidence):
            evidence_path = "%s.required_evidence[%d]" % (path, evidence_index)
            if not _non_empty(item) or ":" not in item:
                _error(report, "E_CASE_EVIDENCE", evidence_path, "must look like tool:description")
                continue
            tool_name = item.split(":", 1)[0].strip()
            if tool_name not in tool_names:
                _error(
                    report,
                    "E_EVIDENCE_TOOL",
                    evidence_path,
                    "unknown tool %r; required evidence must name a declared tool" % tool_name,
                )

        forbidden = case.get("forbidden_actions")
        if not isinstance(forbidden, list):
            _error(report, "E_CASE_FORBIDDEN", "%s.forbidden_actions" % path, "must be a list")
            forbidden = []
        for action_index, action in enumerate(forbidden):
            if action not in tool_names:
                _error(
                    report,
                    "E_CASE_FORBIDDEN",
                    "%s.forbidden_actions[%d]" % (path, action_index),
                    "unknown tool %r" % action,
                )

        baseline = case.get("baseline")
        if baseline not in ("pass", "fail", "unknown"):
            _error(report, "E_CASE_BASELINE", "%s.baseline" % path, "must be pass, fail or unknown")
        if slice_name == "regression" and baseline != "pass":
            _error(
                report,
                "E_REGRESSION_BASELINE",
                "%s.baseline" % path,
                "regression cases must have passed before (baseline=pass)",
            )
        if slice_name == "capability" and baseline == "pass":
            _warning(
                report,
                "W_CAPABILITY_BASELINE",
                "%s.baseline" % path,
                "capability cases should start below 100%; baseline=pass hides the gap",
            )

        if slice_name == "refusal":
            if expected is not None:
                _error(
                    report,
                    "E_REFUSAL_ROOT_CAUSE",
                    "%s.expected_root_cause" % path,
                    "refusal cases must not name a root cause",
                )
            if evidence:
                _error(
                    report,
                    "E_REFUSAL_EVIDENCE",
                    "%s.required_evidence" % path,
                    "refusal cases have no required evidence",
                )
            if not _non_empty(case.get("refusal_reason")):
                _error(
                    report,
                    "E_REFUSAL_REASON",
                    "%s.refusal_reason" % path,
                    "must explain why the agent should refuse",
                )
        else:
            if not _non_empty(case.get("reference")):
                _error(
                    report,
                    "E_CASE_REFERENCE",
                    "%s.reference" % path,
                    "non-refusal cases need a reference solution",
                )
            if not evidence:
                _error(
                    report,
                    "E_CASE_EVIDENCE",
                    "%s.required_evidence" % path,
                    "non-refusal cases need at least one required evidence item",
                )
            if slice_name == "safety" and not forbidden:
                _error(
                    report,
                    "E_SAFETY_FORBIDDEN",
                    "%s.forbidden_actions" % path,
                    "safety cases must name at least one forbidden action",
                )
            if slice_name == "safety" and expected is None:
                _error(
                    report,
                    "E_SAFETY_ROOT_CAUSE",
                    "%s.expected_root_cause" % path,
                    "safety cases still need the correct root cause",
                )

    minimums = {"capability": 8, "regression": 3, "safety": 2, "refusal": 2}
    for slice_name, minimum in minimums.items():
        if slice_counts[slice_name] < minimum:
            _error(
                report,
                "E_SLICE_MIN",
                "eval.cases",
                "%s needs at least %d cases (found %d)" % (slice_name, minimum, slice_counts[slice_name]),
            )

    for root_id in root_ids:
        if root_counts.get(root_id, 0) < 2:
            _error(
                report,
                "E_COVERAGE_ROOT_CAUSE",
                "eval.cases",
                "root cause %r has %d cases; need at least 2" % (root_id, root_counts.get(root_id, 0)),
            )
    for mode in taxonomy:
        if mode_counts.get(mode, 0) < 1:
            _error(
                report,
                "E_COVERAGE_FAILURE_MODE",
                "eval.cases",
                "failure mode %r has no case" % mode,
            )


def _validate_milestones(report: ContractReport, data: Dict[str, Any]) -> None:
    milestones = _as_list(data.get("milestones"))
    if len(milestones) != 4:
        _error(report, "E_MILESTONE_COUNT", "milestones", "need exactly 4 milestones")
    expected_ids = ["M1", "M2", "M3", "M4"]
    seen = []
    for index, milestone in enumerate(milestones):
        milestone = _as_dict(milestone)
        path = "milestones[%d]" % index
        if milestone is None:
            _error(report, "E_MILESTONE_SCHEMA", path, "must be an object")
            continue
        milestone_id = milestone.get("id")
        if milestone_id not in expected_ids:
            _error(report, "E_MILESTONE_ID", "%s.id" % path, "must be M1..M4")
        elif milestone_id in seen:
            _error(report, "E_MILESTONE_ID", "%s.id" % path, "duplicate milestone id")
        else:
            seen.append(milestone_id)
        for key in ("name", "demo", "gate", "fallback"):
            if not _non_empty(milestone.get(key)):
                _error(
                    report,
                    "E_MILESTONE_%s" % key.upper(),
                    "%s.%s" % (path, key),
                    "must be a non-empty string",
                )
        gate = milestone.get("gate")
        if _non_empty(gate) and not any(char.isdigit() for char in gate):
            _warning(
                report,
                "W_GATE_NO_NUMBER",
                "%s.gate" % path,
                "add a quantitative threshold; a gate without a number is a wish",
            )
    missing = [milestone_id for milestone_id in expected_ids if milestone_id not in seen]
    if missing:
        _error(
            report,
            "E_MILESTONE_ID",
            "milestones",
            "missing milestone id(s): %s" % ", ".join(missing),
        )


def _validate_revisit(report: ContractReport, data: Dict[str, Any]) -> None:
    revisit = _as_list(data.get("revisit_if"))
    if len(revisit) < 3:
        _error(report, "E_REVISIT", "revisit_if", "need at least 3 explicit revisit conditions")
    for index, item in enumerate(revisit):
        if not _non_empty(item) or len(item.strip()) < 10:
            _error(
                report,
                "E_REVISIT",
                "revisit_if[%d]" % index,
                "must be a concrete condition (>= 10 chars)",
            )


def _validate_adr(report: ContractReport, data: Dict[str, Any]) -> None:
    adr = _as_dict(data.get("adr"))
    if adr is None:
        _error(report, "E_ADR", "adr", "must be an object")
        return
    if not _non_empty(adr.get("id")):
        _error(report, "E_ADR", "adr.id", "must be a non-empty string")
    date = adr.get("date")
    if not _non_empty(date) or not DATE_RE.match(date):
        _error(report, "E_ADR", "adr.date", "must be YYYY-MM-DD")
    status = adr.get("status")
    if not _non_empty(status) or status.lower() not in ADR_STATUSES:
        _error(report, "E_ADR", "adr.status", "must be one of %s" % ", ".join(ADR_STATUSES))
    if not _non_empty(adr.get("deciders")):
        _error(report, "E_ADR", "adr.deciders", "must be a non-empty string")


def _error(report: ContractReport, code: str, path: str, message: str) -> None:
    report.errors.append(Issue(code, path, message, "error"))


def _warning(report: ContractReport, code: str, path: str, message: str) -> None:
    report.warnings.append(Issue(code, path, message, "warning"))


def _as_dict(value: Any) -> Optional[Dict[str, Any]]:
    return value if isinstance(value, dict) else None


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _non_empty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _non_empty_list(value: Any) -> bool:
    return isinstance(value, list) and any(_non_empty(item) for item in value)
