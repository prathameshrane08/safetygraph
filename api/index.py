"""Vercel entry point: serves the SafetyGraph app as a view-only online demo."""

import os
import sys
from pathlib import Path

os.environ.setdefault("SAFETYGRAPH_HOSTED", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from safetygraph.server import Handler as handler  # noqa: E402,F401  (Vercel looks for `handler`)
