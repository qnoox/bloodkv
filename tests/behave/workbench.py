#!/usr/bin/env python3
"""SQL in the dashboard, in a real browser. Needs node and Playwright; says so and passes when they are missing."""
import os, shutil, subprocess, tempfile
from rig import Server, main

HERE = os.path.dirname(os.path.abspath(__file__))


def test_workbench():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode:
        print("left out: no node with Playwright")
        return
    d = tempfile.mkdtemp(prefix="bloodkv-bench-", dir=os.environ.get("TMPDIR"))
    os.mkdir(d + "/logs")
    with open(d + "/sales.csv", "w") as f:
        f.write("day,land,amount\n")
        for i in range(5000): f.write("2026-%02d-%02d,%s,%d.5\n" % (i % 12 + 1, i % 28 + 1, ("de", "fr", "se")[i % 3], i % 100))
    for m in (1, 2): open(d + "/logs/2026-0%d.csv" % m, "w").write("n\n%d\n" % m)
    with Server("--requirepass", "sesame") as s:
        r = subprocess.run(["node", os.path.join(HERE, "workbench.js"), str(s.port), "sesame", d], capture_output=True, text=True, timeout=110)
        assert r.returncode == 0, r.stderr[-2500:]


if __name__ == "__main__":
    main(globals())
