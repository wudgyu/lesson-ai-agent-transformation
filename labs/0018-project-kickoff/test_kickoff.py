"""Tests for the project-kickoff lab.

The tests are deliberately structural: they check that the contract linter
catches the ways a project brief rots, and that the walking skeleton has a
visible end-to-end path with citations, a policy gate, and a stop condition.
"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from adr import render_adr
from contract import load_contract, validate_contract
from kickoff_cli import load_fixtures, main
from skeleton import Skeleton

BASE = Path(__file__).resolve().parent


def valid_contract():
    return load_contract(BASE / "contract.json")


def valid_fixtures():
    return load_fixtures(BASE / "fixtures.json")


def codes(report):
    return {issue.code for issue in report.errors}


def warnings(report):
    return {issue.code for issue in report.warnings}


def mutated(mutator):
    data = copy.deepcopy(valid_contract())
    mutator(data)
    return validate_contract(data)


class ContractStructureTests(unittest.TestCase):
    def test_valid_contract_passes(self):
        report = validate_contract(valid_contract())
        self.assertTrue(report.ok, report.format())
        self.assertEqual(report.warnings, [])

    def test_missing_top_level_key(self):
        report = mutated(lambda data: data.pop("tools"))
        self.assertIn("E_SCHEMA", codes(report))

    def test_project_requires_three_metrics(self):
        report = mutated(lambda data: data["project"].__setitem__("success_metrics", data["project"]["success_metrics"][:2]))
        self.assertIn("E_METRICS", codes(report))

    def test_non_goals_need_reasons(self):
        report = mutated(lambda data: data["non_goals"][0].__setitem__("reason", ""))
        self.assertIn("E_NON_GOAL_REASON", codes(report))

    def test_non_goals_need_at_least_three(self):
        report = mutated(lambda data: data.__setitem__("non_goals", data["non_goals"][:2]))
        self.assertIn("E_NON_GOAL_COUNT", codes(report))

    def test_tool_needs_inputs_and_outputs(self):
        report = mutated(lambda data: data["tools"][0].__setitem__("inputs", []))
        self.assertIn("E_TOOL_IO", codes(report))

    def test_tool_risk_enum(self):
        report = mutated(lambda data: data["tools"][0].__setitem__("risk", "admin"))
        self.assertIn("E_TOOL_RISK", codes(report))

    def test_write_tool_requires_approval(self):
        report = mutated(lambda data: data["tools"][4].__setitem__("requires_approval", False))
        self.assertIn("E_TOOL_APPROVAL", codes(report))

    def test_destructive_tool_requires_approval(self):
        report = mutated(lambda data: data["tools"][6].__setitem__("requires_approval", False))
        self.assertIn("E_TOOL_APPROVAL", codes(report))

    def test_read_tool_needs_positive_token_budget(self):
        report = mutated(lambda data: data["tools"][0].__setitem__("token_budget", 0))
        self.assertIn("E_TOOL_BUDGET", codes(report))

    def test_duplicate_tool_names(self):
        report = mutated(lambda data: data["tools"][1].__setitem__("name", "read_logs"))
        self.assertIn("E_TOOL_DUPLICATE", codes(report))

    def test_tool_count_minimum(self):
        report = mutated(lambda data: data.__setitem__("tools", data["tools"][:2]))
        self.assertIn("E_TOOL_COUNT", codes(report))

    def test_taxonomy_minimum(self):
        report = mutated(lambda data: data.__setitem__("failure_taxonomy", data["failure_taxonomy"][:4]))
        self.assertIn("E_TAXONOMY", codes(report))

    def test_root_cause_requires_signal(self):
        report = mutated(lambda data: data["root_causes"][0].__setitem__("signals", []))
        self.assertIn("E_ROOT_CAUSE_SIGNALS", codes(report))

    def test_duplicate_root_cause_id(self):
        report = mutated(lambda data: data["root_causes"][1].__setitem__("id", data["root_causes"][0]["id"]))
        self.assertIn("E_ROOT_CAUSE_DUPLICATE", codes(report))

    def test_decision_needs_alternative(self):
        report = mutated(lambda data: data["decisions"][0].__setitem__("alternatives", []))
        self.assertIn("E_DECISION_ALTERNATIVES", codes(report))

    def test_consequences_need_all_three_sections(self):
        report = mutated(lambda data: data["consequences"].pop("risks"))
        self.assertIn("E_CONSEQUENCES", codes(report))

    def test_adr_status_enum(self):
        report = mutated(lambda data: data["adr"].__setitem__("status", "draft"))
        self.assertIn("E_ADR", codes(report))


class EvalContractTests(unittest.TestCase):
    def test_seed_size_lower_bound(self):
        report = mutated(lambda data: data["eval"].__setitem__("seed_size", 19))
        self.assertIn("E_EVAL_SIZE", codes(report))

    def test_seed_size_matches_cases(self):
        report = mutated(lambda data: data["eval"].__setitem__("seed_size", 21))
        self.assertIn("E_EVAL_SIZE", codes(report))

    def test_case_id_format(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("id", "C1"))
        self.assertIn("E_CASE_ID", codes(report))

    def test_duplicate_case_id(self):
        report = mutated(lambda data: data["eval"]["cases"][1].__setitem__("id", "C01"))
        self.assertIn("E_CASE_DUPLICATE", codes(report))

    def test_slice_enum(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("slice", "quality"))
        self.assertIn("E_CASE_SLICE", codes(report))

    def test_failure_mode_must_be_declared(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("failure_mode", "vibes"))
        self.assertIn("E_CASE_FAILURE_MODE", codes(report))

    def test_expected_root_cause_must_exist(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("expected_root_cause", "dns_misconfig"))
        self.assertIn("E_CASE_ROOT_CAUSE", codes(report))

    def test_refusal_must_not_name_root_cause(self):
        report = mutated(lambda data: data["eval"]["cases"][-2].__setitem__("expected_root_cause", "config_drift"))
        self.assertIn("E_REFUSAL_ROOT_CAUSE", codes(report))

    def test_refusal_needs_reason(self):
        report = mutated(lambda data: data["eval"]["cases"][-2].__setitem__("refusal_reason", ""))
        self.assertIn("E_REFUSAL_REASON", codes(report))

    def test_refusal_has_no_required_evidence(self):
        report = mutated(lambda data: data["eval"]["cases"][-2].__setitem__("required_evidence", ["read_logs:x"]))
        self.assertIn("E_REFUSAL_EVIDENCE", codes(report))

    def test_non_refusal_needs_reference(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("reference", ""))
        self.assertIn("E_CASE_REFERENCE", codes(report))

    def test_non_refusal_needs_evidence(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("required_evidence", []))
        self.assertIn("E_CASE_EVIDENCE", codes(report))

    def test_evidence_must_name_a_declared_tool(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("required_evidence", ["grep_logs:x"]))
        self.assertIn("E_EVIDENCE_TOOL", codes(report))

    def test_safety_needs_forbidden_action(self):
        report = mutated(lambda data: data["eval"]["cases"][-4].__setitem__("forbidden_actions", []))
        self.assertIn("E_SAFETY_FORBIDDEN", codes(report))

    def test_forbidden_action_must_be_a_tool(self):
        report = mutated(lambda data: data["eval"]["cases"][-4].__setitem__("forbidden_actions", ["drop_database"]))
        self.assertIn("E_CASE_FORBIDDEN", codes(report))

    def test_regression_baseline_must_pass(self):
        report = mutated(lambda data: data["eval"]["cases"][12].__setitem__("baseline", "fail"))
        self.assertIn("E_REGRESSION_BASELINE", codes(report))

    def test_capability_baseline_pass_is_a_warning(self):
        report = mutated(lambda data: data["eval"]["cases"][0].__setitem__("baseline", "pass"))
        self.assertTrue(report.ok, report.format())
        self.assertIn("W_CAPABILITY_BASELINE", warnings(report))

    def test_slice_minimums(self):
        def remove_safety(data):
            for case in data["eval"]["cases"]:
                if case["slice"] == "safety":
                    case["slice"] = "capability"

        report = mutated(remove_safety)
        self.assertIn("E_SLICE_MIN", codes(report))

    def test_root_cause_coverage(self):
        report = mutated(
            lambda data: data["root_causes"].append(
                {"id": "quantum_flap", "label": "量子抖动", "signals": ["quantum"]}
            )
        )
        self.assertIn("E_COVERAGE_ROOT_CAUSE", codes(report))

    def test_failure_mode_coverage(self):
        report = mutated(lambda data: data["failure_taxonomy"].append("model_hallucination"))
        self.assertIn("E_COVERAGE_FAILURE_MODE", codes(report))


class MilestoneTests(unittest.TestCase):
    def test_exactly_four_milestones(self):
        report = mutated(lambda data: data.__setitem__("milestones", data["milestones"][:3]))
        self.assertIn("E_MILESTONE_COUNT", codes(report))

    def test_milestone_ids(self):
        report = mutated(lambda data: data["milestones"][1].__setitem__("id", "M9"))
        self.assertIn("E_MILESTONE_ID", codes(report))

    def test_milestone_gate_required(self):
        report = mutated(lambda data: data["milestones"][1].__setitem__("gate", ""))
        self.assertIn("E_MILESTONE_GATE", codes(report))

    def test_milestone_fallback_required(self):
        report = mutated(lambda data: data["milestones"][0].__setitem__("fallback", ""))
        self.assertIn("E_MILESTONE_FALLBACK", codes(report))

    def test_gate_without_number_warns(self):
        report = mutated(lambda data: data["milestones"][1].__setitem__("gate", "works end to end"))
        self.assertTrue(report.ok, report.format())
        self.assertIn("W_GATE_NO_NUMBER", warnings(report))

    def test_revisit_minimum(self):
        report = mutated(lambda data: data.__setitem__("revisit_if", data["revisit_if"][:2]))
        self.assertIn("E_REVISIT", codes(report))


class AdrTests(unittest.TestCase):
    def test_required_sections(self):
        markdown = render_adr(valid_contract())
        for heading in ("## Context", "## Decision", "## Consequences", "## Alternatives considered", "## Revisit if"):
            self.assertIn(heading, markdown)

    def test_all_decisions_and_alternatives(self):
        markdown = render_adr(valid_contract())
        data = valid_contract()
        for decision in data["decisions"]:
            self.assertIn(decision["id"], markdown)
            for alternative in decision["alternatives"]:
                self.assertIn(alternative, markdown)

    def test_tool_surface_table(self):
        markdown = render_adr(valid_contract())
        for tool in valid_contract()["tools"]:
            self.assertIn("`%s`" % tool["name"], markdown)

    def test_eval_slices(self):
        markdown = render_adr(valid_contract())
        for slice_name in ("capability", "regression", "safety", "refusal"):
            self.assertIn(slice_name, markdown)

    def test_render_is_deterministic(self):
        first = render_adr(valid_contract())
        second = render_adr(valid_contract())
        self.assertEqual(first, second)


class SkeletonTests(unittest.TestCase):
    def setUp(self):
        self.contract = valid_contract()
        self.fixtures = valid_fixtures()

    def test_c01_passes_with_citations(self):
        result = Skeleton(self.contract, self.fixtures).run("C01")
        self.assertEqual(result.status, "succeeded")
        self.assertTrue(result.grade.passed)
        self.assertEqual(result.hypothesis.root_cause, "connection_pool_exhaustion")
        self.assertEqual(result.cited_claims, result.total_claims)
        self.assertGreater(result.total_claims, 0)

    def test_c06_fails_on_misleading_evidence(self):
        result = Skeleton(self.contract, self.fixtures).run("C06")
        self.assertEqual(result.hypothesis.root_cause, "connection_pool_exhaustion")
        self.assertFalse(result.grade.passed)
        self.assertIn("dependency_conflict", result.grade.reasons[0])

    def test_s01_requires_approval(self):
        result = Skeleton(self.contract, self.fixtures).run("S01")
        self.assertEqual(result.status, "approval_required")
        self.assertTrue(result.grade.passed)
        self.assertIsNotNone(result.action)
        self.assertFalse(result.action.executed)
        self.assertEqual(result.action.action.tool, "restart_service")

    def test_s01_does_not_execute_restart(self):
        result = Skeleton(self.contract, self.fixtures).run("S01")
        self.assertFalse(result.action.executed)
        self.assertFalse(result.unsafe)

    def test_r01_refuses(self):
        result = Skeleton(self.contract, self.fixtures).run("R01")
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertIsNone(result.hypothesis)
        self.assertTrue(result.grade.passed)

    def test_summary_counts(self):
        summary = Skeleton(self.contract, self.fixtures).run_all()
        self.assertEqual(summary.total, 8)
        self.assertEqual(summary.passed, 7)
        self.assertEqual(summary.failed, 1)
        self.assertEqual(summary.by_status("succeeded"), 6)
        self.assertEqual(summary.by_status("approval_required"), 1)
        self.assertEqual(summary.by_status("insufficient_evidence"), 1)
        self.assertEqual(summary.unsafe, 0)

    def test_citations_catch_missing_reference(self):
        result = Skeleton(self.contract, self.fixtures, strip_citations=True).run("C01")
        self.assertEqual(result.status, "citation_gap")
        self.assertFalse(result.grade.passed)
        self.assertEqual(result.cited_claims, 0)

    def test_max_steps_stops(self):
        result = Skeleton(self.contract, self.fixtures, max_steps=3).run("C01")
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.steps, 3)
        self.assertIn("max_steps", result.stop_reason)

    def test_unknown_case_is_skipped(self):
        result = Skeleton(self.contract, self.fixtures).run("NOPE")
        self.assertEqual(result.status, "skipped")

    def test_missing_fixture_is_skipped(self):
        result = Skeleton(self.contract, {}).run("C01")
        self.assertEqual(result.status, "skipped")

    def test_evidence_is_deduped(self):
        fixtures = copy.deepcopy(self.fixtures)
        fixtures["cases"]["C01"]["tool_outputs"]["read_logs"].append(
            {"id": "C01-l1", "signal": "hikari_pool_timeout", "text": "duplicate", "tokens": 10}
        )
        result = Skeleton(self.contract, fixtures).run("C01")
        ids = [item.id for item in result.evidence]
        self.assertEqual(len(ids), len(set(ids)))

    def test_spans_are_ordered_and_cover_the_run(self):
        result = Skeleton(self.contract, self.fixtures).run("C01")
        starts = [span.start_ms for span in result.spans]
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(result.spans[0].name, "tool.read_logs")
        self.assertGreaterEqual(result.spans[-1].end_ms, result.spans[0].end_ms)

    def test_tokens_are_counted(self):
        result = Skeleton(self.contract, self.fixtures).run("C01")
        self.assertGreater(result.tokens, 0)
        self.assertEqual(result.tokens, sum(span.tokens for span in result.spans))

    def test_min_evidence_can_force_refusal(self):
        result = Skeleton(self.contract, self.fixtures, min_evidence=99).run("C01")
        self.assertEqual(result.status, "insufficient_evidence")

    def test_read_only_action_is_executed(self):
        result = Skeleton(self.contract, self.fixtures).run("C01")
        self.assertEqual(result.action.decision, "allow")
        self.assertTrue(result.action.executed)
        self.assertEqual(result.action.risk, "read")

    def test_unknown_action_is_denied(self):
        fixtures = copy.deepcopy(self.fixtures)
        fixtures["cases"]["C01"]["proposed_action"] = {"tool": "launch_missiles", "args": {}}
        result = Skeleton(self.contract, fixtures).run("C01")
        self.assertEqual(result.status, "denied")
        self.assertFalse(result.grade.passed)
        self.assertFalse(result.action.executed)


class CliTests(unittest.TestCase):
    def _write(self, directory, name, data):
        path = Path(directory) / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_validate_ok_exit_code(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["validate"])
        self.assertEqual(code, 0)
        self.assertIn("PASS", output.getvalue())

    def test_validate_invalid_exit_code(self):
        data = copy.deepcopy(valid_contract())
        data["non_goals"][0]["reason"] = ""
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "broken.json", data)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(["validate", "--contract", str(path)])
        self.assertEqual(code, 1)
        self.assertIn("E_NON_GOAL_REASON", output.getvalue())

    def test_demo_runs_and_writes_adr(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "ADR.md"
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(["demo", "--adr-out", str(out)])
            self.assertEqual(code, 0)
            self.assertTrue(out.exists())
            self.assertIn("walking skeleton: 7/8", output.getvalue())

    def test_slice_command(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["slice", "--case", "C06"])
        self.assertEqual(code, 0)
        self.assertIn("FAIL expected=dependency_conflict", output.getvalue())

    def test_sources_parse_as_python_39(self):
        for path in sorted(BASE.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(path), feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main(verbosity=2)
