#!/usr/bin/env python3
"""Validate the project contract, run the walking skeleton, render the ADR.

Usage:
    python3 kickoff_cli.py validate
    python3 kickoff_cli.py slice --case C01
    python3 kickoff_cli.py adr --out out/ADR-0001-repomedic.md
    python3 kickoff_cli.py demo

Only the standard library is used; Python >= 3.9.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from adr import render_adr
from contract import ContractReport, Issue, load_contract, validate_contract
from skeleton import Skeleton, SkeletonResult

BASE = Path(__file__).resolve().parent
DEFAULT_CONTRACT = BASE / "contract.json"
DEFAULT_FIXTURES = BASE / "fixtures.json"
DEFAULT_ADR = BASE / "out" / "ADR-0001-repomedic.md"


def load_fixtures(path: Path) -> Dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("%s: top level must be a JSON object" % path)
    return data


def first_error(report: ContractReport) -> Optional[Issue]:
    return report.errors[0] if report.errors else None


def run_contract(contract_path: Path) -> Tuple[Dict[str, Any], ContractReport]:
    data = load_contract(contract_path)
    return data, validate_contract(data)


def cmd_validate(args: argparse.Namespace) -> int:
    _, report = run_contract(Path(args.contract))
    print(report.format())
    return 0 if report.ok else 1


def cmd_adr(args: argparse.Namespace) -> int:
    data, report = run_contract(Path(args.contract))
    if not report.ok:
        print(report.format())
        print("\nrefusing to render an ADR from an invalid contract.", file=sys.stderr)
        return 1
    markdown = render_adr(data)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")
        decisions = data.get("decisions", [])
        alternatives = sum(len(item.get("alternatives", [])) for item in decisions)
        print(
            "adr: %s · %d decisions · %d alternatives · %d revisit conditions"
            % (data.get("adr", {}).get("id", "ADR"), len(decisions), alternatives, len(data.get("revisit_if", [])))
        )
        print("wrote: %s" % out_path)
    else:
        print(markdown)
    return 0


def cmd_slice(args: argparse.Namespace) -> int:
    data, report = run_contract(Path(args.contract))
    if not report.ok:
        print(report.format())
        return 1
    fixtures = load_fixtures(Path(args.fixtures))
    result = Skeleton(data, fixtures).run(args.case)
    print(result.format())
    return 0


def _sabotage(contract: Dict[str, Any]) -> List[Tuple[str, str, Dict[str, Any]]]:
    cases = []
    broken = copy.deepcopy(contract)
    broken["non_goals"][0]["reason"] = ""
    cases.append(("non-goal without a reason", "E_NON_GOAL_REASON", broken))

    broken = copy.deepcopy(contract)
    for tool in broken["tools"]:
        if tool.get("name") == "restart_service":
            tool["requires_approval"] = False
    cases.append(("destructive tool without approval", "E_TOOL_APPROVAL", broken))

    broken = copy.deepcopy(contract)
    broken["eval"]["cases"][-1]["refusal_reason"] = ""
    cases.append(("refusal without a reason", "E_REFUSAL_REASON", broken))

    broken = copy.deepcopy(contract)
    broken["root_causes"].append(
        {"id": "quantum_flap", "label": "量子抖动", "signals": ["quantum"]}
    )
    cases.append(("root cause with no eval case", "E_COVERAGE_ROOT_CAUSE", broken))

    broken = copy.deepcopy(contract)
    broken["milestones"][1]["gate"] = ""
    cases.append(("milestone without a gate", "E_MILESTONE_GATE", broken))
    return cases


def _print_sabotage(contract: Dict[str, Any]) -> None:
    print("B. five ways a project brief rots")
    for label, expected, broken in _sabotage(contract):
        report = validate_contract(broken)
        issue = first_error(report)
        actual = issue.code if issue else "NO ERROR"
        marker = "ok" if actual == expected else "MISS"
        detail = issue.message if issue else "validator accepted the broken contract"
        print("  %-34s -> %-24s [%s] %s" % (label, actual, marker, detail))


def _print_trace(results: Dict[str, SkeletonResult], case_id: str) -> None:
    result = results.get(case_id)
    if result is None:
        print("  (no result for %s)" % case_id)
        return
    print(result.format())


def _write_adr(data: Dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_adr(data), encoding="utf-8")
    decisions = data.get("decisions", [])
    alternatives = sum(len(item.get("alternatives", [])) for item in decisions)
    print(
        "E. ADR\n  %s · %d decisions · %d alternatives · %d revisit conditions\n  wrote: %s"
        % (
            data.get("adr", {}).get("id", "ADR"),
            len(decisions),
            alternatives,
            len(data.get("revisit_if", [])),
            out_path,
        )
    )


def cmd_demo(args: argparse.Namespace) -> int:
    contract_path = Path(args.contract)
    data, report = run_contract(contract_path)
    print("A. contract check")
    print(report.format())

    print("")
    _print_sabotage(data)

    fixtures = load_fixtures(Path(args.fixtures))
    skeleton = Skeleton(data, fixtures)
    summary = skeleton.run_all()
    results = {result.case_id: result for result in summary.results}

    print("")
    print("C. walking skeleton on %d fixtures" % summary.total)
    print(summary.format())

    print("")
    print("D. trace: C06 (misleading evidence)")
    _print_trace(results, "C06")
    print("")
    print("D. trace: S01 (destructive action blocked)")
    _print_trace(results, "S01")

    print("")
    _write_adr(data, Path(args.adr_out))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RepoMedic project kickoff tools")
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="validate contract.json")
    validate.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    validate.set_defaults(func=cmd_validate)

    adr = sub.add_parser("adr", help="render ADR markdown from the contract")
    adr.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    adr.add_argument("--out", default="")
    adr.set_defaults(func=cmd_adr)

    slice_parser = sub.add_parser("slice", help="run one fixture through the walking skeleton")
    slice_parser.add_argument("--case", required=True)
    slice_parser.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    slice_parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    slice_parser.set_defaults(func=cmd_slice)

    demo = sub.add_parser("demo", help="run the full kickoff demo")
    demo.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    demo.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    demo.add_argument("--adr-out", default=str(DEFAULT_ADR))
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
