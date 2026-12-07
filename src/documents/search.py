"""Look in documents for what a copybook field means.

The only folder searched is the documents folder inside the application (see paths.py). Text, Markdown,
CSV, HTML, XML, JSON and Word (.docx) files are read; other files are skipped.
A field's mentions are the lines that name it. A definition is a mention that also explains the field
('ACOP-ACTV-FLG means the account is active'); definitions come first.
"""
from __future__ import annotations

import html
import os
import re
import zipfile

from ..paths import DOCUMENT_DIR

TEXT_SUFFIXES = (".txt", ".md", ".csv", ".html", ".htm", ".xml", ".json", ".rst", ".log")
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_MENTIONS = 5
DEFINITION = re.compile(
    r"\b(means|stands for|refers to|is used to|indicates|represents|is the|is a|is an|holds|contains)\b",
    re.IGNORECASE)
CODE_WORDS = re.compile(r"\b(MOVE|IF|PERFORM|EXEC|END-IF|COMPUTE|ADD|SUBTRACT|DISPLAY|CALL|EVALUATE|WHEN|SET|SPACES|ZERO)\b")


def document_folders() -> list[str]:
    """The application's documents folder, when it exists. Nothing outside the application is read."""
    return [DOCUMENT_DIR] if os.path.isdir(DOCUMENT_DIR) else []


def _read(path: str) -> str | None:
    suffix = os.path.splitext(path)[1].lower()
    if os.path.getsize(path) > MAX_FILE_BYTES:
        return None
    if suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        return html.unescape(re.sub(r"<[^>]+>", "", xml))
    if suffix in TEXT_SUFFIXES:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    return None


def load_documents(folders: list[str]) -> list[tuple[str, list[str]]]:
    """(file name, lines) for every readable document under the folders."""
    loaded = []
    for folder in folders:
        for root, _dirs, files in os.walk(folder):
            for name in files:
                try:
                    text = _read(os.path.join(root, name))
                except (OSError, KeyError, zipfile.BadZipFile):
                    continue
                if text:
                    loaded.append((name, text.splitlines()))
    return loaded


def _pattern(name: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9-]){re.escape(name)}(?![A-Za-z0-9-])", re.IGNORECASE)


LEADING_VERB = re.compile(r"^(means|stands for|is the|is a|is an|is|indicates|holds|contains)\b\s*", re.IGNORECASE)


def is_prose(line: str) -> bool:
    """True for a sentence of words. Listings, code and lines of numbers are not prose."""
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", line)
    if len(words) < 3 or CODE_WORDS.search(line.upper()):
        return False
    return not re.match(r"\s*\d{3,}", line) and sum(ch.isdigit() for ch in line) <= len(line) * 0.1


def meaning_in_line(line: str, name: str) -> str:
    """The line with the field name, its separators and a leading verb removed:
    'ACOP-ACTV-FLG means the account is active' becomes 'the account is active'."""
    text = _pattern(name).sub(" ", line).strip(" \t:=-|,.;")
    return LEADING_VERB.sub("", text).strip(" \t:=-|,.;")


class DocumentIndex:
    """The documents under the configured folders, read the first time a field needs them."""

    def __init__(self, folders: list[str] | None = None):
        self.folders = document_folders() if folders is None else list(folders)
        self._documents: list[tuple[str, list[str]]] | None = None

    @property
    def files_read(self) -> int:
        return len(self._documents or [])

    def search(self, name: str) -> list[dict]:
        """Up to MAX_MENTIONS lines that name the field, definitions first."""
        if not self.folders:
            return []
        if self._documents is None:
            self._documents = load_documents(self.folders)
        pattern = _pattern(name)
        found = []
        for file_name, lines in self._documents:
            for number, line in enumerate(lines, start=1):
                if pattern.search(line):
                    text = " ".join(line.split())[:300]
                    kind = "definition" if DEFINITION.search(line) and is_prose(line) else "mention"
                    found.append({"file": file_name, "line": number, "kind": kind, "text": text})
        found.sort(key=lambda hit: hit["kind"] != "definition")
        return found[:MAX_MENTIONS]


def list_documents() -> dict:
    """The documents folder and the files in it that the analyzer reads, for the web app."""
    files = []
    if os.path.isdir(DOCUMENT_DIR):
        for root, _dirs, names in os.walk(DOCUMENT_DIR):
            for name in sorted(names):
                suffix = os.path.splitext(name)[1].lower()
                if suffix in TEXT_SUFFIXES or suffix == ".docx":
                    path = os.path.join(root, name)
                    files.append({"name": os.path.relpath(path, DOCUMENT_DIR).replace(os.sep, "/"),
                                  "bytes": os.path.getsize(path)})
    return {"folder": DOCUMENT_DIR, "exists": os.path.isdir(DOCUMENT_DIR), "files": files}
