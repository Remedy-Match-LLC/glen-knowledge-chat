"""Runs tests/test_portal_scan_history_badges.js: the Scan History "Current" and
"Viewing" marks, including the pre-1780 fallback for a payload with no
newest_scan_date (card 1780)."""
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_scan_history_badges():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, str(ROOT / "tests" / "test_portal_scan_history_badges.js")],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "ok test_portal_scan_history_badges" in out.stdout
