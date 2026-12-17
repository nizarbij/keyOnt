"""Business documents (Markdown, text, Word): split into passages, kept as knowledge snippets.

Teams write down what their data means in wikis, READMEs and Word documents. Each passage
becomes a `document` asset (file, line, heading, text). Inference attaches the passages that
name a concept or a metric to it as notes, so agents can cite them alongside the definitions.
Only text is read; nothing is executed or rendered.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from ..catalog import Asset, AssetKind, Catalog

DOCUMENTS = (".md", ".markdown", ".txt", ".docx")
# Repository chores, not business knowledge.
_SKIP = re.compile(r"^(license|licence|changelog|changes|contributing|code_of_conduct|security|codeowners|"
                   r"pull_request_template|issue_template|authors|notice|history)\b", re.I)
_MIN, _MAX = 60, 900
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def is_document(path: Path) -> bool:
    return path.suffix.lower() in DOCUMENTS and not _SKIP.match(path.stem)


def passages(path: Path) -> list[tuple[int, str, str]]:
    """(line, heading, text) for each passage worth keeping."""
    if path.suffix.lower() == ".docx":
        lines = _docx_lines(path)
    else:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if path.suffix.lower() in (".md", ".markdown") and any("{% docs" in x for x in lines[:200]):
        return []  # dbt doc blocks: already read as descriptions by the dbt reader
    out: list[tuple[int, str, str]] = []
    heading, start, buf = path.stem.replace("_", " "), 0, []
    fence = False

    def flush() -> None:
        text = " ".join(" ".join(buf).split())
        if len(text) >= _MIN:
            out.append((start + 1, heading, text[:_MAX] + ("…" if len(text) > _MAX else "")))
        buf.clear()

    for i, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith(("```", "~~~")):
            fence = not fence
            flush()
            continue
        if fence or line.startswith(("<!--", "![", "<img", "|")):
            continue
        h = re.match(r"^#{1,6}\s+(.+?)\s*#*$", line) or re.match(r"^\[H\d\]\s*(.+)$", line)
        if h:
            flush()
            heading = h.group(1).strip()
            continue
        if not line:
            flush()
            continue
        if not buf:
            start = i
        buf.append(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line.lstrip("-*+> ").replace("**", "").replace("`", "")))
    flush()
    return out


def _docx_lines(path: Path) -> list[str]:
    """Paragraphs of a Word document; headings marked [H1].., then a blank line between paragraphs."""
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    lines: list[str] = []
    for p in root.iter(f"{_W}p"):
        text = "".join(t.text or "" for t in p.iter(f"{_W}t")).strip()
        if not text:
            continue
        style = p.find(f"{_W}pPr/{_W}pStyle")
        level = re.search(r"(?:Heading|Titre)\s*(\d)", style.get(f"{_W}val", "")) if style is not None else None
        lines += [f"[H{level.group(1)}] {text}" if level else text, ""]
    return lines


def read_documents(files: list[tuple[Path, str]], cat: Catalog) -> tuple[int, int]:
    """Add every passage of these (path, relative name) documents. Returns (documents, passages)."""
    docs = n = 0
    for path, rel in files:
        try:
            found = passages(path)
        except (OSError, zipfile.BadZipFile, KeyError, ElementTree.ParseError):
            continue  # unreadable document: discovery goes on
        if not found:
            continue
        docs += 1
        for line, heading, text in found:
            cat.add(Asset(id=f"document:{rel}#{line}", kind=AssetKind.document, name=heading, description=text,
                          properties={"file": rel, "line": line}), f"{rel}:{line}")
            n += 1
    return docs, n
