"""Retrieval-only evaluation: Recall@k, MRR, nDCG and context cost."""

import json
import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence

from chunker import Chunk
from retrieval import BaselineRetriever, CodeRetriever, RetrievalResult


def load_cases(path: str) -> List[Dict[str, object]]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return list(payload.get("cases", []))


def matcher_matches(matcher: Dict[str, object], chunk: Chunk) -> bool:
    if "path" in matcher and chunk.path != matcher["path"]:
        return False
    if "symbol" in matcher and chunk.symbol != matcher["symbol"]:
        return False
    for needle in matcher.get("contains", []):
        if str(needle) not in chunk.text:
            return False
    return True


@dataclass
class CaseResult:
    case_id: str
    slice: str
    query: str
    expected: int
    recall: float
    mrr: float
    ndcg: float
    context_tokens: int
    passed: bool
    no_answer_expected: bool
    no_answer_actual: bool
    top_path: str = ""
    top_symbol: str = ""
    hits: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, object]:
        return {
            "id": self.case_id,
            "slice": self.slice,
            "recall": round(self.recall, 3),
            "mrr": round(self.mrr, 3),
            "ndcg": round(self.ndcg, 3),
            "context_tokens": self.context_tokens,
            "passed": self.passed,
            "no_answer_expected": self.no_answer_expected,
            "no_answer_actual": self.no_answer_actual,
            "top_path": self.top_path,
            "top_symbol": self.top_symbol,
        }


def _dcg(relevances: Sequence[int]) -> float:
    return sum(rel / math.log2(index + 2) for index, rel in enumerate(relevances))


def evaluate_case(case: Dict[str, object], result: RetrievalResult, k: int = 5) -> CaseResult:
    expected = list(case.get("expected", []))
    hits = result.hits[:k]
    relevances = []
    for chunk, _score in [(hit.chunk, hit.score) for hit in hits]:
        relevant = any(matcher_matches(matcher, chunk) for matcher in expected)
        relevances.append(1 if relevant else 0)

    if expected:
        found = 0
        for matcher in expected:
            if any(matcher_matches(matcher, hit.chunk) for hit in hits):
                found += 1
        recall = found / float(len(expected))
        first_rank = 0
        for index, relevant in enumerate(relevances, start=1):
            if relevant:
                first_rank = index
                break
        mrr = 1.0 / first_rank if first_rank else 0.0
        ideal = _dcg([1] * min(len(expected), k))
        ndcg = _dcg(relevances) / ideal if ideal else 0.0
    else:
        recall = 0.0
        mrr = 0.0
        ndcg = 0.0

    no_answer_expected = bool(case.get("no_answer", False))
    if no_answer_expected:
        passed = result.no_answer
    else:
        passed = recall >= 1.0

    context_tokens = sum(item.tokens for item in result.evidence)
    top = hits[0].chunk if hits else None
    return CaseResult(
        case_id=str(case.get("id", "")),
        slice=str(case.get("slice", "")),
        query=str(case.get("query", "")),
        expected=len(expected),
        recall=recall,
        mrr=mrr,
        ndcg=ndcg,
        context_tokens=context_tokens,
        passed=passed,
        no_answer_expected=no_answer_expected,
        no_answer_actual=result.no_answer,
        top_path=top.path if top else "",
        top_symbol=top.symbol if top else "",
        hits=["%s:%s" % (hit.chunk.path, hit.chunk.symbol) for hit in hits],
    )


def evaluate(
    cases: Iterable[Dict[str, object]],
    retriever: object,
    k: int = 5,
) -> List[CaseResult]:
    results = []
    for case in cases:
        result = retriever.search(str(case.get("query", "")), k=k)  # type: ignore[attr-defined]
        results.append(evaluate_case(case, result, k=k))
    return results


def aggregate(results: Sequence[CaseResult]) -> Dict[str, float]:
    positive = [item for item in results if not item.no_answer_expected]
    negatives = [item for item in results if item.no_answer_expected]
    count = float(len(positive)) if positive else 1.0
    return {
        "cases": float(len(results)),
        "positive": float(len(positive)),
        "negative": float(len(negatives)),
        "recall_at_k": sum(item.recall for item in positive) / count,
        "mrr": sum(item.mrr for item in positive) / count,
        "ndcg": sum(item.ndcg for item in positive) / count,
        "avg_context_tokens": sum(item.context_tokens for item in positive) / count,
        "pass_rate": sum(1 for item in results if item.passed) / float(len(results) or 1),
        "negative_false_positives": float(
            sum(1 for item in negatives if not item.passed)
        ),
        "positive_token_total": float(sum(item.context_tokens for item in positive)),
    }


def report_markdown(
    results: Sequence[CaseResult],
    retriever_name: str,
    k: int = 5,
) -> str:
    totals = aggregate(results)
    lines = [
        "# Code RAG retrieval report",
        "",
        "Retriever: `%s` · top-k = %d" % (retriever_name, k),
        "",
        "## Summary",
        "",
        "| metric | value |",
        "|---|---:|",
        "| Recall@%d | %.3f |" % (k, totals["recall_at_k"]),
        "| MRR@%d | %.3f |" % (k, totals["mrr"]),
        "| nDCG@%d | %.3f |" % (k, totals["ndcg"]),
        "| Avg context tokens | %.0f |" % totals["avg_context_tokens"],
        "| Case pass rate | %.3f |" % totals["pass_rate"],
        "| Negative false positives | %.0f |" % totals["negative_false_positives"],
        "",
        "## Cases",
        "",
        "| case | slice | R@%d | MRR | nDCG | ctx tok | pass | top hit |" % k,
        "|---|---|---:|---:|---:|---:|:---:|---|",
    ]
    for item in results:
        top = "%s · %s" % (item.top_path, item.top_symbol) if item.top_path else "(no evidence)"
        lines.append(
            "| %s | %s | %.2f | %.2f | %.2f | %d | %s | %s |"
            % (
                item.case_id,
                item.slice,
                item.recall,
                item.mrr,
                item.ndcg,
                item.context_tokens,
                "PASS" if item.passed else "FAIL",
                top,
            )
        )
    failures = [item for item in results if not item.passed]
    lines.extend(["", "## Failures", ""])
    if not failures:
        lines.append("None in this run.")
    else:
        for item in failures:
            if item.no_answer_expected:
                lines.append("- **%s**: expected abstention, retriever returned evidence." % item.case_id)
            else:
                lines.append(
                    "- **%s**: recall %.2f; top hit `%s` (%s)."
                    % (item.case_id, item.recall, item.top_path, item.top_symbol)
                )

    top1_misses = [
        item for item in results
        if item.passed and not item.no_answer_expected and item.mrr < 1.0
    ]
    lines.extend(["", "## Top-1 misses (recall succeeded, rank 1 did not)", ""])
    if not top1_misses:
        lines.append("None in this run.")
    else:
        for item in top1_misses:
            rank = int(round(1.0 / item.mrr)) if item.mrr else 0
            lines.append(
                "- **%s**: first relevant result at rank %d; top hit `%s` (%s)."
                % (item.case_id, rank, item.top_path, item.top_symbol)
            )
    lines.append("")
    return "\n".join(lines)
