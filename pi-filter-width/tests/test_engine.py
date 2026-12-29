"""Runs engine_check.js with Node.js when it is installed."""
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def test_engine_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    r = subprocess.run([node, os.path.join(HERE, "engine_check.js")], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "all passed" in r.stdout
