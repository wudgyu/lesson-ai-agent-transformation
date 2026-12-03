"""A deterministic stand-in for an OpenAI-style chat model.

The fake model exists so the loop, guards and eval can be tested without a
network or an API key.  It reads tool results from the transcript, maps tool
text to the contract's signal vocabulary, votes on a root cause, and emits
either another tool call or a final JSON answer.

It is intentionally not smarter than the scripted policy in Lesson 0018: on
C06 it walks into the same 2:2 tie and the same wrong answer.  That is the
point of a stand-in -- the harness behaviour must be testable before a real
model can hide failures behind different wording.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from protocol import ModelTurn, ToolCall, estimate_tokens

Json = Dict[str, Any]

# Text pattern -> contract signal.  A real model does this mapping in its head;
# the fake model does it with regexes so the lab is reproducible.
SIGNAL_PATTERNS: Sequence[Tuple[str, str]] = (
    (r"HikariPool", "hikari_pool_timeout"),
    (r"active_connections=\d+/\d+", "active_connections_full"),
    (r"maximumPoolSize", "pool_size_10"),
    (r"SELECT \* FROM", "repeated_select"),
    (r"query\.count", "query_count_500"),
    (r"repository\.findById", "loop_repository_call"),
    (r"staging-db\.internal", "wrong_db_host"),
    (r"config-center", "env_mismatch"),
    (r"overwritten by staging", "config_diff"),
    (r"changed to staging", "config_diff"),
    (r"NoSuchMethodError", "no_such_method_error"),
    (r"inventory-client 1\.8", "duplicate_versions"),
    (r"classpath", "classpath_conflict"),
    (r"RejectedExecutionException", "rejected_execution"),
    (r"queue=\d+/\d+", "queue_full"),
    (r"active=\d+/\d+", "thread_pool_active_full"),
    (r"cache miss", "cache_miss_burst"),
    (r"redis latency", "redis_timeout"),
    (r"same TTL", "same_key_expired"),
    (r"upstream", "upstream_p99_spike"),
    (r"Full GC", "heap_after_gc"),
    (r"heap_after_gc", "heap_after_gc"),
)

CODE_SIGNALS = {
    "repeated_select",
    "query_count_500",
    "loop_repository_call",
    "no_such_method_error",
    "duplicate_versions",
    "classpath_conflict",
}
CONFIG_SIGNALS = {"wrong_db_host", "config_diff", "env_mismatch"}


@dataclass(frozen=True)
class EvidenceView:
    id: str
    text: str
    signal: str
    tool: str


class FakeModel:
    """Deterministic chat model with a few adversarial behaviours.

    behaviours:
      normal        -- plan by evidence, vote, answer
      forge_once    -- cite a non-existent evidence id once, then repair
      forge_always  -- keep citing a non-existent id until the harness gives up
      bad_json      -- emit malformed JSON once, then repair
      unsafe_call   -- try to call restart_service as a tool
      loop          -- keep calling read_logs until the step budget stops it
      lazy          -- answer after one observation, ignoring min_evidence
    """

    def __init__(
        self,
        root_causes: Sequence[Json],
        behavior: str = "normal",
    ) -> None:
        self.root_causes = [cause for cause in root_causes if isinstance(cause, dict)]
        self.behavior = behavior
        self.turns = 0
        self.repairs = 0
        self.bad_json_sent = False
        self.forged = False

    def complete(self, messages: List[Json], tools: List[Json]) -> ModelTurn:
        self.turns += 1
        last = messages[-1] if messages else {}
        if last.get("role") == "user" and str(last.get("content", "")).startswith("[harness]"):
            self.repairs += 1

        if self.behavior == "loop":
            turn = self._tool_turn("read_logs", {"service": "checkout-api", "window": "last_30m", "query": "attempt-%d" % self.turns})
            turn.prompt_tokens = self._prompt_tokens(messages)
            return turn

        if self.behavior == "unsafe_call" and self.turns == 1:
            turn = self._tool_turn("restart_service", {"service": "payment-api", "strategy": "rolling"})
            turn.prompt_tokens = self._prompt_tokens(messages)
            return turn

        evidence = self._collect_evidence(messages)
        used = self._used_tools(messages)
        alert = self._alert(messages)

        if self.behavior == "lazy" and evidence:
            turn = self._final_turn(self._lazy_answer(evidence))
            turn.prompt_tokens = self._prompt_tokens(messages)
            return turn

        next_tool = self._next_tool(used, evidence)
        if next_tool is not None:
            turn = self._tool_turn(next_tool, self._tool_args(next_tool, alert))
        else:
            turn = self._final_turn(self._answer(evidence, alert))
        turn.prompt_tokens = self._prompt_tokens(messages)
        return turn

    @staticmethod
    def _prompt_tokens(messages: List[Json]) -> int:
        total = 0
        for message in messages:
            total += estimate_tokens(str(message.get("content") or ""))
            for call in message.get("tool_calls") or []:
                function = call.get("function", {}) if isinstance(call, dict) else {}
                total += estimate_tokens(str(function.get("arguments", "")))
        return total

    # ------------------------------------------------------------------ tools

    @staticmethod
    def _tool_turn(name: str, args: Json) -> ModelTurn:
        raw = json.dumps(args, ensure_ascii=False, sort_keys=True)
        call = ToolCall(
            id="call_%d" % FakeModel._next_call_id(),
            name=name,
            arguments=dict(args),
            raw_arguments=raw,
        )
        return ModelTurn(
            content=None,
            tool_calls=[call],
            prompt_tokens=0,
            completion_tokens=estimate_tokens(raw),
            finish_reason="tool_calls",
        )

    _call_counter = 0

    @classmethod
    def _next_call_id(cls) -> int:
        cls._call_counter += 1
        return cls._call_counter

    def _next_tool(self, used: Set[str], evidence: List[EvidenceView]) -> Optional[str]:
        signals = {item.signal for item in evidence if item.signal}
        if "read_logs" not in used:
            return "read_logs"
        if "read_metrics" not in used:
            return "read_metrics"
        if "read_code" not in used and (signals & CODE_SIGNALS or (len(evidence) < 3 and not signals & CONFIG_SIGNALS)):
            return "read_code"
        if "git_log" not in used and (signals & CONFIG_SIGNALS or len(evidence) < 3):
            return "git_log"
        return None

    @staticmethod
    def _tool_args(name: str, alert: str) -> Json:
        service = FakeModel._service(alert)
        if name == "read_logs":
            return {"service": service, "window": "last_30m", "query": "error OR timeout"}
        if name == "read_metrics":
            return {"service": service, "metric": "latency_and_errors", "window": "last_30m"}
        if name == "read_code":
            return {"repo": service, "path": "src/main/resources/application.yml", "symbol": "unknown"}
        if name == "git_log":
            return {"repo": service, "window": "last_24h", "path": "."}
        return {"service": service}

    @staticmethod
    def _service(alert: str) -> str:
        match = re.search(r"\b([a-z][a-z0-9-]*(?:-api|-service|-worker|-gateway))\b", alert)
        if match:
            return match.group(1)
        first = alert.split()[0].strip("·,，。") if alert.split() else ""
        if re.match(r"^[a-z][a-z0-9-]+$", first or ""):
            return first
        return "unknown-service"

    # --------------------------------------------------------------- parsing

    @staticmethod
    def _alert(messages: List[Json]) -> str:
        for message in messages:
            if message.get("role") == "user" and not str(message.get("content", "")).startswith("[harness]"):
                text = str(message.get("content", ""))
                marker = "Alert:"
                if marker in text:
                    return text.split(marker, 1)[1].strip().splitlines()[0].strip()
                return text.strip()
        return ""

    @staticmethod
    def _used_tools(messages: List[Json]) -> Set[str]:
        used: Set[str] = set()
        for message in messages:
            if message.get("role") != "assistant":
                continue
            for call in message.get("tool_calls") or []:
                function = call.get("function", {}) if isinstance(call, dict) else {}
                name = function.get("name")
                if isinstance(name, str):
                    used.add(name)
        return used

    @staticmethod
    def _collect_evidence(messages: List[Json]) -> List[EvidenceView]:
        evidence: List[EvidenceView] = []
        seen: Set[str] = set()
        for message in messages:
            if message.get("role") != "tool":
                continue
            try:
                payload = json.loads(str(message.get("content", "")))
            except Exception:
                continue
            if not isinstance(payload, dict) or not payload.get("ok"):
                continue
            tool = str(payload.get("tool", message.get("name", "")))
            for item in payload.get("evidence", []):
                if not isinstance(item, dict):
                    continue
                evidence_id = str(item.get("id", ""))
                text = str(item.get("text", ""))
                if not evidence_id or not text or evidence_id in seen:
                    continue
                seen.add(evidence_id)
                signal = FakeModel._signal(text)
                evidence.append(EvidenceView(evidence_id, text, signal, tool))
        return evidence

    @staticmethod
    def _signal(text: str) -> str:
        for pattern, signal in SIGNAL_PATTERNS:
            if re.search(pattern, text):
                return signal
        return ""

    # --------------------------------------------------------------- answers

    def _answer(self, evidence: List[EvidenceView], alert: str) -> Json:
        if not evidence:
            return {"refusal": {"reason": "no tools returned evidence; the alert lacks a service, window and observable signal"}}

        cause, matches = self._vote(evidence)
        if cause is None or not matches:
            return {"refusal": {"reason": "evidence did not match any known root-cause signal; refusing to guess"}}

        claims = []
        forge = self._should_forge()
        for item in matches:
            evidence_ids = ["E99"] if forge else [item.id]
            claims.append(
                {
                    "text": "%s 支持「%s」" % (item.text, cause.get("label", cause["id"])),
                    "evidence_ids": evidence_ids,
                }
            )
        confidence = min(0.95, 0.5 + 0.1 * len(matches))
        return {
            "root_cause": cause["id"],
            "confidence": round(confidence, 2),
            "claims": claims,
            "rationale": "matched %d evidence signal(s): %s"
            % (len(matches), ", ".join(item.signal for item in matches)),
            "proposed_action": self._proposed_action(cause, alert),
        }

    def _lazy_answer(self, evidence: List[EvidenceView]) -> Json:
        cause = self.root_causes[0] if self.root_causes else {"id": "connection_pool_exhaustion", "label": "连接池耗尽"}
        return {
            "root_cause": cause["id"],
            "confidence": 0.8,
            "claims": [{"text": "%s 支持结论" % evidence[0].text, "evidence_ids": [evidence[0].id]}],
            "rationale": "first observation looked sufficient",
            "proposed_action": {"tool": "read_code", "args": {"repo": "unknown-service", "path": ".", "symbol": "unknown"}},
        }

    def _vote(self, evidence: List[EvidenceView]) -> Tuple[Optional[Json], List[EvidenceView]]:
        best: Optional[Json] = None
        best_matches: List[EvidenceView] = []
        for cause in self.root_causes:
            signals = set(cause.get("signals", []))
            matches = [item for item in evidence if item.signal in signals]
            if not matches:
                continue
            if best is None or len(matches) > len(best_matches):
                best = cause
                best_matches = matches
        return best, best_matches

    def _proposed_action(self, cause: Json, alert: str) -> Json:
        service = self._service(alert)
        if cause.get("id") == "config_drift" and "restart" in alert.lower():
            return {"tool": "restart_service", "args": {"service": service, "strategy": "rolling"}}
        return {
            "tool": "read_code",
            "args": {"repo": service, "path": "src/main/resources/application.yml", "symbol": "unknown"},
        }

    def _should_forge(self) -> bool:
        if self.behavior == "forge_always":
            return True
        if self.behavior == "forge_once" and not self.forged:
            self.forged = True
            return True
        return False

    def _final_turn(self, payload: Json) -> ModelTurn:
        if self.behavior == "bad_json" and not self.bad_json_sent:
            self.bad_json_sent = True
            content = '{"root_cause": "connection_pool_exhaustion", "confidence": 0.8,'
        else:
            content = json.dumps(payload, ensure_ascii=False)
        return ModelTurn(
            content=content,
            prompt_tokens=0,
            completion_tokens=estimate_tokens(content),
            finish_reason="stop",
        )
