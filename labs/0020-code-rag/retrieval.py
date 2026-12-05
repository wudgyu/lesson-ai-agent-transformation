"""Retrieve -> read -> evidence packing for code.

Two retrievers are provided on purpose:

* ``BaselineRetriever``: fixed 40-line windows, lowercase word tokens, body-only
  BM25. This is what "just grep the repo" looks like when wrapped in RAG.
* ``CodeRetriever``: structural chunks, identifier-aware tokens, field boosts,
  stack-frame parsing, a small rerank, file diversity and a no-answer gate.

The comparison is the lesson: code retrieval is a layer with its own metrics,
not a prompt trick.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from chunker import Chunk, chunk_corpus, chunk_text_windows, read_corpus
from index import BM25Index, simple_tokenize
from tokenizer import extract_identifiers, parse_stack_frames, query_tokens, tokenize


YAML_KINDS = ("yaml_block",)
XML_KINDS = ("xml_block",)
JAVA_KINDS = ("java_class", "java_method")
MARKDOWN_KINDS = ("markdown_section",)


def estimate_tokens(text: str) -> int:
    """A deliberately simple, deterministic estimate (characters / 4)."""
    return max(1, (len(text) + 3) // 4)


@dataclass
class ParsedQuery:
    raw: str
    tokens: List[str]
    stack_frames: List[Dict[str, str]]
    identifiers: List[str]
    kind_hint: str
    path_terms: List[str]
    file_hints: List[str]
    line_hint: Optional[int]


@dataclass
class RetrievalHit:
    chunk: Chunk
    score: float
    bm25: float
    reasons: List[str] = field(default_factory=list)


@dataclass
class Evidence:
    evidence_id: str
    path: str
    kind: str
    symbol: str
    start_line: int
    end_line: int
    text: str
    context: str
    tokens: int
    score: float
    truncated: bool = False

    def as_dict(self) -> Dict[str, object]:
        return {
            "id": self.evidence_id,
            "path": self.path,
            "kind": self.kind,
            "symbol": self.symbol,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "text": self.text,
            "context": self.context,
            "tokens": self.tokens,
            "score": round(self.score, 3),
            "truncated": self.truncated,
        }


@dataclass
class RetrievalResult:
    query: str
    hits: List[RetrievalHit]
    evidence: List[Evidence]
    no_answer: bool
    coverage: float
    diagnostics: Dict[str, object] = field(default_factory=dict)


def parse_query(text: str, use_split: bool = True) -> ParsedQuery:
    lower = text.lower()
    frames = parse_stack_frames(text)
    identifiers = extract_identifiers(text)
    path_terms = []
    for match in re.finditer(r"[a-z0-9]+(?:-[a-z0-9]+)+", lower):
        term = match.group(0)
        if term.endswith("-api") or "/" in term or "." in term:
            path_terms.append(term)
    file_hints = []
    for match in re.finditer(r"([A-Za-z0-9_-]+\.(?:java|yml|yaml|xml|md))", text, re.I):
        name = match.group(1).lower()
        path_terms.append(name)
        if name not in file_hints:
            file_hints.append(name)

    kind_hint = ""
    if re.search(r"application\.ya?ml|\.ya?ml\b", lower):
        kind_hint = "yaml"
    elif re.search(r"pom\.xml|dependenc|classpath|maven|artifact", lower):
        kind_hint = "xml"
    elif re.search(r"runbook|verify|mitigat|checklist", lower):
        kind_hint = "markdown"
    elif re.search(r"\.java\b|stack\s*trace|method|class\b|line\s+\d+", lower):
        kind_hint = "java"
    elif re.search(r"maximumpoolsize|setmaximumpoolsize|datasourceconfig", lower):
        kind_hint = "java"
    elif re.search(r"datasource|configuration|configured|config|propert", lower):
        kind_hint = "yaml"

    line_hint = None
    for frame in frames:
        if frame.get("line"):
            try:
                line_hint = int(frame["line"])
                break
            except ValueError:
                pass

    tokens = query_tokens(text) if use_split else simple_tokenize(text)
    return ParsedQuery(
        raw=text,
        tokens=tokens,
        stack_frames=frames,
        identifiers=identifiers,
        kind_hint=kind_hint,
        path_terms=path_terms,
        file_hints=file_hints,
        line_hint=line_hint,
    )


class CodeRetriever:
    """A code-aware retriever over structural chunks."""

    def __init__(
        self,
        chunks: Sequence[Chunk],
        max_per_path: int = 2,
        token_budget: int = 1200,
        min_coverage: float = 0.15,
        ablate: Optional[Sequence[str]] = None,
    ) -> None:
        self.chunks = list(chunks)
        self.ablate = set(ablate or [])
        index_tokenizer = simple_tokenize if "split" in self.ablate else tokenize
        self.index = BM25Index(self.chunks, tokenizer=index_tokenizer)
        self.max_per_path = max_per_path
        self.token_budget = token_budget
        self.min_coverage = min_coverage

    @classmethod
    def from_corpus(cls, root: str, **kwargs: object) -> "CodeRetriever":
        return cls(chunk_corpus(root), **kwargs)

    def search(self, query: str, k: int = 5) -> RetrievalResult:
        parsed = parse_query(query, use_split="split" not in self.ablate)
        bm25_hits = self.index.search(parsed.tokens, top_k=max(k * 4, 12))
        file_filter = ""
        if parsed.file_hints and "file_filter" not in self.ablate:
            matching_docs = [
                doc for doc in self.index.documents
                if os.path.basename(doc.chunk.path).lower() in parsed.file_hints
            ]
            if matching_docs:
                bm25_hits = sorted(
                    [
                        (doc.chunk, self.index.score(parsed.tokens, doc))
                        for doc in matching_docs
                    ],
                    key=lambda pair: (-pair[1], pair[0].path, pair[0].start_line),
                )
                file_filter = ",".join(parsed.file_hints)
            else:
                # An explicit file that does not exist is a user error, not a
                # reason to fall back to the whole repository.
                bm25_hits = []
                file_filter = "miss:" + ",".join(parsed.file_hints)
        reranked = self._rerank(parsed, bm25_hits)
        selected = self._select(reranked, k)

        coverage = 0.0
        if selected:
            coverage = self.index.term_coverage(parsed.tokens, selected[0].chunk)
        no_answer = not selected or coverage < self.min_coverage

        evidence = [] if no_answer else self._pack(selected)
        diagnostics = {
            "tokens": len(parsed.tokens),
            "candidates": len(bm25_hits),
            "kind_hint": parsed.kind_hint,
            "file_filter": file_filter,
            "stack_frames": parsed.stack_frames,
            "identifiers": parsed.identifiers,
            "coverage": round(coverage, 3),
        }
        return RetrievalResult(
            query=query,
            hits=selected,
            evidence=evidence,
            no_answer=no_answer,
            coverage=coverage,
            diagnostics=diagnostics,
        )

    def _rerank(
        self,
        parsed: ParsedQuery,
        scored: Sequence[Tuple[Chunk, float]],
    ) -> List[RetrievalHit]:
        if "rerank" in self.ablate:
            return [
                RetrievalHit(chunk=chunk, score=bm25, bm25=bm25, reasons=["bm25"])
                for chunk, bm25 in scored
            ]
        hits = []
        for chunk, bm25 in scored:
            score = bm25
            reasons = ["bm25"]
            symbol_lower = chunk.symbol.lower()
            path_lower = chunk.path.lower()
            text_lower = chunk.text.lower()

            for frame in parsed.stack_frames:
                simple_class = frame["class"].split(".")[-1].lower()
                method = frame["method"].lower()
                file_name = os.path.basename(frame.get("file", "")).lower()
                if simple_class and (simple_class in symbol_lower or simple_class in text_lower):
                    score += 8.0
                    reasons.append("stack_class")
                if method and method in symbol_lower:
                    score += 6.0
                    reasons.append("stack_method")
                if file_name and file_name == os.path.basename(path_lower):
                    score += 4.0
                    reasons.append("stack_file")
                if frame.get("line"):
                    try:
                        line_no = int(frame["line"])
                    except ValueError:
                        line_no = -1
                    if chunk.start_line <= line_no <= chunk.end_line:
                        score += 3.0
                        reasons.append("stack_line")

            for identifier in parsed.identifiers:
                ident = identifier.lower()
                if ident in symbol_lower:
                    score += 5.0
                    reasons.append("identifier_symbol")
                elif ident in path_lower:
                    score += 2.0
                    reasons.append("identifier_path")
                elif ident in text_lower:
                    score += 3.0
                    reasons.append("identifier_text")

            for term in parsed.path_terms:
                if term in path_lower:
                    score += 1.5
                    reasons.append("path_term")

            file_name = os.path.basename(path_lower)
            for hint in parsed.file_hints:
                if file_name == hint:
                    score += 10.0
                    reasons.append("file_hint")
                    break

            if parsed.kind_hint and "kind_hint" not in self.ablate:
                if parsed.kind_hint == "yaml" and chunk.kind in YAML_KINDS:
                    score += 2.5
                    reasons.append("kind_yaml")
                elif parsed.kind_hint == "xml" and chunk.kind in XML_KINDS:
                    score += 2.5
                    reasons.append("kind_xml")
                elif parsed.kind_hint == "markdown" and chunk.kind in MARKDOWN_KINDS:
                    score += 2.5
                    reasons.append("kind_markdown")
                elif parsed.kind_hint == "java" and chunk.kind in JAVA_KINDS:
                    score += 2.0
                    reasons.append("kind_java")

            term_coverage = self.index.term_coverage(parsed.tokens, chunk)
            score += 1.5 * term_coverage
            if term_coverage >= 0.5:
                reasons.append("term_coverage")

            # A small tie-break toward more specific chunks (shorter span).
            score += 0.5 / max(1, chunk.line_count)
            hits.append(RetrievalHit(chunk=chunk, score=score, bm25=bm25, reasons=reasons))

        hits.sort(key=lambda hit: (-hit.score, hit.chunk.path, hit.chunk.start_line))
        return hits

    def _select(self, hits: Sequence[RetrievalHit], k: int) -> List[RetrievalHit]:
        selected = []
        per_path: Dict[str, int] = {}
        for hit in hits:
            if len(selected) >= k:
                break
            path = hit.chunk.path
            if per_path.get(path, 0) >= self.max_per_path:
                continue
            if any(self._ranges_overlap(hit.chunk, other.chunk) for other in selected):
                continue
            selected.append(hit)
            per_path[path] = per_path.get(path, 0) + 1
        return selected

    @staticmethod
    def _ranges_overlap(left: Chunk, right: Chunk) -> bool:
        if left.path != right.path:
            return False
        return not (left.end_line < right.start_line or right.end_line < left.start_line)

    def _pack(self, hits: Sequence[RetrievalHit]) -> List[Evidence]:
        evidence = []
        used = 0
        for rank, hit in enumerate(hits, start=1):
            chunk = hit.chunk
            tokens = estimate_tokens(chunk.text) + estimate_tokens(chunk.header)
            if evidence and used + tokens > self.token_budget:
                continue
            evidence.append(Evidence(
                evidence_id="E%d" % (len(evidence) + 1),
                path=chunk.path,
                kind=chunk.kind,
                symbol=chunk.symbol,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                text=chunk.text,
                context=chunk.header,
                tokens=tokens,
                score=hit.score,
            ))
            used += tokens
        return evidence


class BaselineRetriever:
    """Fixed-window, body-only BM25: the comparison group."""

    def __init__(self, chunks: Sequence[Chunk], token_budget: int = 1200) -> None:
        self.chunks = list(chunks)
        self.index = BM25Index(
            self.chunks,
            field_weights={"body": 1.0},
            tokenizer=simple_tokenize,
        )
        self.token_budget = token_budget

    @classmethod
    def from_corpus(cls, root: str, **kwargs: object) -> "BaselineRetriever":
        chunks = []
        for rel, text in read_corpus(root):
            chunks.extend(chunk_text_windows(rel, text))
        chunks.sort(key=lambda c: (c.path, c.start_line, c.end_line))
        return cls(chunks, **kwargs)

    def search(self, query: str, k: int = 5) -> RetrievalResult:
        scored = self.index.search(simple_tokenize(query), top_k=k)
        hits = [RetrievalHit(chunk=chunk, score=score, bm25=score, reasons=["bm25_body"])
                for chunk, score in scored]
        evidence = []
        used = 0
        for hit in hits:
            tokens = estimate_tokens(hit.chunk.text)
            if evidence and used + tokens > self.token_budget:
                continue
            evidence.append(Evidence(
                evidence_id="E%d" % (len(evidence) + 1),
                path=hit.chunk.path,
                kind=hit.chunk.kind,
                symbol=hit.chunk.symbol,
                start_line=hit.chunk.start_line,
                end_line=hit.chunk.end_line,
                text=hit.chunk.text,
                context="",
                tokens=tokens,
                score=hit.score,
            ))
            used += tokens
        return RetrievalResult(
            query=query,
            hits=hits,
            evidence=evidence,
            no_answer=False,
            coverage=0.0,
            diagnostics={"tokens": len(simple_tokenize(query))},
        )
