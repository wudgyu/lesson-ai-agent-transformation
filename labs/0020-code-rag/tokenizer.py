"""Identifier-aware tokenization for code retrieval.

Code is not English prose. ``maximumPoolSize``, ``maximum-pool-size`` and
``setMaximumPoolSize`` should all share the tokens ``maximum``, ``pool``,
``size``. A whitespace tokenizer cannot do that, and exact identifiers such as
``HikariPool`` or ``NoSuchMethodError`` are often the strongest signal in an
alert.
"""

import re
from typing import Dict, Iterable, List, Set, Tuple


TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
STACK_FRAME_RE = re.compile(
    r"at\s+([A-Za-z_$][\w.$]*)\.([A-Za-z_$][\w$<>]*)\s*\(([^():]+?)(?::(\d+))?\)"
)
QUALIFIED_CALL_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9_$]*(?:\.[A-Za-z_$][\w$]*)*)\.([A-Za-z_$][\w$]*)\s*\("
)

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "before", "after",
    "by", "for", "from", "has", "have", "in", "is", "it", "its", "of", "on",
    "or", "that", "the", "this", "to", "was", "were", "when", "where", "which",
    "with", "one", "two", "all", "any", "can", "not", "no", "but", "if", "then",
}

SYNONYMS = [
    (re.compile(r"hikari|connection\s*pool", re.I),
     ["hikari", "pool", "connection", "datasource"]),
    (re.compile(r"no\s*such\s*method|nosuchmethoderror", re.I),
     ["nosuchmethod", "dependency", "classpath", "version"]),
    (re.compile(r"outofmemory|out\s*of\s*memory|\boom\b|heap", re.I),
     ["outofmemory", "heap", "memory", "leak"]),
    (re.compile(r"full\s*gc|old\s*generation", re.I),
     ["full", "gc", "heap", "old", "generation"]),
    (re.compile(r"cache\s*miss|stampede", re.I),
     ["cache", "miss", "ttl", "stampede", "singleflight"]),
    (re.compile(r"rejectedexecution|thread\s*pool", re.I),
     ["thread", "pool", "queue", "executor", "rejected"]),
    (re.compile(r"n\s*\+\s*1|query\s*count|select\s*\*", re.I),
     ["query", "loop", "repository", "select"]),
    (re.compile(r"staging|config\s*drift|configuration", re.I),
     ["config", "datasource", "url", "environment"]),
    (re.compile(r"circuit\s*breaker|ranking|p99", re.I),
     ["ranking", "timeout", "circuit", "breaker", "fallback"]),
    (re.compile(r"maximum\s*pool|pool\s*size", re.I),
     ["maximum", "pool", "size", "hikari"]),
]


def split_identifier(token: str) -> List[str]:
    """Split CamelCase / acronyms / snake_case into lowercase parts."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", token)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    text = re.sub(r"[_\-./:]+", " ", text)
    parts = [part.lower() for part in text.split() if part]
    return parts


def tokenize(text: str, keep_stopwords: bool = False) -> List[str]:
    """Return weighted-able tokens: full identifiers plus their parts."""
    tokens = []
    for match in TOKEN_RE.finditer(text):
        raw = match.group(0)
        parts = split_identifier(raw)
        if not parts:
            continue
        full = raw.lower()
        candidates = [full] + parts
        if len(parts) == 1:
            candidates = [full]
        for token in candidates:
            if not keep_stopwords and token in STOPWORDS:
                continue
            tokens.append(token)
    return tokens


def tokenize_set(text: str) -> Set[str]:
    return set(tokenize(text))


def parse_stack_frames(text: str) -> List[Dict[str, str]]:
    """Extract Java / JVM stack frames and exception method references."""
    frames = []
    for match in STACK_FRAME_RE.finditer(text):
        frames.append({
            "class": match.group(1),
            "method": match.group(2),
            "file": match.group(3),
            "line": match.group(4) or "",
        })
    for match in QUALIFIED_CALL_RE.finditer(text):
        class_name = match.group(1)
        method = match.group(2)
        if class_name in ("System", "String", "Object", "Class"):
            continue
        candidate = {
            "class": class_name,
            "method": method,
            "file": "",
            "line": "",
        }
        if candidate not in frames:
            frames.append(candidate)
    return frames


def extract_identifiers(text: str) -> List[str]:
    """Identifiers likely to be exact symbols (CamelCase, dotted, backticked)."""
    found = []
    for quoted in re.findall(r"`([^`]+)`", text):
        found.extend(TOKEN_RE.findall(quoted))
    for match in TOKEN_RE.finditer(text):
        raw = match.group(0)
        if raw.lower() in STOPWORDS:
            continue
        if any(char.isupper() for char in raw) or "_" in raw or "." in raw:
            found.append(raw)
    # Preserve order, remove duplicates.
    seen = set()
    unique = []
    for item in found:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def expand_query(text: str) -> List[str]:
    extra = []
    for pattern, terms in SYNONYMS:
        if pattern.search(text):
            extra.extend(terms)
    return extra


def query_tokens(text: str) -> List[str]:
    """Tokens for BM25 plus light symptom -> code expansion."""
    tokens = tokenize(text)
    for frame in parse_stack_frames(text):
        tokens.extend(split_identifier(frame["class"].split(".")[-1]))
        tokens.extend(split_identifier(frame["method"]))
        if frame["file"]:
            tokens.extend(split_identifier(frame["file"]))
    tokens.extend(expand_query(text))
    return tokens
