"""Vercel entry point: serves the SafetyGraph app as a view-only online demo.

vercel.json rewrites every request to /api/index?__path=<original path>; the handler
restores the original path before the normal routing runs.
"""

import os
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

os.environ.setdefault("SAFETYGRAPH_HOSTED", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from safetygraph.server import Handler  # noqa: E402


def original_path(path: str) -> str:
    parts = urlsplit(path)
    if not parts.path.startswith("/api/index"):
        return path
    query = parse_qsl(parts.query, keep_blank_values=True)
    real = next((v for k, v in query if k == "__path"), "") or "/"
    rest = [(k, v) for k, v in query if k != "__path"]
    return "/" + real.lstrip("/") + ("?" + urlencode(rest) if rest else "")


class handler(Handler):  # Vercel looks for a top-level `handler`
    def do_GET(self):
        self.path = original_path(self.path)
        super().do_GET()

    def do_POST(self):
        self.path = original_path(self.path)
        super().do_POST()
