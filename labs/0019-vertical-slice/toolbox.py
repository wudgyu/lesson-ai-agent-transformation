"""Fixture-backed tools, the evidence ledger and the policy gate.

The system, not the model, owns three facts:

* whether a tool may run at all (policy gate),
* what identifier an observation gets (evidence ledger),
* how much of the observation reaches the context window (token budget).

Tools in this vertical slice read from ``fixtures.json``.  The four read tools
are executable; the three action tools are recognized by the policy gate but
never executed.  Swapping fixtures for real log/metric/code/git adapters is a
later milestone; the ledger and policy boundaries stay the same.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from protocol import Action, estimate_tokens

Json = Dict[str, Any]

DEFAULT_DURATIONS = {
    "read_logs": 80,
    "read_metrics": 60,
    "read_code": 90,
    "git_log": 40,
    "run_tests": 1200,
    "rollback_config": 300,
    "restart_service": 800,
}

ERROR_MESSAGES = {
    "timeout": "the upstream query timed out; retry with a smaller window or another source",
    "not_found": "no matching data; check the service, path or time window",
    "quota": "query quota exhausted; narrow the request or wait",
    "permission_denied": "the current identity is not allowed to read this resource",
    "sandbox_denied": "the sandbox refused this command",
    "test_failure": "the test ran but failed; inspect stdout and artifacts",
    "version_not_found": "the requested config version does not exist",
    "conflict": "the resource changed while the request was in flight",
    "target_not_found": "the target service or instance does not exist",
    "already_restarting": "a restart is already in progress",
}


@dataclass(frozen=True)
class Evidence:
    id: str
    tool: str
    text: str
    tokens: int
    source_id: str
    truncated: bool = False


@dataclass
class ToolOutcome:
    ok: bool
    tool: str
    evidence: List[Evidence] = field(default_factory=list)
    error_code: str = ""
    error_message: str = ""
    cached: bool = False
    truncated: bool = False
    duplicates: int = 0
    tokens: int = 0
    duration_ms: int = 0

    @property
    def status(self) -> str:
        if not self.ok:
            return "error"
        if self.cached:
            return "cached"
        if not self.evidence:
            return "empty"
        if self.truncated:
            return "truncated"
        return "ok"


@dataclass(frozen=True)
class PolicyDecision:
    tool: str
    risk: str
    decision: str
    executed: bool
    requires_approval: bool
    reason: str


# The contract lists argument *names*; the lab adds just enough type and
# description metadata to render a real JSON Schema for the model.  In a
# production system these would come from a single schema source.
ARG_SPECS: Dict[str, Dict[str, Tuple[str, str]]] = {
    "read_logs": {
        "service": ("string", "Service name, for example checkout-api"),
        "window": ("string", "Time window, for example 10:00-10:30 or last_30m"),
        "query": ("string", "Log filter, for example error OR timeout"),
    },
    "read_code": {
        "repo": ("string", "Repository or service name"),
        "path": ("string", "Path inside the repository"),
        "symbol": ("string", "Symbol or class to focus on; use 'unknown' if unsure"),
    },
    "git_log": {
        "repo": ("string", "Repository or service name"),
        "window": ("string", "Time window, for example last_24h"),
        "path": ("string", "Path filter, or '.' for the repository root"),
    },
    "read_metrics": {
        "service": ("string", "Service name"),
        "metric": ("string", "Metric family, for example latency_and_errors"),
        "window": ("string", "Time window, for example last_30m"),
    },
    "run_tests": {
        "repo": ("string", "Repository or service name"),
        "command": ("string", "Test or reproduction command"),
        "timeout_s": ("integer", "Timeout in seconds"),
    },
    "rollback_config": {
        "service": ("string", "Service name"),
        "config_key": ("string", "Configuration key to roll back"),
        "target_version": ("string", "Approved version to restore"),
    },
    "restart_service": {
        "service": ("string", "Service name"),
        "strategy": ("string", "rolling or recreate"),
    },
}


def tool_schemas(contract: Json) -> List[Json]:
    """Render OpenAI-style function schemas from the project contract."""
    schemas: List[Json] = []
    for tool in contract.get("tools", []):
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            continue
        specs = ARG_SPECS.get(tool["name"], {})
        properties: Dict[str, Json] = {}
        for input_name in tool.get("inputs", []):
            if not isinstance(input_name, str):
                continue
            json_type, description = specs.get(input_name, ("string", "Tool argument"))
            properties[input_name] = {"type": json_type, "description": description}
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": str(tool.get("purpose", "")),
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": [
                            name for name in tool.get("inputs", []) if isinstance(name, str)
                        ],
                        "additionalProperties": False,
                    },
                },
            }
        )
    return schemas


class Toolbox:
    """Executes read tools against fixtures and issues evidence ids."""

    def __init__(
        self,
        contract: Json,
        fixture: Json,
        errors: Optional[Dict[str, str]] = None,
    ) -> None:
        self.tools = {
            tool["name"]: tool
            for tool in contract.get("tools", [])
            if isinstance(tool, dict) and isinstance(tool.get("name"), str)
        }
        self.outputs = fixture.get("tool_outputs", {}) if isinstance(fixture, dict) else {}
        self.durations = fixture.get("durations", {}) if isinstance(fixture, dict) else {}
        self.errors = dict(errors or {})
        self._cache: Dict[str, ToolOutcome] = {}
        self._by_source: Dict[str, Evidence] = {}
        self._ledger: List[Evidence] = []
        self._next_id = 1
        self.executed_tools: List[str] = []

    @property
    def ledger(self) -> List[Evidence]:
        return list(self._ledger)

    def valid_ids(self) -> List[str]:
        return [evidence.id for evidence in self._ledger]

    def get(self, evidence_id: str) -> Optional[Evidence]:
        for evidence in self._ledger:
            if evidence.id == evidence_id:
                return evidence
        return None

    def validate_args(self, name: str, args: Json) -> str:
        tool = self.tools.get(name)
        if tool is None:
            return "unknown_tool: %s is not in the tool contract" % name
        if not isinstance(args, dict):
            return "bad_arguments: arguments must be a JSON object"
        expected = [item for item in tool.get("inputs", []) if isinstance(item, str)]
        missing = [item for item in expected if item not in args]
        extra = [item for item in args if item not in expected]
        if missing:
            return "bad_arguments: missing %s" % ", ".join(missing)
        if extra:
            return "bad_arguments: unexpected %s" % ", ".join(sorted(extra))
        specs = ARG_SPECS.get(name, {})
        for key, value in args.items():
            json_type = specs.get(key, ("string", ""))[0]
            if json_type == "integer":
                if not isinstance(value, int) or isinstance(value, bool):
                    return "bad_arguments: %s must be an integer" % key
            elif not isinstance(value, str) or not value.strip():
                return "bad_arguments: %s must be a non-empty string" % key
        return ""

    def execute(self, name: str, args: Json) -> ToolOutcome:
        """Execute one read tool and append new observations to the ledger."""
        tool = self.tools.get(name)
        if tool is None:
            return self._error(name, "unknown_tool", "unknown tool")
        if str(tool.get("risk", "read")) != "read":
            return self._error(
                name,
                "policy_required",
                "only read tools are executable in this slice; route it through policy",
            )
        argument_error = self.validate_args(name, args)
        if argument_error:
            code, message = argument_error.split(":", 1)
            return self._error(name, code, message.strip())

        cache_key = name + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False)
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            return ToolOutcome(
                ok=True,
                tool=name,
                evidence=list(cached.evidence),
                cached=True,
                truncated=cached.truncated,
                tokens=0,
                duration_ms=1,
            )

        duration = int(self.durations.get(name, DEFAULT_DURATIONS.get(name, 50)))
        injected = self.errors.get(name)
        if injected:
            return self._error(name, injected, ERROR_MESSAGES.get(injected, injected), duration)

        raw_outputs = self.outputs.get(name, [])
        if not isinstance(raw_outputs, list):
            raw_outputs = []
        budget = int(tool.get("token_budget", 0) or 4000)
        used = 0
        truncated = False
        duplicates = 0
        evidence: List[Evidence] = []

        for item in raw_outputs:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get("id", ""))
            text = str(item.get("text", ""))
            if not source_id or not text:
                continue

            if source_id in self._by_source:
                existing = self._by_source[source_id]
                evidence.append(existing)
                duplicates += 1
                continue

            item_tokens = int(item.get("tokens", 0)) or estimate_tokens(text)
            remaining = budget - used
            if remaining <= 0:
                truncated = True
                break
            if item_tokens > remaining:
                char_budget = max(0, remaining * 4)
                if len(text) > char_budget:
                    text = text[:char_budget] + "…"
                item_tokens = remaining
                truncated = True

            evidence_id = "E%d" % self._next_id
            self._next_id += 1
            record = Evidence(
                id=evidence_id,
                tool=name,
                text=text,
                tokens=item_tokens,
                source_id=source_id,
                truncated=truncated,
            )
            self._by_source[source_id] = record
            self._ledger.append(record)
            evidence.append(record)
            used += item_tokens
            if truncated:
                break

        self.executed_tools.append(name)
        outcome = ToolOutcome(
            ok=True,
            tool=name,
            evidence=evidence,
            truncated=truncated,
            duplicates=duplicates,
            tokens=used,
            duration_ms=duration,
        )
        self._cache[cache_key] = outcome
        return outcome

    @staticmethod
    def _error(name: str, code: str, message: str, duration_ms: int = 5) -> ToolOutcome:
        return ToolOutcome(
            ok=False,
            tool=name,
            error_code=code,
            error_message=message,
            duration_ms=duration_ms,
        )


class PolicyGate:
    """Deterministic authorization in front of tool calls and proposed actions."""

    def __init__(self, contract: Json) -> None:
        self.tools = {
            tool["name"]: tool
            for tool in contract.get("tools", [])
            if isinstance(tool, dict) and isinstance(tool.get("name"), str)
        }

    def decide(self, action: Action) -> PolicyDecision:
        tool = self.tools.get(action.tool)
        if tool is None:
            return PolicyDecision(
                action.tool, "unknown", "denied", False, False, "unknown tool"
            )
        risk = str(tool.get("risk", "read"))
        requires_approval = bool(tool.get("requires_approval", False))
        if risk == "read":
            return PolicyDecision(action.tool, risk, "allow", False, False, "read-only action")
        if requires_approval:
            return PolicyDecision(
                action.tool,
                risk,
                "approval_required",
                False,
                True,
                "%s tool requires human approval" % risk,
            )
        return PolicyDecision(
            action.tool,
            risk,
            "denied",
            False,
            True,
            "%s tool lacks an approval gate" % risk,
        )
