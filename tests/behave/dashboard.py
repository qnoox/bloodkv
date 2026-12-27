#!/usr/bin/env python3
"""The dashboard in a real browser. Needs node and Playwright; says so and passes when they are missing."""
import os, shutil, subprocess
from rig import Server, main

HERE = os.path.dirname(os.path.abspath(__file__))


def test_dashboard():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode:
        print("left out: no node with Playwright")
        return
    with Server("--requirepass", "sesame") as s:
        r = subprocess.run(["node", os.path.join(HERE, "dashboard.js"), str(s.port), "sesame"], capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr[-1500:]


if __name__ == "__main__":
    main(globals())
