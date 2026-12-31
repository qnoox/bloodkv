#!/usr/bin/env python3
"""The kinds of keys: from the names alone, with SQL, and as the page shows them of a copy. Needs node, and Playwright for the page; says so and passes when they are missing."""
import os, shutil, subprocess, tempfile
from rig import BIN, STARTED, Server, eq, free_port, main

HERE = os.path.dirname(os.path.abspath(__file__))


def node(*args, limit=110):
    r = subprocess.run(["node", *args], capture_output=True, text=True, timeout=limit)
    assert r.returncode == 0, r.stderr[-3000:] or r.stdout[-3000:]
    print("     " + r.stdout.strip().split("\n")[-1])


def test_names():
    if not shutil.which("node"): return print("left out: no node")
    with Server() as s: node(os.path.join(HERE, "kinds.js"), str(s.port))


if __name__ == "__main__":
    main(globals())
