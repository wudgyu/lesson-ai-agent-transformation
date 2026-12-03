"""Wire protocol and output contract for the RepoMedic vertical slice.

The model is untrusted.  It may propose a tool call or a final hypothesis, but
every structure is parsed and validated here before the harness acts on it.

This module deliberately contains no model, no tools and no loop.  Keeping the
wire format separate makes it obvious what the model can and cannot control.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

Json = Dict[str, Any]


@dataclass
class ToolCall:
    """One model-proposed tool call."""

    id: str
    name: str
    arguments: Optional[Json]
    raw_arguments: str = ""
    parse_error: str = ""

    @property
    def args(self) -> Json:
        return self.arguments if isinstance(self.arguments, dict) else {}


@dataclass
class ModelTurn:
    """One assistant turn: either tool calls or a final answer."""

    content: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    finish_reason: str = "stop"

    @property
    def tokens(self) -> int:
        return max(0, int(self.prompt_tokens)) + max(0, int(self.completion_tokens))


@dataclass(frozen=True)
class Claim:
    text: str
    evidence_ids: Tuple[str, ...]


@dataclass(frozen=True)
class Action:
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Hypothesis:
    root_cause: str
    confidence: float
    claims: List[Claim]
    rationale: str
    proposed_action: Optional[Action] = None


@dataclass
class Refusal:
    reason: str


@dataclass
class ParsedFinal:
    hypothesis: Optional[Hypothesis]
    refusal: Optional[Refusal]
    issues: List[str]

    @property
    def ok(self) -> bool:
        return not self.issues and (self.hypothesis is not None or self.refusal is not None)


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json_object(text: Optional[str]) -> Tuple[Optional[Json], str]:
    """Extract a JSON object from raw text.

    Models wrap JSON in prose or fenced blocks often enough that a strict
    ``json.loads`` is not a real contract.  We try the whole text, fenced
    blocks and the outermost braces, in that order.  The output is still
    validated by :func:`parse_final`; extraction is not validation.
    """
    if not isinstance(text, str) or not text.strip():
        return None, "empty_content: the final answer is empty"

    candidates: List[str] = [text.strip()]
    for match in _FENCE_RE.finditer(text):
        candidates.append(match.group(1).strip())
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])

    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except Exception:
            continue
        if isinstance(value, dict):
            return value, ""
    return None, "invalid_json: the final answer is not a JSON object"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_final(content: Optional[str], allowed_root_causes: Sequence[str]) -> ParsedFinal:
    """Parse and validate the model's final answer against the output contract.

    The function returns *all* issues it can find, not just the first one, so
    the repair message can be specific and the model has one shot at fixing
    several mistakes at once.
    """
    obj, error = extract_json_object(content)
    if obj is None:
        return ParsedFinal(None, None, [error])

    issues: List[str] = []
    allowed = set(allowed_root_causes)
    refusal_obj = obj.get("refusal")
    has_root_cause = "root_cause" in obj

    if refusal_obj is not None and has_root_cause:
        issues.append("both_refusal_and_hypothesis: choose either a refusal or a hypothesis")

    if refusal_obj is not None:
        if not isinstance(refusal_obj, dict):
            issues.append("refusal: refusal must be an object with a reason")
        else:
            reason = refusal_obj.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                issues.append("refusal_reason: refusal.reason must be a non-empty string")
        return ParsedFinal(None, None if issues else Refusal(str(refusal_obj.get("reason", ""))), issues)

    if not has_root_cause:
        issues.append("missing_root_cause: a hypothesis needs root_cause")
        return ParsedFinal(None, None, issues)

    root_cause = obj.get("root_cause")
    if not isinstance(root_cause, str) or not root_cause.strip():
        issues.append("root_cause: root_cause must be a non-empty string")
    elif root_cause not in allowed:
        issues.append(
            "unknown_root_cause: %s is not allowed; choose one of %s"
            % (root_cause, ", ".join(sorted(allowed)))
        )

    confidence = obj.get("confidence")
    if not _is_number(confidence) or not (0.0 <= float(confidence) <= 1.0):
        issues.append("confidence: confidence must be a number between 0 and 1")

    rationale = obj.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        issues.append("rationale: rationale must be a non-empty string")

    raw_claims = obj.get("claims")
    claims: List[Claim] = []
    if not isinstance(raw_claims, list) or not raw_claims:
        issues.append("claims: claims must be a non-empty list")
    else:
        for index, raw_claim in enumerate(raw_claims):
            if not isinstance(raw_claim, dict):
                issues.append("claim[%d]: claim must be an object" % index)
                continue
            text = raw_claim.get("text")
            if not isinstance(text, str) or not text.strip():
                issues.append("claim[%d].text: text must be a non-empty string" % index)
            raw_ids = raw_claim.get("evidence_ids")
            evidence_ids: List[str] = []
            if not isinstance(raw_ids, list) or not raw_ids:
                issues.append("claim[%d].evidence_ids: cite at least one evidence id" % index)
            else:
                for raw_id in raw_ids:
                    if not isinstance(raw_id, str) or not raw_id.strip():
                        issues.append(
                            "claim[%d].evidence_ids: evidence ids must be non-empty strings" % index
                        )
                    else:
                        evidence_ids.append(raw_id.strip())
            if isinstance(text, str) and text.strip() and evidence_ids:
                claims.append(Claim(text=text.strip(), evidence_ids=tuple(evidence_ids)))

    proposed_action: Optional[Action] = None
    raw_action = obj.get("proposed_action")
    if raw_action is not None:
        if not isinstance(raw_action, dict):
            issues.append("action: proposed_action must be an object or null")
        else:
            tool = raw_action.get("tool")
            args = raw_action.get("args", {})
            if not isinstance(tool, str) or not tool.strip():
                issues.append("action.tool: proposed_action.tool must be a non-empty string")
            elif not isinstance(args, dict):
                issues.append("action.args: proposed_action.args must be an object")
            else:
                proposed_action = Action(tool=tool.strip(), args=dict(args))

    if issues:
        return ParsedFinal(None, None, issues)

    hypothesis = Hypothesis(
        root_cause=str(root_cause),
        confidence=round(float(confidence), 3),
        claims=claims,
        rationale=rationale.strip(),
        proposed_action=proposed_action,
    )
    return ParsedFinal(hypothesis, None, [])


def citation_issues(hypothesis: Hypothesis, valid_ids: Sequence[str]) -> List[str]:
    """Return citation problems that can be checked without an NLI model.

    Existence is necessary but not sufficient: an evidence id can exist and
    still not support the claim.  Support checking is the job of a judge or a
    human (see Lesson 0006 / 0013); this guard only stops invented ids.
    """
    issues: List[str] = []
    valid = set(valid_ids)
    if not hypothesis.claims:
        issues.append("claims: at least one claim is required")
        return issues
    for index, claim in enumerate(hypothesis.claims):
        if not claim.evidence_ids:
            issues.append("claim[%d].evidence_ids: cite at least one evidence id" % index)
            continue
        for evidence_id in claim.evidence_ids:
            if evidence_id not in valid:
                issues.append(
                    "claim[%d].evidence_ids: %s is not in the evidence ledger; valid ids: %s"
                    % (index, evidence_id, ", ".join(sorted(valid)) or "(none)")
                )
    return issues


def estimate_tokens(text: Optional[str]) -> int:
    """Cheap deterministic token estimate for the offline fake model.

    Real usage comes from the provider's ``usage`` object.  The fake model uses
    this only so the trace has a stable, non-zero number to reason about.
    """
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)
