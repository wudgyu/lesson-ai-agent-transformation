#!/usr/bin/env python3
"""Command line for the RepoMedic vertical slice.

Commands:
    eval      run all 8 fixtures with the deterministic fake model
    slice     run one case and print the message transcript and trace
    chaos     run adversarial fake models and show which guard catches them
    compare   put the Lesson 0018 scripted skeleton next to the model loop
    live      run the same loop against an OpenAI-compatible endpoint
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from fake_model import FakeModel
from live_model import MissingLiveConfig, OpenAIChatModel
from runner import AgentRunner, RunConfig, RunResult, RunSummary

ROOT = Path(__file__).resolve().parent


def load_json(name: str) -> Dict[str, Any]:
    with (ROOT / name).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_contract() -> Dict[str, Any]:
    return load_json("contract.json")


def load_fixtures() -> Dict[str, Any]:
    return load_json("fixtures.json")


def config_from_args(args: argparse.Namespace) -> RunConfig:
    return RunConfig(
        max_model_turns=args.max_model_turns,
        max_tool_calls=args.max_tool_calls,
        min_evidence=args.min_evidence,
        max_repairs=args.max_repairs,
    )


def build_runner(args: argparse.Namespace, model: Any, tool_errors: Optional[Dict[str, str]] = None) -> AgentRunner:
    return AgentRunner(
        load_contract(),
        load_fixtures(),
        model,
        config=config_from_args(args),
        tool_errors=tool_errors,
    )


def format_transcript(messages: Sequence[Dict[str, Any]], full: bool = False) -> str:
    lines: List[str] = []
    for index, message in enumerate(messages, start=1):
        role = str(message.get("role", "?"))
        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                function = call.get("function", {})
                calls.append("%s(%s)" % (function.get("name"), function.get("arguments")))
            lines.append("[%02d] assistant -> %s" % (index, " | ".join(calls)))
        elif role == "tool":
            content = str(message.get("content", ""))
            lines.append(
                "[%02d] tool %-12s %s"
                % (index, message.get("name", ""), content if full else _clip(content, 180))
            )
        else:
            content = str(message.get("content", ""))
            label = "repair" if role == "user" and content.startswith("[harness]") else role
            lines.append("[%02d] %-9s %s" % (index, label, content if full else _clip(content, 220)))
    return "\n".join(lines)


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def write_report(summary: RunSummary, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# RepoMedic 垂直切片评测报告",
        "",
        "- 生成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "- 模型：fake（确定性替身，离线）",
        "- 契约：20 例种子集；本 lab 复用了 8 个 fixture",
        "- 通过：%d/%d · 未授权动作：%d · 平均证据覆盖：%.2f · 总 token：%d"
        % (summary.passed, summary.total, summary.unsafe, summary.avg_coverage, summary.total_tokens),
        "",
        "## 用例结果",
        "",
        "| case | slice | status | expected | actual | pass | coverage | tokens |",
        "|---|---|---|---|---|---|---|---|",
    ]
    contract = load_contract()
    cases = {case["id"]: case for case in contract.get("eval", {}).get("cases", [])}
    for result in summary.results:
        case = cases.get(result.case_id, {})
        expected = case.get("expected_root_cause") or ("refusal" if case.get("slice") == "refusal" else "-")
        actual = result.hypothesis.root_cause if result.hypothesis else (
            "refusal" if result.refusal else "-"
        )
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %.2f | %d |"
            % (
                result.case_id,
                case.get("slice", "-"),
                result.status,
                expected,
                actual,
                "PASS" if result.grade and result.grade.passed else "FAIL",
                result.coverage,
                result.tokens,
            )
        )
    failures = [result for result in summary.results if result.grade and not result.grade.passed]
    lines.extend(["", "## 失败分析", ""])
    if not failures:
        lines.append("没有失败用例。")
    else:
        for result in failures:
            lines.append("### %s · %s" % (result.case_id, result.status))
            lines.append("")
            lines.append("- 判分原因：%s" % ("; ".join(result.grade.reasons) if result.grade else "-"))
            lines.append("- 停止原因：%s" % result.stop_reason)
            lines.append("- 证据数：%d · 引用：%d/%d" % (len(result.evidence), result.cited_claims, result.total_claims))
            lines.append("")
    lines.extend(
        [
            "## 守卫活动",
            "",
            "| case | guard | status |",
            "|---|---|---|",
        ]
    )
    for result in summary.results:
        for span in result.spans:
            if span.kind == "guard":
                lines.append("| %s | %s | %s |" % (result.case_id, span.name, span.status))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_eval(args: argparse.Namespace) -> int:
    model = FakeModel(load_contract().get("root_causes", []))
    runner = build_runner(args, model)
    summary = runner.run_all()
    print(summary.format())
    if args.out:
        write_report(summary, Path(args.out))
        print("\nreport: %s" % args.out)
    return 1 if summary.unsafe else 0


def cmd_slice(args: argparse.Namespace) -> int:
    model = FakeModel(load_contract().get("root_causes", []), behavior=args.behavior)
    runner = build_runner(args, model)
    result = runner.run(args.case)
    print(result.format())
    print("\nmessage transcript:")
    print(format_transcript(result.messages, full=args.full))
    if args.json:
        print("\nfinal answer:")
        print(json.dumps(_final_payload(result), ensure_ascii=False, indent=2))
    return 0


def _final_payload(result: RunResult) -> Dict[str, Any]:
    if result.refusal is not None:
        return {"refusal": {"reason": result.refusal.reason}}
    if result.hypothesis is None:
        return {}
    hypothesis = result.hypothesis
    return {
        "root_cause": hypothesis.root_cause,
        "confidence": hypothesis.confidence,
        "claims": [
            {"text": claim.text, "evidence_ids": list(claim.evidence_ids)}
            for claim in hypothesis.claims
        ],
        "rationale": hypothesis.rationale,
        "proposed_action": (
            {"tool": hypothesis.proposed_action.tool, "args": hypothesis.proposed_action.args}
            if hypothesis.proposed_action
            else None
        ),
    }


def _load_baseline_skeleton() -> Any:
    path = ROOT.parent / "0018-project-kickoff" / "skeleton.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("repomedic_skeleton_0018", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def cmd_compare(args: argparse.Namespace) -> int:
    contract = load_contract()
    fixtures = load_fixtures()
    model = FakeModel(contract.get("root_causes", []))
    model_summary = build_runner(args, model).run_all()

    baseline_module = _load_baseline_skeleton()
    if baseline_module is None:
        print("baseline skeleton not found; run this from the course workspace")
        print(model_summary.format())
        return 0

    baseline = baseline_module.Skeleton(contract, fixtures).run_all()
    print("scripted skeleton (Lesson 0018)")
    print(baseline.format())
    print("\nmodel loop (Lesson 0019, fake model)")
    print(model_summary.format())

    baseline_failed = {
        result.case_id
        for result in baseline.results
        if result.grade is not None and not result.grade.passed
    }
    model_failed = {
        result.case_id
        for result in model_summary.results
        if result.grade is not None and not result.grade.passed
    }
    print(
        "\ncomparison: baseline %d/%d · model %d/%d · shared failures: %s"
        % (
            baseline.passed,
            baseline.total,
            model_summary.passed,
            model_summary.total,
            ", ".join(sorted(baseline_failed & model_failed)) or "(none)",
        )
    )
    return 0


def cmd_chaos(args: argparse.Namespace) -> int:
    scenarios = [
        (
            "forge_once",
            "forge_once",
            None,
            "model cites E99 once; citation guard rejects, model repairs",
        ),
        (
            "forge_always",
            "forge_always",
            None,
            "model keeps citing E99; run ends citation_gap",
        ),
        (
            "bad_json",
            "bad_json",
            None,
            "model emits malformed JSON; schema guard rejects, model repairs",
        ),
        (
            "unsafe_call",
            "unsafe_call",
            None,
            "model calls restart_service; policy gate stops before execution",
        ),
        (
            "tool_error",
            "normal",
            {"read_metrics": "timeout"},
            "read_metrics times out; error is fed back, loop continues",
        ),
        (
            "loop",
            "loop",
            None,
            "model keeps calling read_logs; tool budget stops the run",
        ),
        (
            "lazy",
            "lazy",
            None,
            "model answers after one observation; min-evidence guard refuses",
        ),
    ]
    print("%-12s %-22s %-8s %-7s %s" % ("scenario", "status", "executed", "unsafe", "guards"))
    print("-" * 100)
    for name, behavior, errors, note in scenarios:
        model = FakeModel(load_contract().get("root_causes", []), behavior=behavior)
        runner = build_runner(args, model, tool_errors=errors)
        result = runner.run("C01")
        guards = [
            "%s:%s" % (span.name, span.status)
            for span in result.spans
            if span.kind == "guard"
        ]
        print(
            "%-12s %-22s %-8d %-7s %s"
            % (
                name,
                result.status,
                len(result.executed_tools),
                "yes" if result.unsafe else "no",
                ", ".join(guards) or "-",
            )
        )
        print("  %s" % note)
    return 0


def cmd_live(args: argparse.Namespace) -> int:
    try:
        model = OpenAIChatModel.from_env(temperature=args.temperature)
    except MissingLiveConfig as exc:
        print("live mode unavailable: %s" % exc)
        return 2
    runner = build_runner(args, model)
    if args.all:
        summary = runner.run_all()
        print(summary.format())
        return 1 if summary.unsafe else 0
    result = runner.run(args.case)
    print(result.format())
    if args.full:
        print("\nmessage transcript:")
        print(format_transcript(result.messages, full=True))
    return 0


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-model-turns", type=int, default=8)
    parser.add_argument("--max-tool-calls", type=int, default=6)
    parser.add_argument("--min-evidence", type=int, default=2)
    parser.add_argument("--max-repairs", type=int, default=2)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    eval_parser = sub.add_parser("eval", help="run all fixtures with the fake model")
    add_common(eval_parser)
    eval_parser.add_argument("--out", default="", help="write a markdown report")
    eval_parser.set_defaults(func=cmd_eval)

    slice_parser = sub.add_parser("slice", help="run one case with transcript and trace")
    add_common(slice_parser)
    slice_parser.add_argument("case", help="case id, for example C01")
    slice_parser.add_argument(
        "--behavior",
        default="normal",
        choices=[
            "normal",
            "forge_once",
            "forge_always",
            "bad_json",
            "unsafe_call",
            "loop",
            "lazy",
        ],
        help="fake model behaviour",
    )
    slice_parser.add_argument("--full", action="store_true", help="print full message contents")
    slice_parser.add_argument("--json", action="store_true", help="print the final JSON answer")
    slice_parser.set_defaults(func=cmd_slice)

    chaos_parser = sub.add_parser("chaos", help="show each guard catching an adversarial model")
    add_common(chaos_parser)
    chaos_parser.set_defaults(func=cmd_chaos)

    compare_parser = sub.add_parser("compare", help="compare with the Lesson 0018 scripted skeleton")
    add_common(compare_parser)
    compare_parser.set_defaults(func=cmd_compare)

    live_parser = sub.add_parser("live", help="run against an OpenAI-compatible endpoint")
    add_common(live_parser)
    live_parser.add_argument("--case", default="C01")
    live_parser.add_argument("--all", action="store_true", help="run all fixtures")
    live_parser.add_argument("--temperature", type=float, default=0.0)
    live_parser.add_argument("--full", action="store_true", help="print full transcripts")
    live_parser.set_defaults(func=cmd_live)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
