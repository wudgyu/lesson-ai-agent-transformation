"""Structural chunking for a small Java microservice corpus.

The lab deliberately avoids a Java parser dependency. Production code should use
tree-sitter / JavaParser; this module keeps the same *shape* of output:
method-level chunks with path, symbol and exact line spans, plus config / docs /
pom blocks that a keyword retriever can rank.

Only the Python standard library is used, and the source stays compatible with
Python 3.9.
"""

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Chunk:
    """One retrievable unit with a citation-ready span."""

    path: str
    kind: str
    symbol: str
    start_line: int          # 1-based, inclusive
    end_line: int            # 1-based, inclusive
    text: str
    header: str = ""

    @property
    def chunk_id(self) -> str:
        return "%s:%d-%d" % (self.path, self.start_line, self.end_line)

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1


_JAVA_CONTROL = re.compile(
    r"^\s*(if|for|while|switch|catch|try|else|return|new|throw|synchronized|do)\b"
)
_CLASS_RE = re.compile(r"\b(class|interface|enum)\s+([A-Za-z_]\w*)")
_METHOD_NAME_RE = re.compile(r"([A-Za-z_]\w*)\s*\(")
_YAML_KEY_RE = re.compile(r"^(\s*)([A-Za-z0-9_.-]+):(.*)$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def read_corpus(root: str) -> List[Tuple[str, str]]:
    """Return (relative_posix_path, text) pairs, deterministic order."""
    items = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            with open(full, "r", encoding="utf-8") as handle:
                items.append((rel, handle.read()))
    items.sort(key=lambda pair: pair[0])
    return items


def chunk_corpus(root: str) -> List[Chunk]:
    chunks = []
    for rel, text in read_corpus(root):
        chunks.extend(chunk_file(rel, text))
    chunks.sort(key=lambda c: (c.path, c.start_line, c.end_line))
    return chunks


def chunk_file(path: str, text: str) -> List[Chunk]:
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".java":
        return _chunk_java(path, text)
    if suffix in (".yml", ".yaml"):
        return _chunk_yaml(path, text)
    if suffix in (".md", ".markdown"):
        return _chunk_markdown(path, text)
    if suffix == ".xml":
        return _chunk_xml(path, text)
    return chunk_text_windows(path, text)


def _include_prefix(lines: List[str], start: int) -> int:
    """Walk backwards over directly attached annotations / Javadoc lines."""
    i = start
    while i > 0:
        stripped = lines[i - 1].strip()
        if stripped.startswith("@") or stripped.startswith("*") or stripped.startswith("/**") or stripped.startswith("*/"):
            i -= 1
            continue
        break
    return i


def _match_brace(lines: List[str], start_idx: int, start_col: int) -> int:
    """Return the line index of the brace matching lines[start_idx][start_col]."""
    depth = 0
    in_string = False
    in_char = False
    in_block_comment = False
    for i in range(start_idx, len(lines)):
        line = lines[i]
        j = start_col if i == start_idx else 0
        while j < len(line):
            ch = line[j]
            nxt = line[j + 1] if j + 1 < len(line) else ""
            if in_block_comment:
                if ch == "*" and nxt == "/":
                    in_block_comment = False
                    j += 2
                    continue
                j += 1
                continue
            if in_string:
                if ch == "\\":
                    j += 2
                    continue
                if ch == '"':
                    in_string = False
                j += 1
                continue
            if in_char:
                if ch == "\\":
                    j += 2
                    continue
                if ch == "'":
                    in_char = False
                j += 1
                continue
            if ch == "/" and nxt == "/":
                break
            if ch == "/" and nxt == "*":
                in_block_comment = True
                j += 2
                continue
            if ch == '"':
                in_string = True
                j += 1
                continue
            if ch == "'":
                in_char = True
                j += 1
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            j += 1
    return len(lines) - 1


def _looks_like_method_start(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith("@") or stripped.startswith("//") or stripped.startswith("*") or stripped.startswith("/*"):
        return False
    if _JAVA_CONTROL.match(stripped):
        return False
    if "(" not in stripped or stripped.endswith(";"):
        return False
    return bool(_METHOD_NAME_RE.search(stripped))


def _top_level_classes(lines: List[str]) -> List[Tuple[int, str, str]]:
    """Return (line_index, kind, name) for top-level type declarations."""
    found = []
    depth = 0
    in_block_comment = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if in_block_comment:
            if "*/" in stripped:
                in_block_comment = False
            continue
        if stripped.startswith("/*"):
            if "*/" not in stripped:
                in_block_comment = True
            continue
        if stripped.startswith("//"):
            continue
        match = _CLASS_RE.search(line)
        if match and depth == 0:
            found.append((i, match.group(1), match.group(2)))
        # count braces outside strings approximately; enough for our corpus
        depth += line.count("{") - line.count("}")
    return found


def _chunk_java(path: str, text: str) -> List[Chunk]:
    lines = text.splitlines()
    if not lines:
        return []

    package_line = None
    import_lines = []
    for i, line in enumerate(lines):
        if line.strip().startswith("package "):
            package_line = i
        elif line.strip().startswith("import "):
            import_lines.append(i)

    chunks = []
    for class_idx, class_kind, class_name in _top_level_classes(lines):
        class_decl_start = _include_prefix(lines, class_idx)
        # Find the class opening brace (same line or a following line).
        open_line = class_idx
        open_col = -1
        while open_line < len(lines):
            col = lines[open_line].find("{")
            if col >= 0:
                open_col = col
                break
            open_line += 1
        if open_col < 0:
            continue
        close_line = _match_brace(lines, open_line, open_col)

        # Methods are detected at the top level of the class body.
        methods = []  # (prefix_start, start_line_with_open, end_line, name)
        i = open_line + 1
        while i < close_line:
            line = lines[i]
            if not _looks_like_method_start(line):
                i += 1
                continue
            # Accumulate a possibly multi-line signature until '{' or ';'.
            sig_lines = [line]
            j = i
            found_open = "{" in line
            found_semi = ";" in line
            while not found_open and not found_semi and j + 1 < close_line and len(sig_lines) < 8:
                j += 1
                sig_lines.append(lines[j])
                found_open = "{" in lines[j]
                found_semi = ";" in lines[j]
            if not found_open or found_semi:
                i = j + 1
                continue
            sig_text = "\n".join(sig_lines)
            name_match = _METHOD_NAME_RE.search(sig_text)
            if not name_match:
                i = j + 1
                continue
            method_name = name_match.group(1)
            prefix_start = _include_prefix(lines, i)
            # Match the first opening brace after the signature start.
            brace_line = i
            brace_col = -1
            scan = i
            while scan <= j:
                col = lines[scan].find("{")
                if col >= 0:
                    brace_line = scan
                    brace_col = col
                    break
                scan += 1
            if brace_col < 0:
                i = j + 1
                continue
            end_line = _match_brace(lines, brace_line, brace_col)
            methods.append((prefix_start, brace_line, end_line, method_name))
            i = end_line + 1

        # Class chunk: declaration + fields, ending before the first method.
        if methods:
            class_end = methods[0][0] - 1
        else:
            class_end = close_line
        while class_end > class_decl_start and not lines[class_end].strip():
            class_end -= 1
        if class_end < class_idx:
            class_end = class_idx

        header_lines = []
        if package_line is not None:
            header_lines.append(lines[package_line])
        for idx in import_lines:
            header_lines.append(lines[idx])
        header_lines.append(lines[class_idx])
        class_header = "\n".join(header_lines)
        class_text = "\n".join(lines[class_decl_start:class_end + 1])

        chunks.append(Chunk(
            path=path,
            kind="java_class",
            symbol=class_name,
            start_line=class_decl_start + 1,
            end_line=class_end + 1,
            text=class_text,
            header=class_header,
        ))

        # Method chunks carry the package/imports + class header + fields as
        # retrieval context. The chunk text itself stays citation-precise.
        context_prefix = []
        if package_line is not None:
            context_prefix.append(lines[package_line])
        for idx in import_lines:
            context_prefix.append(lines[idx])
        method_context = "\n".join(context_prefix + [class_text]).strip()
        for prefix_start, brace_line, end_line, method_name in methods:
            chunks.append(Chunk(
                path=path,
                kind="java_method",
                symbol="%s.%s" % (class_name, method_name),
                start_line=prefix_start + 1,
                end_line=end_line + 1,
                text="\n".join(lines[prefix_start:end_line + 1]),
                header=method_context,
            ))
    return chunks


def _chunk_yaml(path: str, text: str) -> List[Chunk]:
    lines = text.splitlines()
    entries = []  # (line_index, indent, dotted_key)
    stack = []    # (indent, key)
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _YAML_KEY_RE.match(line)
        if not match:
            continue
        indent = len(match.group(1))
        key = match.group(2)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        entries.append((i, indent, ".".join(item[1] for item in stack)))

    chunks = []
    for i, indent, key_path in entries:
        if indent not in (0, 2):
            continue
        end = i
        for j in range(i + 1, len(lines)):
            candidate = lines[j]
            if not candidate.strip() or candidate.lstrip().startswith("#"):
                continue
            candidate_indent = len(candidate) - len(candidate.lstrip())
            if candidate_indent <= indent:
                break
            end = j
        if end == i:
            continue  # leaf value, covered by its parent block
        chunks.append(Chunk(
            path=path,
            kind="yaml_block",
            symbol=key_path,
            start_line=i + 1,
            end_line=end + 1,
            text="\n".join(lines[i:end + 1]),
            header="%s > %s" % (path, key_path),
        ))
    return chunks


def _chunk_markdown(path: str, text: str) -> List[Chunk]:
    lines = text.splitlines()
    headings = []  # (line_index, level, title)
    for i, line in enumerate(lines):
        match = _HEADING_RE.match(line)
        if match:
            headings.append((i, len(match.group(1)), match.group(2).strip()))
    if not headings:
        return chunk_text_windows(path, text)

    doc_title = headings[0][2] if headings[0][1] == 1 else path
    chunks = []
    for pos, (i, level, title) in enumerate(headings):
        # Each chunk owns only its own prose, not its subsections. Otherwise the
        # H1 chunk contains the whole document and swallows every H2 section.
        end = len(lines) - 1
        if pos + 1 < len(headings):
            end = headings[pos + 1][0] - 1
        while end > i and not lines[end].strip():
            end -= 1
        ancestors = [h[2] for h in headings[:pos] if h[1] < level]
        if ancestors and ancestors[0] == doc_title:
            ancestors = ancestors[1:]
        header = "%s > %s" % (doc_title, " > ".join(ancestors + [title]))
        chunks.append(Chunk(
            path=path,
            kind="markdown_section",
            symbol=title,
            start_line=i + 1,
            end_line=end + 1,
            text="\n".join(lines[i:end + 1]),
            header=header,
        ))
    return chunks


def _chunk_xml(path: str, text: str) -> List[Chunk]:
    lines = text.splitlines()
    chunks = []
    i = 0
    while i < len(lines):
        if "<dependency>" in lines[i]:
            start = i
            while i < len(lines) and "</dependency>" not in lines[i]:
                i += 1
            end = i
            block = "\n".join(lines[start:end + 1])
            artifact = re.search(r"<artifactId>([^<]+)</artifactId>", block)
            version = re.search(r"<version>([^<]+)</version>", block)
            symbol = artifact.group(1) if artifact else "dependency"
            if version:
                symbol += " " + version.group(1)
            chunks.append(Chunk(
                path=path,
                kind="xml_block",
                symbol=symbol,
                start_line=start + 1,
                end_line=end + 1,
                text=block,
                header=path,
            ))
        elif "<properties>" in lines[i]:
            start = i
            while i < len(lines) and "</properties>" not in lines[i]:
                i += 1
            end = i
            chunks.append(Chunk(
                path=path,
                kind="xml_block",
                symbol="properties",
                start_line=start + 1,
                end_line=end + 1,
                text="\n".join(lines[start:end + 1]),
                header=path,
            ))
        i += 1
    if not chunks:
        return chunk_text_windows(path, text)
    return chunks


def chunk_text_windows(path: str, text: str, window: int = 40, overlap: int = 5) -> List[Chunk]:
    """Fixed line windows: the naive baseline used for comparison."""
    lines = text.splitlines()
    if not lines:
        return []
    step = max(1, window - overlap)
    chunks = []
    start = 0
    while start < len(lines):
        end = min(len(lines) - 1, start + window - 1)
        chunks.append(Chunk(
            path=path,
            kind="text_window",
            symbol="%s:%d" % (path, start + 1),
            start_line=start + 1,
            end_line=end + 1,
            text="\n".join(lines[start:end + 1]),
            header=path,
        ))
        if end == len(lines) - 1:
            break
        start += step
    return chunks
