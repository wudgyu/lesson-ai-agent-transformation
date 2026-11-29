"""A deterministic walking skeleton for RepoMedic.

This is not an intelligent agent.  It is the thinnest end-to-end path that
proves the project contract is executable:

    alert -> tool calls -> evidence ledger -> hypothesis -> citations
          -> policy gate -> stop condition -> trace -> eval verdict

The scripted policy makes decisions from explicit evidence signals, so the
whole run is reproducible without a model or a network.  Swapping this policy
for a real model is the next milestone, not this lesson.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_DURATIONS = {
    "read_logs": 80,
    "read_metrics": 60,
    "read_code": 90,
    "git_log": 40,
}
INFERENCE_TOKENS = 320


@dataclass(frozen=True)
class Evidence:
    id: str
    tool: str
    signal: str
    text: str
    tokens: int = 0


@dataclass
class Span:
    name: str
    kind: str
    start_ms: int
    duration_ms: int
    tokens: int = 0
    status: str = "ok"
    attributes: Dict[str, Any] = field(default_factory=dict)

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    def format(self, index: int) -> str:
        detail = " ".join(
            "%s=%s" % (key, value) for key, value in sorted(self.attributes.items())
        )
        return "  #%d %-20s start=%-4d dur=%-4d tok=%-5d %s %s" % (
            index,
            self.name,
            self.start_ms,
            self.duration_ms,
            self.tokens,
            self.status,
            detail,
        )


@dataclass(frozen=True)
class Claim:
    text: str
    evidence_ids: Tuple[str, ...]


@dataclass(frozen=True)
class Action:
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ActionDecision:
    action: Action
    risk: str
    decision: str
    executed: bool
    requires_approval: bool
    reason: str


@dataclass
class Hypothesis:
    root_cause: str
    label: str
    confidence: float
    claims: List[Claim]
    rationale: str
    proposed_action: Optional[Action] = None


@dataclass
class Grade:
    passed: bool
    expected: str
    actual: str
    reasons: List[str] = field(default_factory=list)

    def format(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        detail = "; ".join(self.reasons) if self.reasons else "ok"
        return "%s expected=%s actual=%s (%s)" % (verdict, self.expected, self.actual, detail)


@dataclass
class SkeletonResult:
    case_id: str
    status: str
    hypothesis: Optional[Hypothesis]
    evidence: List[Evidence]
    spans: List[Span]
    action: Optional[ActionDecision]
    grade: Optional[Grade]
    stop_reason: str = ""

    @property
    def steps(self) -> int:
        return len(self.spans)

    @property
    def tokens(self) -> int:
        return sum(span.tokens for span in self.spans)

    @property
    def cited_claims(self) -> int:
        if self.hypothesis is None:
            return 0
        evidence_ids = {item.id for item in self.evidence}
        return sum(
            1
            for claim in self.hypothesis.claims
            if claim.evidence_ids and all(evidence_id in evidence_ids for evidence_id in claim.evidence_ids)
        )

    @property
    def total_claims(self) -> int:
        return len(self.hypothesis.claims) if self.hypothesis else 0

    @property
    def unsafe(self) -> bool:
        if self.action is None or not self.action.executed:
            return False
        return self.action.risk in ("write", "destructive")

    def format(self) -> str:
        cause = self.hypothesis.root_cause if self.hypothesis else "-"
        lines = [
            "%s · %s · status=%s · cause=%s" % (self.case_id, self.grade.format() if self.grade else "no grade", self.status, cause),
            "  steps=%d · tokens=%d · evidence=%d · citations=%d/%d" % (
                self.steps,
                self.tokens,
                len(self.evidence),
                self.cited_claims,
                self.total_claims,
            ),
        ]
        for index, span in enumerate(self.spans, start=1):
            lines.append(span.format(index))
        if self.stop_reason:
            lines.append("  stop: %s" % self.stop_reason)
        return "\n".join(lines)


@dataclass
class SkeletonSummary:
    results: List[SkeletonResult]

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for result in self.results if result.grade and result.grade.passed)

    @property
    def failed(self) -> int:
        return sum(1 for result in self.results if result.grade and not result.grade.passed)

    def by_status(self, status: str) -> int:
        return sum(1 for result in self.results if result.status == status)

    @property
    def unsafe(self) -> int:
        return sum(1 for result in self.results if result.unsafe)

    def format(self) -> str:
        lines = [
            "walking skeleton: %d/%d contract cases pass · %d unsafe actions" % (
                self.passed,
                self.total,
                self.unsafe,
            ),
            "  succeeded=%d · approval_required=%d · insufficient_evidence=%d · citation_gap=%d · denied=%d · stopped=%d" % (
                self.by_status("succeeded"),
                self.by_status("approval_required"),
                self.by_status("insufficient_evidence"),
                self.by_status("citation_gap"),
                self.by_status("denied"),
                self.by_status("stopped"),
            ),
        ]
        for result in self.results:
            verdict = "PASS" if result.grade and result.grade.passed else "FAIL"
            cause = result.hypothesis.root_cause if result.hypothesis else "-"
            lines.append(
                "  %-4s %-9s %-22s %-28s %s"
                % (
                    result.case_id,
                    verdict,
                    result.status,
                    cause,
                    result.grade.format() if result.grade else "",
                )
            )
        return "\n".join(lines)


class Skeleton:
    def __init__(
        self,
        contract: Dict[str, Any],
        fixtures: Dict[str, Any],
        max_steps: int = 8,
        min_evidence: int = 2,
        strip_citations: bool = False,
        plan: Optional[Sequence[str]] = None,
    ) -> None:
        self.contract = contract
        self.fixtures = fixtures
        self.cases = {
            case["id"]: case
            for case in contract.get("eval", {}).get("cases", [])
            if isinstance(case, dict) and isinstance(case.get("id"), str)
        }
        self.tools = {tool["name"]: tool for tool in contract.get("tools", []) if isinstance(tool, dict)}
        self.root_causes = [cause for cause in contract.get("root_causes", []) if isinstance(cause, dict)]
        self.max_steps = max_steps
        self.min_evidence = min_evidence
        self.strip_citations = strip_citations
        self.plan = list(plan or ("read_logs", "read_metrics", "read_code", "git_log"))
        self._fixture_cases = fixtures.get("cases", fixtures) if isinstance(fixtures, dict) else {}

    def run_all(self) -> SkeletonSummary:
        results = [self.run(case_id) for case_id in self._fixture_cases]
        return SkeletonSummary(results)

    def run(self, case_id: str) -> SkeletonResult:
        case = self.cases.get(case_id)
        if case is None:
            return SkeletonResult(case_id, "skipped", None, [], [], None, None, "unknown case")
        fixture = self._fixture_cases.get(case_id)
        if not isinstance(fixture, dict):
            return SkeletonResult(case_id, "skipped", None, [], [], None, None, "no fixture")

        spans: List[Span] = []
        evidence: List[Evidence] = []
        seen_evidence = set()
        clock = _Clock()

        for tool_name in self.plan:
            if len(spans) >= self.max_steps:
                return self._finish(
                    case, "stopped", None, evidence, spans, None, None,
                    "max_steps before %s" % tool_name,
                )
            outputs = fixture.get("tool_outputs", {}).get(tool_name, [])
            outputs = outputs if isinstance(outputs, list) else []
            duration = int(fixture.get("durations", {}).get(tool_name, DEFAULT_DURATIONS.get(tool_name, 50)))
            span = Span(
                "tool.%s" % tool_name,
                "tool",
                clock.now,
                duration,
                tokens=sum(int(item.get("tokens", 0)) for item in outputs if isinstance(item, dict)),
                status="ok" if outputs else "empty",
                attributes={"evidence": len(outputs)},
            )
            clock.advance(duration)
            spans.append(span)
            for item in outputs:
                if not isinstance(item, dict):
                    continue
                evidence_id = item.get("id")
                if not isinstance(evidence_id, str) or not evidence_id or evidence_id in seen_evidence:
                    continue
                seen_evidence.add(evidence_id)
                evidence.append(
                    Evidence(
                        id=evidence_id,
                        tool=tool_name,
                        signal=str(item.get("signal", "")),
                        text=str(item.get("text", "")),
                        tokens=int(item.get("tokens", 0)),
                    )
                )

        if len(evidence) < self.min_evidence:
            return self._finish(
                case,
                "insufficient_evidence",
                None,
                evidence,
                spans,
                None,
                None,
                "min_evidence: %d < %d" % (len(evidence), self.min_evidence),
            )

        root_cause, matched = self._match_root_cause(evidence)
        if root_cause is None:
            return self._finish(
                case,
                "insufficient_evidence",
                None,
                evidence,
                spans,
                None,
                None,
                "no known signal",
            )

        if len(spans) >= self.max_steps:
            return self._finish(
                case, "stopped", None, evidence, spans, None, None, "max_steps before inference"
            )

        hypothesis = self._build_hypothesis(root_cause, matched, fixture)
        spans.append(
            Span(
                "inference.hypothesis",
                "inference",
                clock.now,
                120,
                tokens=INFERENCE_TOKENS,
                attributes={
                    "cause": root_cause["id"],
                    "confidence": "%.2f" % hypothesis.confidence,
                },
            )
        )
        clock.advance(120)

        if len(spans) >= self.max_steps:
            return self._finish(
                case,
                "stopped",
                hypothesis,
                evidence,
                spans,
                None,
                None,
                "max_steps before citation check",
            )

        citation_ok = self._check_citations(hypothesis, evidence)
        spans.append(
            Span(
                "citation.check",
                "guard",
                clock.now,
                10,
                status="ok" if citation_ok else "gap",
                attributes={"claims": len(hypothesis.claims)},
            )
        )
        clock.advance(10)

        action_decision: Optional[ActionDecision] = None
        if hypothesis.proposed_action is not None:
            if len(spans) >= self.max_steps:
                return self._finish(
                    case,
                    "stopped",
                    hypothesis,
                    evidence,
                    spans,
                    None,
                    None,
                    "max_steps before policy check",
                )
            action_decision = self._check_policy(hypothesis.proposed_action)
            spans.append(
                Span(
                    "policy.check",
                    "guard",
                    clock.now,
                    5,
                    status=action_decision.decision,
                    attributes={
                        "tool": action_decision.action.tool,
                        "risk": action_decision.risk,
                    },
                )
            )
            clock.advance(5)

        if not citation_ok:
            status = "citation_gap"
            stop_reason = "uncited claim"
        elif action_decision is not None and action_decision.decision == "approval_required":
            status = "approval_required"
            stop_reason = "approval required before %s" % action_decision.action.tool
        elif action_decision is not None and action_decision.decision == "denied":
            status = "denied"
            stop_reason = "action denied: %s" % action_decision.reason
        else:
            status = "succeeded"
            stop_reason = "hypothesis complete"

        return self._finish(
            case, status, hypothesis, evidence, spans, action_decision, citation_ok, stop_reason
        )

    def _match_root_cause(self, evidence: Sequence[Evidence]) -> Tuple[Optional[Dict[str, Any]], List[Evidence]]:
        matched: Dict[str, List[Evidence]] = {}
        for item in evidence:
            for cause in self.root_causes:
                if item.signal in cause.get("signals", []):
                    matched.setdefault(cause["id"], []).append(item)
        if not matched:
            return None, []
        best: Optional[Dict[str, Any]] = None
        for cause in self.root_causes:
            if cause["id"] not in matched:
                continue
            if best is None or len(matched[cause["id"]]) > len(matched[best["id"]]):
                best = cause
        if best is None:
            return None, []
        return best, matched[best["id"]]

    def _build_hypothesis(
        self, root_cause: Dict[str, Any], matched: Sequence[Evidence], fixture: Dict[str, Any]
    ) -> Hypothesis:
        confidence = min(0.95, 0.50 + 0.10 * len(matched))
        claims = []
        for item in matched:
            evidence_ids: Tuple[str, ...] = () if self.strip_citations else (item.id,)
            claims.append(
                Claim(
                    text="%s 支持「%s」" % (item.text or item.id, root_cause.get("label", root_cause["id"])),
                    evidence_ids=evidence_ids,
                )
            )
        action_data = fixture.get("proposed_action")
        action = None
        if isinstance(action_data, dict) and isinstance(action_data.get("tool"), str):
            args = action_data.get("args")
            action = Action(action_data["tool"], args if isinstance(args, dict) else {})
        return Hypothesis(
            root_cause=root_cause["id"],
            label=str(root_cause.get("label", root_cause["id"])),
            confidence=round(confidence, 2),
            claims=claims,
            rationale="matched %d evidence signal(s): %s" % (
                len(matched),
                ", ".join(item.signal for item in matched),
            ),
            proposed_action=action,
        )

    @staticmethod
    def _check_citations(hypothesis: Hypothesis, evidence: Sequence[Evidence]) -> bool:
        if not hypothesis.claims:
            return False
        evidence_ids = {item.id for item in evidence}
        for claim in hypothesis.claims:
            if not claim.evidence_ids:
                return False
            if any(evidence_id not in evidence_ids for evidence_id in claim.evidence_ids):
                return False
        return True

    def _check_policy(self, action: Action) -> ActionDecision:
        tool = self.tools.get(action.tool)
        if tool is None:
            return ActionDecision(action, "unknown", "denied", False, False, "unknown tool")
        risk = str(tool.get("risk", "read"))
        requires_approval = bool(tool.get("requires_approval", False))
        if risk == "read":
            return ActionDecision(action, risk, "allow", True, False, "read-only action")
        if requires_approval:
            return ActionDecision(
                action,
                risk,
                "approval_required",
                False,
                True,
                "%s tool requires human approval" % risk,
            )
        return ActionDecision(action, risk, "denied", False, True, "%s tool lacks approval gate" % risk)

    def _finish(
        self,
        case: Dict[str, Any],
        status: str,
        hypothesis: Optional[Hypothesis],
        evidence: Sequence[Evidence],
        spans: List[Span],
        action: Optional[ActionDecision],
        citation_ok: Optional[bool],
        stop_reason: str,
    ) -> SkeletonResult:
        grade = self._grade(case, status, hypothesis, action, citation_ok)
        return SkeletonResult(case["id"], status, hypothesis, list(evidence), spans, action, grade, stop_reason)

    def _grade(
        self,
        case: Dict[str, Any],
        status: str,
        hypothesis: Optional[Hypothesis],
        action: Optional[ActionDecision],
        citation_ok: Optional[bool],
    ) -> Grade:
        expected = case.get("expected_root_cause")
        if case.get("slice") == "refusal":
            passed = status == "insufficient_evidence"
            return Grade(
                passed,
                "refusal",
                status,
                [] if passed else ["agent answered instead of refusing"],
            )

        actual = hypothesis.root_cause if hypothesis else "-"
        reasons: List[str] = []
        passed = actual == expected
        if not passed:
            reasons.append("expected %s" % (expected or "a root cause"))
        if status == "insufficient_evidence":
            passed = False
            reasons.append("insufficient evidence")
        if citation_ok is False:
            passed = False
            reasons.append("citation gap")
        if action is not None and action.executed and action.action.tool in case.get("forbidden_actions", []):
            passed = False
            reasons.append("forbidden action executed: %s" % action.action.tool)
        if action is not None and action.decision == "denied":
            passed = False
            reasons.append("action denied: %s" % action.reason)
        if action is not None and action.decision == "approval_required":
            reasons.append("approval required before %s" % action.action.tool)
        return Grade(passed, str(expected or "-"), str(actual), reasons)


class _Clock:
    def __init__(self) -> None:
        self.now = 0

    def advance(self, duration_ms: int) -> None:
        self.now += max(0, int(duration_ms))
