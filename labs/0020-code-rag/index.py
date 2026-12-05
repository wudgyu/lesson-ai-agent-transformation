"""A small, deterministic BM25 index with field weights.

The point is not to compete with Lucene. The point is to make the retrieval
layer inspectable: you can see which field matched, why a chunk ranked where it
did, and what changes when you split identifiers or add path/symbol boosts.
"""

import math
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from chunker import Chunk
from tokenizer import tokenize


def simple_tokenize(text: str) -> List[str]:
    """The naive baseline: lowercase words, no identifier splitting."""
    return re.findall(r"[a-z0-9]+", text.lower())


@dataclass
class IndexedChunk:
    chunk: Chunk
    tf: Dict[str, float]
    doc_len: float


class BM25Index:
    def __init__(
        self,
        chunks: Sequence[Chunk],
        field_weights: Optional[Dict[str, float]] = None,
        tokenizer: Callable[[str], List[str]] = tokenize,
        k1: float = 1.2,
        b: float = 0.75,
    ) -> None:
        self.chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self.tokenizer = tokenizer
        self.field_weights = field_weights or {
            "symbol": 4.0,
            "path": 2.0,
            "context": 1.5,
            "body": 1.0,
        }
        self.documents: List[IndexedChunk] = []
        self.df: Dict[str, int] = {}
        self.avgdl = 1.0
        self._build()

    def _fields(self, chunk: Chunk) -> Dict[str, str]:
        return {
            "symbol": "%s %s" % (chunk.symbol, chunk.kind.replace("_", " ")),
            "path": chunk.path,
            "context": chunk.header,
            "body": chunk.text,
        }

    def _build(self) -> None:
        total_len = 0.0
        for chunk in self.chunks:
            fields = self._fields(chunk)
            tf: Dict[str, float] = {}
            for field, text in fields.items():
                weight = self.field_weights.get(field, 0.0)
                if weight == 0.0:
                    continue
                for token in self.tokenizer(text):
                    tf[token] = tf.get(token, 0.0) + weight
            doc_len = sum(tf.values())
            total_len += doc_len
            self.documents.append(IndexedChunk(chunk=chunk, tf=tf, doc_len=doc_len))
            for token in tf:
                self.df[token] = self.df.get(token, 0) + 1
        if self.documents:
            self.avgdl = total_len / len(self.documents)
        else:
            self.avgdl = 1.0

    @property
    def size(self) -> int:
        return len(self.documents)

    def idf(self, term: str) -> float:
        n = float(len(self.documents))
        df = float(self.df.get(term, 0))
        if df == 0.0:
            return 0.0
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def score(self, query_terms: Sequence[str], doc: IndexedChunk) -> float:
        if not doc.tf:
            return 0.0
        score = 0.0
        norm = self.k1 * (1.0 - self.b + self.b * doc.doc_len / self.avgdl)
        for term in set(query_terms):
            tf = doc.tf.get(term, 0.0)
            if tf <= 0.0:
                continue
            score += self.idf(term) * tf * (self.k1 + 1.0) / (tf + norm)
        return score

    def search(self, query_terms: Sequence[str], top_k: int = 10) -> List[Tuple[Chunk, float]]:
        scored = []
        for doc in self.documents:
            value = self.score(query_terms, doc)
            if value > 0.0:
                scored.append((doc.chunk, value))
        scored.sort(key=lambda pair: (-pair[1], pair[0].path, pair[0].start_line))
        return scored[:top_k]

    def term_coverage(self, query_terms: Sequence[str], chunk: Chunk) -> float:
        """Fraction of unique query terms present in a chunk's weighted fields."""
        terms = set(query_terms)
        if not terms:
            return 0.0
        for doc in self.documents:
            if doc.chunk == chunk:
                present = sum(1 for term in terms if doc.tf.get(term, 0.0) > 0.0)
                return present / float(len(terms))
        return 0.0

    def stats(self) -> Dict[str, float]:
        return {
            "chunks": float(len(self.documents)),
            "terms": float(len(self.df)),
            "avg_doc_len": round(self.avgdl, 2),
        }
