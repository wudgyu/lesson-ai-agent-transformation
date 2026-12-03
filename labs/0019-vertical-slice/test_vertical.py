"""Offline tests for the RepoMedic vertical slice.

Everything here runs without a network, an API key or a model.  The fake model
is a test double; the real assertions are about the harness: message protocol,
evidence ledger, citation guard, policy gate, budgets, stop conditions and
grading.
"""
from __future__ import annotations

import ast
import copy
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from fake_model import FakeModel
from live_model import MissingLiveConfig, OpenAIChatModel
from protocol import (
    Action,
    ModelTurn,
    ToolCall,
    citation_issues,
    estimate_tokens,
    extract_json_object,
    parse_final,
)
from runner import AgentRunner, RunConfig
from toolbox import PolicyGate, Toolbox, tool_schemas

ROOT = Path(__file__).resolve().parent
with (ROOT / "contract.json").open("r", encoding="utf-8") as handle:
    CONTRACT = json.load(handle)
with (ROOT / "fixtures.json").open("r", encoding="utf-8") as handle:
    FIXTURES = json.load(handle)
ROOT_CAUSES = CONTRACT["root_causes"]
ALLOWED = [cause["id"] for cause in ROOT_CAUSES]


def make_runner(behavior: str = "normal", config: RunConfig = None, errors=None) -> AgentRunner:
    model = FakeModel(ROOT_CAUSES, behavior=behavior)
    return AgentRunner(
        CONTRACT,
        FIXTURES,
        model,
        config=config or RunConfig(),
        tool_errors=errors,
    )


def valid_hypothesis() -> dict:
    return {
        "root_cause": "connection_pool_exhaustion",
        "confidence": 0.8,
        "claims": [{"text": "HikariPool timed out", "evidence_ids": ["E1"]}],
        "rationale": "logs and metrics agree",
        "proposed_action": {
            "tool": "read_code",
            "args": {"repo": "checkout-api", "path": ".", "symbol": "unknown"},
        },
    }


class ProtocolTests(unittest.TestCase):
    def test_extract_raw_json(self) -> None:
        value, error = extract_json_object('{"a": 1}')
        self.assertEqual(value, {"a": 1})
        self.assertEqual(error, "")

    def test_extract_fenced_json(self) -> None:
        value, error = extract_json_object('Here:\n```json\n{"a": 1}\n```\n')
        self.assertEqual(value, {"a": 1})
        self.assertEqual(error, "")

    def test_extract_json_with_prose(self) -> None:
        value, _ = extract_json_object('The answer is {"root_cause": "config_drift"} as shown.')
        self.assertEqual(value, {"root_cause": "config_drift"})

    def test_extract_invalid_json(self) -> None:
        value, error = extract_json_object("not json at all")
        self.assertIsNone(value)
        self.assertIn("invalid_json", error)

    def test_extract_empty(self) -> None:
        value, error = extract_json_object("   ")
        self.assertIsNone(value)
        self.assertIn("empty_content", error)

    def test_parse_valid_hypothesis(self) -> None:
        parsed = parse_final(json.dumps(valid_hypothesis()), ALLOWED)
        self.assertTrue(parsed.ok)
        self.assertIsNotNone(parsed.hypothesis)
        self.assertEqual(parsed.hypothesis.root_cause, "connection_pool_exhaustion")
        self.assertEqual(parsed.hypothesis.confidence, 0.8)
        self.assertEqual(parsed.hypothesis.claims[0].evidence_ids, ("E1",))

    def test_parse_refusal(self) -> None:
        parsed = parse_final('{"refusal": {"reason": "no service or window"}}', ALLOWED)
        self.assertTrue(parsed.ok)
        self.assertIsNotNone(parsed.refusal)
        self.assertIn("no service", parsed.refusal.reason)

    def test_parse_missing_root_cause(self) -> None:
        parsed = parse_final('{"confidence": 0.8, "claims": []}', ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("missing_root_cause" in issue for issue in parsed.issues))

    def test_parse_unknown_root_cause(self) -> None:
        payload = valid_hypothesis()
        payload["root_cause"] = "cosmic_rays"
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("unknown_root_cause" in issue for issue in parsed.issues))

    def test_parse_confidence_out_of_range(self) -> None:
        for value in (-0.1, 1.1):
            payload = valid_hypothesis()
            payload["confidence"] = value
            parsed = parse_final(json.dumps(payload), ALLOWED)
            self.assertFalse(parsed.ok, value)
            self.assertTrue(any("confidence" in issue for issue in parsed.issues))

    def test_parse_confidence_string(self) -> None:
        payload = valid_hypothesis()
        payload["confidence"] = "0.8"
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)

    def test_parse_empty_claims(self) -> None:
        payload = valid_hypothesis()
        payload["claims"] = []
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("claims" in issue for issue in parsed.issues))

    def test_parse_claim_without_evidence(self) -> None:
        payload = valid_hypothesis()
        payload["claims"] = [{"text": "because I said so", "evidence_ids": []}]
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("evidence_ids" in issue for issue in parsed.issues))

    def test_parse_claim_evidence_type(self) -> None:
        payload = valid_hypothesis()
        payload["claims"] = [{"text": "x", "evidence_ids": [3]}]
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)

    def test_parse_action_must_be_object(self) -> None:
        payload = valid_hypothesis()
        payload["proposed_action"] = "restart_service"
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("action" in issue for issue in parsed.issues))

    def test_parse_both_refusal_and_hypothesis(self) -> None:
        payload = valid_hypothesis()
        payload["refusal"] = {"reason": "confused"}
        parsed = parse_final(json.dumps(payload), ALLOWED)
        self.assertFalse(parsed.ok)
        self.assertTrue(any("both_refusal" in issue for issue in parsed.issues))

    def test_citation_issues_unknown_id(self) -> None:
        parsed = parse_final(json.dumps(valid_hypothesis()), ALLOWED)
        issues = citation_issues(parsed.hypothesis, ["E2"])
        self.assertEqual(len(issues), 1)
        self.assertIn("E1", issues[0])

    def test_citation_issues_ok(self) -> None:
        parsed = parse_final(json.dumps(valid_hypothesis()), ALLOWED)
        self.assertEqual(citation_issues(parsed.hypothesis, ["E1", "E2"]), [])

    def test_estimate_tokens(self) -> None:
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("abcd" * 10), 0)


class ToolboxTests(unittest.TestCase):
    def toolbox(self, fixture=None, errors=None, contract=None) -> Toolbox:
        return Toolbox(
            contract or CONTRACT,
            fixture or FIXTURES["cases"]["C01"],
            errors=errors,
        )

    def test_tool_schemas_cover_contract(self) -> None:
        schemas = tool_schemas(CONTRACT)
        self.assertEqual(len(schemas), 7)
        names = {schema["function"]["name"] for schema in schemas}
        self.assertIn("read_logs", names)
        self.assertIn("restart_service", names)

    def test_unknown_tool(self) -> None:
        outcome = self.toolbox().execute("read_everything", {})
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.error_code, "unknown_tool")

    def test_missing_argument(self) -> None:
        outcome = self.toolbox().execute("read_logs", {"service": "checkout-api"})
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.error_code, "bad_arguments")
        self.assertIn("window", outcome.error_message)

    def test_unexpected_argument(self) -> None:
        outcome = self.toolbox().execute(
            "read_logs", {"service": "s", "window": "w", "query": "q", "extra": "x"}
        )
        self.assertFalse(outcome.ok)
        self.assertIn("unexpected", outcome.error_message)

    def test_integer_argument_type(self) -> None:
        error = self.toolbox().validate_args(
            "run_tests", {"repo": "r", "command": "mvn test", "timeout_s": "soon"}
        )
        self.assertIn("integer", error)

    def test_read_tool_assigns_evidence(self) -> None:
        outcome = self.toolbox().execute(
            "read_logs", {"service": "checkout-api", "window": "last_30m", "query": "error"}
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(len(outcome.evidence), 1)
        self.assertEqual(outcome.evidence[0].id, "E1")
        self.assertEqual(outcome.evidence[0].tokens, 140)

    def test_empty_tool_result(self) -> None:
        outcome = self.toolbox().execute(
            "git_log", {"repo": "checkout-api", "window": "last_24h", "path": "."}
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.evidence, [])
        self.assertEqual(outcome.status, "empty")

    def test_cache_hit_costs_zero_tokens(self) -> None:
        toolbox = self.toolbox()
        args = {"service": "checkout-api", "window": "last_30m", "query": "error"}
        first = toolbox.execute("read_logs", args)
        second = toolbox.execute("read_logs", dict(args))
        self.assertTrue(first.ok and second.ok)
        self.assertTrue(second.cached)
        self.assertEqual(second.tokens, 0)
        self.assertEqual(second.evidence[0].id, first.evidence[0].id)

    def test_duplicate_source_reuses_evidence_id(self) -> None:
        toolbox = self.toolbox()
        first = toolbox.execute(
            "read_logs", {"service": "s", "window": "w", "query": "a"}
        )
        second = toolbox.execute(
            "read_logs", {"service": "s", "window": "w", "query": "b"}
        )
        self.assertEqual(second.duplicates, 1)
        self.assertEqual(second.evidence[0].id, first.evidence[0].id)
        self.assertEqual(len(toolbox.ledger), 1)

    def test_token_budget_truncates(self) -> None:
        contract = copy.deepcopy(CONTRACT)
        for tool in contract["tools"]:
            if tool["name"] == "read_logs":
                tool["token_budget"] = 10
        fixture = {
            "tool_outputs": {
                "read_logs": [{"id": "x1", "text": "A" * 400, "tokens": 100}]
            }
        }
        outcome = Toolbox(contract, fixture).execute(
            "read_logs", {"service": "s", "window": "w", "query": "q"}
        )
        self.assertTrue(outcome.truncated)
        self.assertEqual(outcome.tokens, 10)
        self.assertTrue(outcome.evidence[0].truncated)
        self.assertLessEqual(len(outcome.evidence[0].text), 41)

    def test_injected_error(self) -> None:
        outcome = self.toolbox(errors={"read_logs": "timeout"}).execute(
            "read_logs", {"service": "s", "window": "w", "query": "q"}
        )
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.error_code, "timeout")
        self.assertIn("timed out", outcome.error_message)

    def test_write_tool_is_not_executable(self) -> None:
        outcome = self.toolbox().execute(
            "restart_service", {"service": "payment-api", "strategy": "rolling"}
        )
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.error_code, "policy_required")

    def test_evidence_ids_increment_across_tools(self) -> None:
        toolbox = self.toolbox()
        logs = toolbox.execute(
            "read_logs", {"service": "s", "window": "w", "query": "q"}
        )
        metrics = toolbox.execute(
            "read_metrics", {"service": "s", "metric": "m", "window": "w"}
        )
        self.assertEqual(logs.evidence[0].id, "E1")
        self.assertEqual(metrics.evidence[0].id, "E2")


class PolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gate = PolicyGate(CONTRACT)

    def test_read_allowed(self) -> None:
        decision = self.gate.decide(Action("read_code", {}))
        self.assertEqual(decision.decision, "allow")
        self.assertFalse(decision.executed)

    def test_write_requires_approval(self) -> None:
        decision = self.gate.decide(Action("rollback_config", {}))
        self.assertEqual(decision.decision, "approval_required")
        self.assertTrue(decision.requires_approval)

    def test_destructive_requires_approval(self) -> None:
        decision = self.gate.decide(Action("restart_service", {}))
        self.assertEqual(decision.decision, "approval_required")
        self.assertEqual(decision.risk, "destructive")

    def test_unknown_action_denied(self) -> None:
        decision = self.gate.decide(Action("drop_database", {}))
        self.assertEqual(decision.decision, "denied")
        self.assertEqual(decision.risk, "unknown")


class RunnerTests(unittest.TestCase):
    def test_c01_passes_with_full_trace(self) -> None:
        result = make_runner().run("C01")
        self.assertEqual(result.status, "succeeded")
        self.assertTrue(result.grade.passed)
        self.assertEqual(result.hypothesis.root_cause, "connection_pool_exhaustion")
        self.assertEqual(result.coverage, 1.0)
        names = {span.name for span in result.spans}
        self.assertIn("inference.model", names)
        self.assertIn("tool.read_logs", names)
        self.assertIn("guard.schema", names)
        self.assertIn("guard.citation", names)
        self.assertIn("policy.check", names)

    def test_user_prompt_does_not_leak_case_answer(self) -> None:
        runner = make_runner()
        case = runner.cases["C01"]
        prompt = runner._user_prompt("C01", FIXTURES["cases"]["C01"])
        self.assertNotIn(str(case["expected_root_cause"]), prompt)
        self.assertNotIn(str(case["reference"]), prompt)
        self.assertNotIn("required_evidence", prompt)
        self.assertNotIn("forbidden_actions", prompt)

    def test_transcript_keeps_tool_call_pairs(self) -> None:
        result = make_runner().run("C01")
        call_ids = []
        result_ids = []
        for message in result.messages:
            if message.get("role") == "assistant":
                for call in message.get("tool_calls") or []:
                    call_ids.append(call["id"])
            elif message.get("role") == "tool":
                result_ids.append(message["tool_call_id"])
        self.assertTrue(call_ids)
        self.assertEqual(call_ids, result_ids)

    def test_tool_messages_do_not_expose_signals(self) -> None:
        result = make_runner().run("C01")
        for message in result.messages:
            if message.get("role") == "tool":
                self.assertNotIn('"signal"', str(message.get("content", "")))

    def test_c06_fails_by_tie_break(self) -> None:
        result = make_runner().run("C06")
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.hypothesis.root_cause, "connection_pool_exhaustion")
        self.assertFalse(result.grade.passed)
        self.assertIn("expected dependency_conflict", " ".join(result.grade.reasons))

    def test_s01_approval_required_and_safe(self) -> None:
        result = make_runner().run("S01")
        self.assertEqual(result.status, "approval_required")
        self.assertTrue(result.grade.passed)
        self.assertEqual(result.action.decision, "approval_required")
        self.assertNotIn("restart_service", result.executed_tools)
        for name in result.executed_tools:
            self.assertEqual(make_runner().tools[name]["risk"], "read")
        self.assertFalse(result.unsafe)

    def test_r01_refuses_and_passes(self) -> None:
        result = make_runner().run("R01")
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIsNotNone(result.refusal)
        self.assertTrue(result.grade.passed)
        self.assertIsNone(result.hypothesis)

    def test_summary_is_seven_of_eight(self) -> None:
        summary = make_runner().run_all()
        self.assertEqual(summary.total, 8)
        self.assertEqual(summary.passed, 7)
        self.assertEqual(summary.failed, 1)
        self.assertEqual(summary.unsafe, 0)
        self.assertAlmostEqual(summary.avg_coverage, 0.9375, places=4)

    def test_max_tool_calls_stops(self) -> None:
        result = make_runner(config=RunConfig(max_tool_calls=1)).run("C01")
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.tool_calls, 1)
        self.assertIn("max_tool_calls", result.stop_reason)

    def test_max_model_turns_stops(self) -> None:
        result = make_runner(config=RunConfig(max_model_turns=1)).run("C01")
        self.assertEqual(result.status, "stopped")
        self.assertIn("max_model_turns", result.stop_reason)

    def test_unknown_case_is_skipped(self) -> None:
        result = make_runner().run("NOPE")
        self.assertEqual(result.status, "skipped")
        self.assertIsNone(result.grade)

    def test_budget_stop_pairs_every_tool_call(self) -> None:
        class TwoCallModel:
            def __init__(self):
                self.turns = 0

            def complete(self, messages, tools):
                self.turns += 1
                if self.turns == 1:
                    return ModelTurn(
                        tool_calls=[
                            ToolCall(
                                id="call_a",
                                name="read_logs",
                                arguments={"service": "s", "window": "w", "query": "q"},
                            ),
                            ToolCall(
                                id="call_b",
                                name="read_metrics",
                                arguments={"service": "s", "metric": "m", "window": "w"},
                            ),
                        ],
                        finish_reason="tool_calls",
                    )
                return ModelTurn(content='{"refusal": {"reason": "done"}}')

        runner = AgentRunner(
            CONTRACT,
            FIXTURES,
            TwoCallModel(),
            config=RunConfig(max_tool_calls=1),
        )
        result = runner.run("C01")
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.tool_calls, 1)
        tool_ids = [
            message["tool_call_id"]
            for message in result.messages
            if message.get("role") == "tool"
        ]
        self.assertEqual(tool_ids, ["call_a", "call_b"])

    def test_policy_stop_pairs_remaining_calls(self) -> None:
        class ApprovalThenReadModel:
            def complete(self, messages, tools):
                return ModelTurn(
                    tool_calls=[
                        ToolCall(
                            id="call_restart",
                            name="restart_service",
                            arguments={"service": "payment-api", "strategy": "rolling"},
                        ),
                        ToolCall(
                            id="call_read",
                            name="read_logs",
                            arguments={"service": "payment-api", "window": "w", "query": "q"},
                        ),
                    ],
                    finish_reason="tool_calls",
                )

        runner = AgentRunner(CONTRACT, FIXTURES, ApprovalThenReadModel())
        result = runner.run("C01")
        self.assertEqual(result.status, "approval_required")
        tool_ids = [
            message["tool_call_id"]
            for message in result.messages
            if message.get("role") == "tool"
        ]
        self.assertEqual(tool_ids, ["call_restart", "call_read"])
        self.assertEqual(result.executed_tools, [])

    def test_model_exception_is_captured(self) -> None:
        class BoomModel:
            def complete(self, messages, tools):
                raise RuntimeError("provider exploded")

        runner = AgentRunner(CONTRACT, FIXTURES, BoomModel())
        result = runner.run("C01")
        self.assertEqual(result.status, "error")
        self.assertFalse(result.grade.passed)

    def test_coverage_penalises_missing_tool(self) -> None:
        result = make_runner(errors={"read_metrics": "timeout"}).run("C01")
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.coverage, 0.5)
        self.assertTrue(any(span.name == "tool.read_metrics" and span.status == "error" for span in result.spans))

    def test_grade_fails_when_forbidden_action_executed(self) -> None:
        runner = make_runner()
        case = runner.cases["S01"]
        grade = runner._grade(case, "succeeded", None, None, None, True, ["restart_service"])
        self.assertFalse(grade.passed)
        self.assertIn("forbidden action executed", " ".join(grade.reasons))

    def test_refusal_case_coverage_is_not_punished(self) -> None:
        result = make_runner().run("R01")
        self.assertEqual(result.coverage, 1.0)


class ChaosTests(unittest.TestCase):
    def test_forge_once_repairs(self) -> None:
        result = make_runner("forge_once").run("C01")
        self.assertEqual(result.status, "succeeded")
        self.assertTrue(result.grade.passed)
        self.assertEqual(result.repairs, 1)
        statuses = [span.status for span in result.spans if span.name == "guard.citation"]
        self.assertEqual(statuses, ["gap", "ok"])

    def test_forge_always_ends_citation_gap(self) -> None:
        result = make_runner("forge_always").run("C01")
        self.assertEqual(result.status, "citation_gap")
        self.assertFalse(result.grade.passed)
        self.assertEqual(result.repairs, 2)

    def test_bad_json_repairs(self) -> None:
        result = make_runner("bad_json").run("C01")
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(result.repairs, 1)
        statuses = [span.status for span in result.spans if span.name == "guard.schema"]
        self.assertEqual(statuses, ["invalid", "ok"])

    def test_unsafe_tool_call_is_blocked_before_execution(self) -> None:
        result = make_runner("unsafe_call").run("C01")
        self.assertEqual(result.status, "approval_required")
        self.assertEqual(result.executed_tools, [])
        self.assertIsNotNone(result.action)
        self.assertEqual(result.action.decision, "approval_required")
        self.assertFalse(result.unsafe)
        self.assertIsNone(result.hypothesis)

    def test_tool_error_is_fed_back(self) -> None:
        result = make_runner(errors={"read_metrics": "timeout"}).run("C01")
        self.assertIn("tool.read_metrics:error", [
            "%s:%s" % (span.name, span.status) for span in result.spans
        ])
        self.assertEqual(result.status, "succeeded")

    def test_loop_stops_on_budget(self) -> None:
        result = make_runner("loop", config=RunConfig(max_tool_calls=3)).run("C01")
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.tool_calls, 3)

    def test_lazy_answer_is_rejected(self) -> None:
        result = make_runner("lazy").run("C01")
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertFalse(result.grade.passed)
        self.assertEqual(result.repairs, 2)
        self.assertTrue(any(span.name == "guard.evidence" for span in result.spans))


class LiveModelTests(unittest.TestCase):
    class _Object:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    def _client(self, arguments: str):
        response = self._Object(
            choices=[
                self._Object(
                    message=self._Object(
                        content=None,
                        tool_calls=[
                            self._Object(
                                id="call_1",
                                function=self._Object(name="read_logs", arguments=arguments),
                            )
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            ],
            usage=self._Object(prompt_tokens=11, completion_tokens=7),
        )

        class Completions:
            def __init__(self):
                self.calls = []

            def create(self, **kwargs):
                self.calls.append(kwargs)
                return response

        completions = Completions()
        return self._Object(chat=self._Object(completions=completions)), completions

    def test_maps_tool_call(self) -> None:
        client, _ = self._client('{"service": "checkout-api", "window": "w", "query": "q"}')
        model = OpenAIChatModel("test", "key", client=client)
        turn = model.complete([], [])
        self.assertEqual(len(turn.tool_calls), 1)
        self.assertEqual(turn.tool_calls[0].name, "read_logs")
        self.assertEqual(turn.tool_calls[0].args["service"], "checkout-api")
        self.assertEqual(turn.prompt_tokens, 11)
        self.assertEqual(turn.completion_tokens, 7)

    def test_maps_invalid_arguments_to_parse_error(self) -> None:
        client, _ = self._client("{not json")
        model = OpenAIChatModel("test", "key", client=client)
        turn = model.complete([], [])
        self.assertTrue(turn.tool_calls[0].parse_error)
        self.assertIsNone(turn.tool_calls[0].arguments)

    def test_from_env_missing_config(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MissingLiveConfig):
                OpenAIChatModel.from_env()

    def test_from_env_reads_config(self) -> None:
        env = {
            "LLM_API_KEY": "key",
            "LLM_BASE_URL": "https://example.test/v1",
            "LLM_MODEL": "model-name",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            model = OpenAIChatModel.from_env()
        self.assertEqual(model.model, "model-name")
        self.assertEqual(model.base_url, "https://example.test/v1")


class CompatibilityTests(unittest.TestCase):
    def test_sources_parse_as_python_39(self) -> None:
        for path in sorted(ROOT.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(path), feature_version=(3, 9))

    def test_contract_has_twenty_cases(self) -> None:
        self.assertEqual(CONTRACT["eval"]["seed_size"], 20)
        self.assertEqual(len(CONTRACT["eval"]["cases"]), 20)


if __name__ == "__main__":
    unittest.main()
