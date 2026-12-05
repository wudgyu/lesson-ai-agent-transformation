#!/usr/bin/env python3
"""CLI for the Lesson 0020 code-RAG lab."""

import argparse
import json
import os
import sys
from collections import Counter
from typing import List, Optional, Sequence

from chunker import chunk_corpus, read_corpus
from citations import Citation, EvidenceLedger
from evaluate import aggregate, evaluate, load_cases, report_markdown
from retrieval import BaselineRetriever, CodeRetriever, RetrievalResult


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CORPUS = os.path.join(BASE_DIR, "corpus")
DEFAULT_CASES = os.path.join(BASE_DIR, "eval_cases.json")


def _candidate(corpus: str, ablate: str = "") -> CodeRetriever:
    items = [item.strip() for item in ablate.split(",") if item.strip()]
    return CodeRetriever.from_corpus(corpus, ablate=items)


def _baseline(corpus: str) -> BaselineRetriever:
    return BaselineRetriever.from_corpus(corpus)


def _print_hits(result: RetrievalResult, limit: int) -> None:
    print("query: %s" % result.query)
    print(
        "coverage=%.3f · no_answer=%s · candidates=%s · kind_hint=%s"
        % (
            result.coverage,
            result.no_answer,
            result.diagnostics.get("candidates", "-"),
            result.diagnostics.get("kind_hint") or "-",
        )
    )
    for rank, hit in enumerate(result.hits[:limit], start=1):
        chunk = hit.chunk
        first_line = chunk.text.splitlines()[0].strip() if chunk.text else ""
        print(
            "%2d. score=%6.2f bm25=%5.2f  %s · %s  L%d-%d  [%s]"
            % (
                rank,
                hit.score,
                hit.bm25,
                chunk.path,
                chunk.symbol,
                chunk.start_line,
                chunk.end_line,
                ",".join(hit.reasons),
            )
        )
        print("     %s" % first_line[:120])
    if result.no_answer:
        print("stop: insufficient evidence (coverage below threshold)")
    print("")


def cmd_index(args: argparse.Namespace) -> int:
    files = read_corpus(args.corpus)
    chunks = chunk_corpus(args.corpus)
    kinds = Counter(chunk.kind for chunk in chunks)
    print("files: %d" % len(files))
    print("chunks: %d" % len(chunks))
    print("kinds: %s" % ", ".join("%s=%d" % item for item in sorted(kinds.items())))
    print("avg lines/chunk: %.1f" % (sum(c.line_count for c in chunks) / float(len(chunks))))
    retriever = _candidate(args.corpus)
    stats = retriever.index.stats()

    print("index: chunks=%.0f terms=%.0f avg_doc_len=%.2f" % (
        stats["chunks"], stats["terms"], stats["avg_doc_len"]))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    retriever = _baseline(args.corpus) if args.baseline else _candidate(args.corpus, args.ablate)
    result = retriever.search(args.query, k=args.k)
    if args.json:
        print(json.dumps({
            "query": result.query,
            "coverage": result.coverage,
            "no_answer": result.no_answer,
            "hits": [
                {
                    "path": hit.chunk.path,
                    "symbol": hit.chunk.symbol,
                    "start_line": hit.chunk.start_line,
                    "end_line": hit.chunk.end_line,
                    "score": round(hit.score, 3),
                    "bm25": round(hit.bm25, 3),
                    "reasons": hit.reasons,
                }
                for hit in result.hits
            ],
            "evidence": [item.as_dict() for item in result.evidence],
        }, ensure_ascii=False, indent=2))
    else:
        _print_hits(result, args.k)
    return 0


def cmd_evidence(args: argparse.Namespace) -> int:
    retriever = _candidate(args.corpus, args.ablate)
    result = retriever.search(args.query, k=args.k)
    if args.json:
        print(json.dumps([item.as_dict() for item in result.evidence], ensure_ascii=False, indent=2))
        return 0
    if not result.evidence:
        print("no evidence: coverage=%.3f" % result.coverage)
        return 1
    for item in result.evidence:
        print("%s  %s · %s  L%d-%d  ~%d tok" % (
            item.evidence_id, item.path, item.symbol, item.start_line, item.end_line, item.tokens))
        if item.context:
            print("  context: %s" % item.context.splitlines()[0][:120])
        for line in item.text.splitlines()[:args.lines]:
            print("  | %s" % line)
        print("")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    candidate = _candidate(args.corpus, args.ablate)
    baseline = _baseline(args.corpus)

    candidate_results = evaluate(cases, candidate, k=args.k)
    baseline_results = evaluate(cases, baseline, k=args.k)
    candidate_totals = aggregate(candidate_results)
    baseline_totals = aggregate(baseline_results)

    print("retrieval evaluation · %d cases · top-k=%d" % (len(cases), args.k))
    for name, totals in (("baseline", baseline_totals), ("candidate", candidate_totals)):
        print(
            "%-9s R@%d=%.3f · MRR=%.3f · nDCG=%.3f · ctx=%.0f tok · pass=%.3f · negative_FP=%.0f"
            % (
                name,
                args.k,
                totals["recall_at_k"],
                totals["mrr"],
                totals["ndcg"],
                totals["avg_context_tokens"],
                totals["pass_rate"],
                totals["negative_false_positives"],
            )
        )
    print("")
    print("candidate cases:")
    for item in candidate_results:
        print(
            "  %-3s %-11s R=%.2f MRR=%.2f nDCG=%.2f ctx=%4d %s  %s"
            % (
                item.case_id,
                item.slice,
                item.recall,
                item.mrr,
                item.ndcg,
                item.context_tokens,
                "PASS" if item.passed else "FAIL",
                item.top_path,
            )
        )
    print("")

    if args.out:
        chosen = baseline_results if args.retriever == "baseline" else candidate_results
        name = "baseline" if args.retriever == "baseline" else "candidate"
        report = report_markdown(chosen, name, k=args.k)
        if args.retriever == "both":
            report += "\n---\n\n"
            report += report_markdown(baseline_results, "baseline", k=args.k)
        out_path = args.out
        if not os.path.isabs(out_path):
            out_path = os.path.join(BASE_DIR, out_path)
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(report)
        print("wrote %s" % out_path)
    return 0


def _citation_demo(result: RetrievalResult) -> List[object]:
    if not result.evidence:
        return []
    first = result.evidence[0]
    text_lines = first.text.splitlines()
    quote_line = ""
    quote_line_no = first.start_line
    for offset, line in enumerate(text_lines):
        if line.strip():
            quote_line = line.strip()
            quote_line_no = first.start_line + offset
            break
    return [
        Citation(first.evidence_id, first.path, quote_line_no, quote_line_no, quote_line),
        Citation("E99", first.path, quote_line_no, quote_line_no, quote_line),
        Citation(first.evidence_id, first.path + ".wrong", quote_line_no, quote_line_no, quote_line),
        Citation(first.evidence_id, first.path, first.end_line + 1, first.end_line + 1, quote_line),
        Citation(first.evidence_id, first.path, quote_line_no, quote_line_no, "definitely_not_in_this_file()"),
    ]


def cmd_cite(args: argparse.Namespace) -> int:
    cases = {case["id"]: case for case in load_cases(args.cases)}
    query = str(cases["Q02"]["query"]) if "Q02" in cases else "HikariPool timeout active_connections"
    result = _candidate(args.corpus, args.ablate).search(query, k=5)
    ledger = EvidenceLedger(result.evidence)
    print("evidence ids: %s" % ", ".join(ledger.ids()))
    labels = ["valid span", "unknown id", "wrong file", "span out of bounds", "quote not found"]
    for label, citation in zip(labels, _citation_demo(result)):
        check = ledger.validate(citation)
        print(
            "%-20s ok=%-5s issues=%s support_checked=%s"
            % (label, check.ok, check.issues or "-", check.support_checked)
        )
    print("")
    print("note: ok=True means the id, file, span and quote all line up.")
    print("      It does NOT prove that the quoted code supports the conclusion.")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    candidate = aggregate(evaluate(cases, _candidate(args.corpus, args.ablate), k=args.k))
    baseline = aggregate(evaluate(cases, _baseline(args.corpus), k=args.k))
    metrics = [
        ("Recall@%d" % args.k, "recall_at_k"),
        ("MRR", "mrr"),
        ("nDCG", "ndcg"),
        ("avg context tokens", "avg_context_tokens"),
        ("case pass rate", "pass_rate"),
        ("negative false positives", "negative_false_positives"),
    ]
    print("%-26s %10s %10s" % ("metric", "baseline", "candidate"))
    for label, key in metrics:
        print("%-26s %10.3f %10.3f" % (label, baseline[key], candidate[key]))
    print("")
    print("code-aware delta: R@%d %+.3f · MRR %+.3f · nDCG %+.3f · ctx %+.0f" % (
        args.k,
        candidate["recall_at_k"] - baseline["recall_at_k"],
        candidate["mrr"] - baseline["mrr"],
        candidate["ndcg"] - baseline["ndcg"],
        candidate["avg_context_tokens"] - baseline["avg_context_tokens"],
    ))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lesson 0020 code-RAG lab")
    parser.add_argument("--corpus", default=DEFAULT_CORPUS, help="corpus root")
    parser.add_argument("--cases", default=DEFAULT_CASES, help="retrieval eval cases")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="chunk and index the corpus")
    p_index.set_defaults(func=cmd_index)

    p_search = sub.add_parser("search", help="search the corpus")
    p_search.add_argument("query")
    p_search.add_argument("--k", type=int, default=5)
    p_search.add_argument("--baseline", action="store_true", help="use the naive baseline")
    p_search.add_argument("--json", action="store_true")
    p_search.add_argument("--ablate", default="", help="split,rerank,file_filter,kind_hint")
    p_search.set_defaults(func=cmd_search)

    p_evidence = sub.add_parser("evidence", help="show the evidence pack for a query")
    p_evidence.add_argument("query")
    p_evidence.add_argument("--k", type=int, default=5)
    p_evidence.add_argument("--lines", type=int, default=8)
    p_evidence.add_argument("--json", action="store_true")
    p_evidence.add_argument("--ablate", default="")
    p_evidence.set_defaults(func=cmd_evidence)

    p_eval = sub.add_parser("eval", help="evaluate retrieval quality")
    p_eval.add_argument("--k", type=int, default=5)
    p_eval.add_argument("--out", default="")
    p_eval.add_argument("--retriever", choices=["candidate", "baseline", "both"], default="candidate")
    p_eval.add_argument("--ablate", default="")
    p_eval.set_defaults(func=cmd_eval)

    p_cite = sub.add_parser("cite", help="run the line-span citation checks")
    p_cite.add_argument("--ablate", default="")
    p_cite.set_defaults(func=cmd_cite)

    p_compare = sub.add_parser("compare", help="compare baseline and candidate")
    p_compare.add_argument("--k", type=int, default=5)
    p_compare.add_argument("--ablate", default="")
    p_compare.set_defaults(func=cmd_compare)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
