#!/usr/bin/env python3
"""Measures BloodKV against other servers with redis-benchmark, one after another on this machine.

    tools/compare.py build/bloodkv redis-server /path/to/valkey-server [--json out.json] [--draw docs/images/speed] [--table docs/speed.md]
    tools/compare.py --from out.json --draw docs/images/speed --table docs/speed.md

All of them keep a log that is synced every second. Every number is the median of three runs. --draw writes a chart
for light pages and one for dark ones; --table puts the numbers between the marks in a Markdown file.
"""
import json, os, re, shutil, socket, statistics, subprocess, sys, tempfile, time

TESTS = {
    "GET": "get key:__rand_int__",
    "SET": "set key:__rand_int__ xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "INCR": "incr counter:__rand_int__",
    "HSET": "hset hash:__rand_int__ field xxxxxxxxxxxxxxxx",
    "LPUSH": "lpush list:__rand_int__ xxxxxxxxxxxxxxxx",
    "ZADD": "zadd zset:__rand_int__ __rand_int__ xxxxxxxxxxxxxxxx",
    "MGET of 10": "mget " + " ".join(["key:__rand_int__"] * 10),
    "MSET of 10": "mset " + " ".join(["key:__rand_int__ xxxxxxxxxxxxxxxx"] * 10),
    "EVAL": ["eval", "return redis.call('incr', KEYS[1])", "1", "counter:__rand_int__"],
}
SHAPES = {"one at a time": 1, "32 at a time": 32}
SECONDS = 4


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def name_of(binary, threads):
    out = subprocess.run([binary, "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\w+).*?v?=?\s*(\d+\.\d+\.\d+)", out)
    who = {"redis": "Redis", "valkey": "Valkey", "bloodkv": "BloodKV"}[m[1].lower()]
    return f"{who} {m[2]}" + (f", {threads} I/O threads" if threads else "")


def start(binary, threads):
    port, d = free_port(), tempfile.mkdtemp(prefix="compare-")
    args = [binary, "--port", str(port), "--dir", d, "--appendonly", "yes", "--appendfsync", "everysec", "--save", ""]
    if threads: args += ["--io-threads", str(threads)]
    p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        try: socket.create_connection(("127.0.0.1", port), 1).close(); break
        except OSError: time.sleep(0.02)
    return p, port, d


def bench(port, command, pipeline, n):
    words = command if isinstance(command, list) else command.split()
    r = subprocess.run(["redis-benchmark", "-p", str(port), "-c", "64", "--threads", "2", "-r", "100000", "-n", str(n), "-P", str(pipeline), "--csv", *words], capture_output=True, text=True, timeout=110)
    row = r.stdout.strip().splitlines()[-1]
    f = re.findall(r'"([^"]*)"', row)
    return float(f[-7]), float(f[-4])  # requests per second, median latency in ms


def short(n): return f"{n / 1e6:.2f} M" if n >= 1e6 else f"{n / 1e3:.0f} k"


def draw(result, path, look):
    ink, soft, line, colors = look
    names = list(next(iter(next(iter(result.values())).values())))
    left, wide, gap, top, row, bar = 86, 270, 104, 78, 36, 8
    tests = list(next(iter(result.values())))
    w, h = left * 2 + wide * 2 + gap + 56, top + row * len(tests) + 34
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" font-family="system-ui, -apple-system, Segoe UI, Roboto, sans-serif" font-size="12" fill="{ink}">',
         f"<title>Requests per second: {', '.join(names)}</title>"]
    x = left
    for i, n in enumerate(names):
        o.append(f'<rect x="{x}" y="9" width="11" height="11" rx="2.5" fill="{colors[i]}"/><text x="{x + 17}" y="19">{n}</text>')
        x += 34 + 7 * len(n)
    for k, (shape, rows) in enumerate(result.items()):
        x0 = left + k * (wide + gap + 40)
        most = max(v[0] for r in rows.values() for v in r.values())
        step = next(s for s in (50e3, 100e3, 250e3, 500e3, 1e6, 2e6, 5e6) if most / s <= 4.2)
        scale = wide / (step * -(-most // step))
        o.append(f'<text x="{x0}" y="50" font-weight="600">64 clients, {shape}</text><text x="{x0}" y="66" fill="{soft}" font-size="11">requests per second</text>')
        t = 0
        while t * scale <= wide + 1:
            o.append(f'<line x1="{x0 + t * scale:.1f}" x2="{x0 + t * scale:.1f}" y1="{top - 2}" y2="{h - 28}" stroke="{line}"/><text x="{x0 + t * scale:.1f}" y="{h - 12}" fill="{soft}" font-size="11" text-anchor="middle">{"0" if t == 0 else short(t).replace(".00", "").replace(".50", ".5")}</text>')
            t += step
        for j, test in enumerate(tests):
            y = top + j * row + 3
            o.append(f'<text x="{x0 - 10}" y="{y + 18}" text-anchor="end">{test}</text>')
            for i, n in enumerate(names):
                v = rows[test][n][0]; b = max(v * scale, 4); yy = y + i * (bar + 2)
                o.append(f'<path d="M{x0} {yy}h{b - 3:.1f}a3 3 0 0 1 3 3v{bar - 6}a3 3 0 0 1 -3 3H{x0}Z" fill="{colors[i]}"><title>{test}, {n}: {v:,} per second</title></path>')
                if i == 0: o.append(f'<text x="{x0 + b + 6:.1f}" y="{yy + 8}" font-size="11" font-weight="600">{short(v)}</text>')
    open(path, "w").write("\n".join(o) + "\n</svg>\n")


def table(result, path):
    names = list(next(iter(next(iter(result.values())).values())))
    o = []
    for shape, rows in result.items():
        o += ["", f"**{shape.capitalize()}**", "", "| | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
        for test, r in rows.items(): o.append(f"| {test} | " + " | ".join(f"{r[n][0]:,}/s, {r[n][1]:.2f} ms" for n in names) + " |")
    t = open(path).read()
    a, b = "<!-- numbers -->", "<!-- end of numbers -->"
    open(path, "w").write(t[:t.index(a) + len(a)] + "\n".join(o) + "\n\n" + t[t.index(b):])


def show(result, where, into):
    if where:
        draw(result, where + "-light.svg", ("#1d1617", "#6b5f61", "#e6dedd", ["#d1293d", "#7f7476", "#c4b9bb"]))
        draw(result, where + "-dark.svg", ("#f3ecec", "#a99c9e", "#3a2f31", ["#e5484d", "#b0a5a7", "#6b5d5f"]))
    if into: table(result, into)


def main():
    args, where, into, out = [], None, None, None
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--draw": where = next(it)
        elif a == "--table": into = next(it)
        elif a == "--json": out = next(it)
        elif a == "--from": return show(json.load(open(next(it))), *[sys.argv[sys.argv.index(x) + 1] if x in sys.argv else None for x in ("--draw", "--table")])
        else: args.append(a)
    servers = []
    for a in args:
        binary, _, t = a.partition("+")
        servers.append((name_of(binary, t), shutil.which(binary) or binary, t))
    only = os.environ.get("ONLY", "").split(",") if os.environ.get("ONLY") else None
    result = {}
    for shape, pipeline in SHAPES.items():
        for test, command in TESTS.items():
            if only and test not in only: continue
            runs = {s[0]: [] for s in servers}
            for _ in range(int(os.environ.get("RUNS", 3))):
                for name, binary, t in servers:  # taking turns, so that a slow minute hits everybody
                    p, port, d = start(binary, t)
                    try:
                        n = 50_000 * pipeline  # to warm up and to see how many fit into the time
                        n = int(bench(port, command, pipeline, n)[0] * SECONDS)
                        runs[name].append(bench(port, command, pipeline, n))
                    finally:
                        p.kill(); p.wait(); shutil.rmtree(d, ignore_errors=True)
            for name, r in runs.items(): result.setdefault(shape, {}).setdefault(test, {})[name] = [round(statistics.median(x[0] for x in r)), round(statistics.median(x[1] for x in r), 3)]
            print(f"{shape:14} {test:11}", "  ".join(f"{k}: {v[0]:>9,}/s {v[1]:.2f} ms" for k, v in result[shape][test].items()), flush=True)
    if out: json.dump(result, open(out, "w"), indent=1)
    show(result, where, into)


if __name__ == "__main__": main()
