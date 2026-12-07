"""The application folder, and the rule that the analyzer reads only from inside it.

Programs, copybooks, documents and the knowledge database are all looked for under APP_ROOT.
A folder named in an environment variable is used only when it is inside APP_ROOT; anything
outside is ignored and reported, so the analyzer never reads another folder such as a
personal documents library.
"""
from __future__ import annotations

import os

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCUMENT_DIR = os.path.join(APP_ROOT, "documents")


def inside_app(path: str) -> bool:
    """True when the path is the application folder or lies under it."""
    target = os.path.normcase(os.path.abspath(path))
    root = os.path.normcase(APP_ROOT)
    return target == root or target.startswith(root + os.sep)
