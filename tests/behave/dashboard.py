#!/usr/bin/env python3
"""The dashboard in a real browser. Needs node and Playwright; says so and passes when they are missing."""
import os, shutil, subprocess
from full_disk import Disk, can_have_disks
from rig import Server, eq, main

HERE = os.path.dirname(os.path.abspath(__file__))


def can_browse():
    ok = shutil.which("node") and not subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode
    if not ok: print("left out: no node with Playwright")
    return ok


def browse(s, *args):
    r = subprocess.run(["node", os.path.join(HERE, "dashboard.js"), str(s.port), *args], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-1500:]


def test_dashboard():
    if not can_browse(): return
    with Server("--requirepass", "sesame") as s: browse(s, "sesame")


def test_a_full_disk():
    """It is why one looks. All that reads goes on, and the page says what is wrong until it is over."""
    if not can_browse(): return
    if not can_have_disks(): return print("left out: no small disks here")
    with Disk() as d:
        c = d.s.client()
        for v in ("hi", "hello"): eq(c.call("set", "greeting", v), "OK")
        c.call("waitaof", 1, 0, 0)
        d.fill(200_000)
        d.write_until_refused(c)
        browse(d.s, "", "full", d.seen + "/hog")


def test_rights():
    """A user who lacks a right that the page asks for sees the rest, and which right is missing."""
    if not can_browse(): return
    with Server("--requirepass", "sesame", "--databases", "4") as s: browse(s, "sesame", "rights")


def test_long_values():
    """The timeline is quick when the values are long, and nothing that it has shortened gets anywhere else."""
    if not can_browse(): return
    with Server() as s: browse(s, "", "long")


def test_a_key_whose_time_is_over():
    """It comes back without its old end, and the page says so."""
    if not can_browse(): return
    with Server() as s: browse(s, "", "over")


def test_tables():
    """What is in tables and in sets of vectors, and what their timeline says."""
    if not can_browse(): return
    with Server() as s:
        # Names that are no text cannot come from the page.
        c = s.client(); c.call("select", 1)
        for i in range(1300): c.call("vadd", "bytes", "values", 1, 1, b"\xff%d" % i if i % 2 else b"t%d" % i)
        browse(s, "", "tables")


if __name__ == "__main__":
    main(globals())
