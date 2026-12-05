"""Line-span citation checking.

A citation can fail in four different ways:

* it points at an evidence id that does not exist in this run;
* it points at a different file;
* it points outside the evidence's line span;
* the quote is not present in the cited span.

Passing all four checks only proves *existence and location*. It does not prove
that the quoted code supports the conclusion. That last step needs a judge, an
NLI model or a human.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from retrieval import Evidence


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Citation:
    evidence_id: str
    path: str
    start_line: int
    end_line: int
    quote: str


@dataclass
class CitationCheck:
    citation: Citation
    ok: bool
    issues: List[str] = field(default_factory=list)
    verified_span: str = ""
    support_checked: bool = False

    def as_dict(self) -> Dict[str, object]:
        return {
            "evidence_id": self.citation.evidence_id,
            "ok": self.ok,
            "issues": list(self.issues),
            "support_checked": self.support_checked,
        }


class EvidenceLedger:
    def __init__(self, evidence: Iterable[Evidence] = ()) -> None:
        self._items: Dict[str, Evidence] = {}
        for item in evidence:
            self.add(item)

    def add(self, evidence: Evidence) -> None:
        if evidence.evidence_id in self._items:
            raise ValueError("duplicate evidence id: %s" % evidence.evidence_id)
        self._items[evidence.evidence_id] = evidence

    def get(self, evidence_id: str) -> Optional[Evidence]:
        return self._items.get(evidence_id)

    def ids(self) -> List[str]:
        return list(self._items.keys())

    def __len__(self) -> int:
        return len(self._items)

    def validate(self, citation: Citation) -> CitationCheck:
        issues = []
        evidence = self.get(citation.evidence_id)
        if evidence is None:
            return CitationCheck(citation=citation, ok=False, issues=["unknown_evidence"])

        if citation.path != evidence.path:
            issues.append("path_mismatch")

        if citation.start_line > citation.end_line:
            issues.append("invalid_span")
        if (
            citation.start_line < evidence.start_line
            or citation.end_line > evidence.end_line
            or citation.start_line > evidence.end_line
        ):
            issues.append("span_out_of_bounds")

        if not citation.quote.strip():
            issues.append("empty_quote")

        verified_span = ""
        if not issues:
            verified_span = _span_text(
                evidence, citation.start_line, citation.end_line
            )
            if _normalize(citation.quote) not in _normalize(verified_span):
                issues.append("quote_not_found")

        return CitationCheck(
            citation=citation,
            ok=not issues,
            issues=issues,
            verified_span=verified_span,
            support_checked=False,
        )

    def validate_all(self, citations: Iterable[Citation]) -> List[CitationCheck]:
        return [self.validate(citation) for citation in citations]


def _span_text(evidence: Evidence, start_line: int, end_line: int) -> str:
    text_lines = evidence.text.splitlines()
    offset_start = start_line - evidence.start_line
    offset_end = end_line - evidence.start_line
    return "\n".join(text_lines[offset_start:offset_end + 1])
