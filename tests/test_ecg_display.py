"""Run the browser display-scaling regression from the main test suite."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_browser_display_scaling_regression():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the browser display regression")
    assert node is not None
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "tests/test_ecg_display.js"],
        cwd=root,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
