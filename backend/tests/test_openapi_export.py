"""Verify OpenAPI schema export is deterministic and includes core API routes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXPORT_SCRIPT = BACKEND_DIR / "scripts" / "export_openapi.py"


def test_export_openapi_is_deterministic_and_complete():
    first = subprocess.run(
        [sys.executable, str(EXPORT_SCRIPT), "-"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    second = subprocess.run(
        [sys.executable, str(EXPORT_SCRIPT), "-"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert first == second

    spec = json.loads(first)
    assert "openapi" in spec
    paths = spec["paths"]
    for required in ("/api/health", "/api/tasks", "/api/journal/{day}", "/api/agents/ask/stream"):
        assert required in paths
    assert len(spec["components"]["schemas"]) >= 20
