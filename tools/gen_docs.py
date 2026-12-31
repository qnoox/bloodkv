#!/usr/bin/env python3
"""Writes docs/commands.md from the two tables the server is built from: gen_table.py and words.txt."""
import os, re

here = os.path.dirname(os.path.abspath(__file__))
rows = open(os.path.join(here, "gen_table.py")).read().split('T = """')[1].split('"""')[0].strip().splitlines()
words = {}
for l in open(os.path.join(here, "words.txt")):
    if l.startswith("#") or not l.strip(): continue
    p = l.rstrip("\n").split(" | ")
    words[p[0].strip()] = (" | ".join(p[1:-1]).strip(), p[-1].strip())

OURS = set("qpush qpop qack qnack qextend qretry qinfo qlist lock unlock renew lockinfo throttle fetch fill history asof revert sql tdigest._read_add ts._with table._make table._change".split())
TITLES = [("string", "Strings"), ("bitmap", "Bitmaps"), ("hash", "Hashes"), ("list", "Lists"), ("set", "Sets"), ("sorted-set", "Sorted sets"), ("stream", "Streams"), ("json", "JSON documents"),
          ("vector", "Vectors"), ("geo", "Places on a map"), ("hyperloglog", "Counting without keeping"), ("bloom", "Bloom filters"), ("cuckoo", "Cuckoo filters"), ("cms", "How often, about"), ("topk", "The most frequent"), ("tdigest", "Quantiles and ranks"), ("timeseries", "Time series"), ("search", "Search"), ("queue", "Job queues"), ("primitive", "Locks, limits and caches"), ("history", "The past"), ("sql", "Questions in SQL"), ("generic", "Keys"),
          ("pubsub", "Messages"), ("transactions", "Transactions"), ("scripting", "Scripts"), ("connection", "Connections"), ("server", "The server"), ("cluster", "Cluster")]
groups, inner = {}, []
for l in rows:
    f = l.split()
    if len(f) < 7: continue
    if "l" in f[2]: inner.append(f[0]); continue
    groups.setdefault(f[6], []).append(f[0])
left = [g for g in groups if g not in dict(TITLES)]
assert not left, left

out = ["# Commands", "", "Made by `tools/gen_docs.py` from the tables the server itself is built from. `COMMAND DOCS name` says the same, and so do the hints in `bloodkv cli` and the dashboard.", "",
       f"{sum(map(len, groups.values()))} commands. A drop 🩸 marks those that neither Redis nor Valkey has.", ""]
# How the log says it. People meet these in HISTORY and MONITOR.
groups["log"] = inner
for g, title in TITLES + [("log", "Only in the log")]:
    if g not in groups: continue
    out += [f"## {title}", ""]
    if g == "log": out += ["What some commands become in the log, and what `bloodkv sql` tells the server about tables. `HISTORY` and `MONITOR` may show them. `COMMAND LIST` leaves them out: for each of them there is one that people use.", ""]
    out += ["| Command | What it does |", "|---|---|"]
    for c in groups[g]:
        syntax, about = words.get(c, ("", ""))
        s = f"**{c.upper()}** {syntax}".strip()
        for a, b in (("|", "\\|"), ("<", "&lt;"), (">", "&gt;"), ("*", "&#42;")): syntax = syntax.replace(a, b)
        about = re.sub(r"[<>|]", lambda m: {"<": "&lt;", ">": "&gt;", "|": "\\|"}[m[0]], about)
        out.append(f"| **{c.upper()}** {syntax}{' 🩸' if c in OURS else ''} | {about} |".replace("  ", " "))
    out.append("")
open(os.path.join(here, "../docs/commands.md"), "w").write("\n".join(out))
