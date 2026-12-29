#!/usr/bin/env python3
"""The programs in examples/ do what they say."""
import json, os, random, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
import rig
from rig import Server, eq, free_port, main, until

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLES = os.path.join(HERE, "../../examples")


def test_api():
    if not shutil.which("node"): return print("left out: no node")
    with Server() as s:
        port = free_port()
        p = subprocess.Popen(["node", EXAMPLES + "/api.mjs"], env=dict(os.environ, BLOODKV="http://127.0.0.1:%d" % s.port, PORT=str(port)), stdout=subprocess.PIPE, text=True)
        try:
            p.stdout.readline()

            def get(out):
                try: out.append((200, urllib.request.urlopen("http://127.0.0.1:%d/report" % port, timeout=10).read()))
                except urllib.error.HTTPError as e: out.append((e.code, e.read()))
            got = []; ts = [threading.Thread(target=get, args=(got,)) for _ in range(15)]
            [t.start() for t in ts]; [t.join() for t in ts]
            eq(len(set(got)), 1); eq(json.loads(got[0][1])["visits"], 1)  # computed once for all of them
            for _ in range(8): get(got)
            eq(got[-1][0], 429)
        finally: p.kill(); p.wait(); p.stdout.close()


def test_worker():
    try: import redis  # noqa: F401
    except ImportError: return print("left out: no redis-py")
    with Server() as s:
        env = dict(os.environ, BLOODKV_URL="redis://127.0.0.1:%d" % s.port)
        for _ in range(2): subprocess.run([sys.executable, EXAMPLES + "/worker.py", "add", "6"], env=env, check=True, capture_output=True)
        ps = [subprocess.Popen([sys.executable, EXAMPLES + "/worker.py"], env=env, stdout=subprocess.PIPE, text=True) for _ in range(3)]
        out = "".join(p.communicate(timeout=60)[0] for p in ps)
        dead = int(re.search(r"(\d+) gave up", out)[1])
        sent = re.findall(r"sent to (\S+)", out)
        eq(len(sent), len(set(sent))); eq(len(sent) + dead, 6)


def test_deploy():
    with Server() as s:
        env = dict(os.environ, BLOODKV_CLI="%s cli -p %d" % (rig.BIN, s.port), WAIT="8000")
        step = 'echo "begin $DEPLOY_TOKEN"; sleep 0.3; echo "end $DEPLOY_TOKEN"'
        ps = [subprocess.Popen([EXAMPLES + "/deploy.sh", "bash", "-c", "(%s) >> %s/deploys" % (step, s.dir)], env=env) for _ in range(4)]
        eq([p.wait(20) for p in ps], [0] * 4)
        got = [l.split() for l in open(s.dir + "/deploys")]
        eq([w for w, _ in got], ["begin", "end"] * 4)  # never two at a time
        tokens = [int(t) for _, t in got]
        eq(tokens, sorted(tokens)); eq(len(set(tokens)), 4)
        eq(s.client().call("exists", "lock:deploy"), 0)
        s.client().call("lock", "lock:deploy", "somebody", 60000)
        eq(subprocess.run([EXAMPLES + "/deploy.sh", "true"], env=dict(env, WAIT="100"), capture_output=True).returncode, 75)


def in_browser(js, *args):
    """Runs JavaScript with two people's pages, `x` and `y`, both on the first of the arguments."""
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode: return print("left out: no node with Playwright")
    whole = """
const { chromium } = require('playwright'), assert = require('assert');
(async () => {
  const b = await chromium.launch(), at = process.argv[1], there = { timeout: 5000 };
  try {
    const [x, y] = [await (await b.newContext()).newPage(), await (await b.newContext()).newPage()];
    await x.goto(at); await y.goto(at); await x.waitForTimeout(300);
    %s
  } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exit(1); });""" % js
    r = subprocess.run(["node", "-e", whole, *args], cwd=HERE, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]


def test_chat():
    with Server("--http-origins", "null") as s:
        in_browser("""
    await x.fill('#text', 'hello <b>there</b>'); await x.press('#text', 'Enter');
    for (const p of [x, y]) await p.locator('#log li', { hasText: 'ann hello <b>there</b>' }).waitFor(there);
    const z = await b.newPage(); await z.goto(at); await z.locator('#log li').waitFor(there);""", "file://%s/chat.html?server=http://127.0.0.1:%d" % (os.path.abspath(EXAMPLES), s.port))


def test_board():
    with Server("--http-origins", "null") as s:
        in_browser("""
    const card = (p, column, text) => p.locator(`section:nth-child(${column}) article`, { hasText: text }).waitFor(there);
    await x.fill('#new input', 'one'); await x.press('#new input', 'Enter'); await card(y, 1, 'one');
    await y.fill('#new input', '<i>two'); await y.press('#new input', 'Enter'); await card(x, 1, '<i>two');
    await y.click('[aria-label="To Doing: one"]'); await card(x, 2, 'one');
    await x.click('[aria-label="Remove: one"]'); for (const p of [x, y]) await p.waitForFunction(() => document.querySelectorAll('article').length === 1);
    // Back to before the last two changes, in one window only
    await x.fill('#time', String(+(await x.getAttribute('#time', 'max')) - 3)); await card(x, 1, 'one'); assert.equal(await y.locator('article').count(), 1);
    await x.click('#back'); for (const p of [x, y]) { await card(p, 1, 'one'); await card(p, 1, '<i>two'); }
    assert.equal(await x.inputValue('#when').catch(() => x.locator('#when').textContent()), 'now');""", "file://%s/board.html?server=http://127.0.0.1:%d" % (os.path.abspath(EXAMPLES), s.port))


def with_env(s): return dict(os.environ, BLOODKV="http://127.0.0.1:%d" % s.port, BLOODKV_ADDR="127.0.0.1:%d" % s.port)


def said(s, *command, **more):
    r = subprocess.run(command, env=with_env(s), capture_output=True, text=True, timeout=100, **more)
    assert r.returncode == 0, r.stdout[-1000:] + r.stderr[-1000:]
    return r.stdout


def test_seats():
    if not shutil.which("php"): return print("left out: no php")
    with Server() as s:
        port, c = free_port(), s.client()
        p = subprocess.Popen(["php", "-S", "127.0.0.1:%d" % port, EXAMPLES + "/seats.php"], env=with_env(s), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            until(lambda: not subprocess.run(["curl", "-sf", "-o", "/dev/null", "http://127.0.0.1:%d/" % port]).returncode)
            in_browser("""
    const seat = (p, s, how) => p.locator(`button[value=${s}][title="${how}"]`).waitFor(there), press = (p, s) => p.click(`button[value=${s}]`);
    await press(x, 'B4'); await seat(x, 'B4', 'yours for now'); await press(y, 'B4'); await seat(y, 'B4', 'somebody is thinking about it');
    await press(x, 'B5'); await seat(x, 'B5', 'yours for now'); await press(x, 'B5'); await seat(x, 'B5', 'free'); await press(y, 'B5'); await seat(y, 'B5', 'yours for now');
    await x.click('.pay'); await seat(x, 'B4', 'yours'); await seat(x, 'B5', 'somebody is thinking about it'); await y.reload(); await seat(y, 'B4', 'sold');""", "http://127.0.0.1:%d/" % port)
            if c.call("dbsize"): eq([c.call("ttl", "seat:B4"), c.call("ttl", "seat:B5") > 100], [-1, True])
        finally: p.kill(); p.wait()


def test_leaderboard():
    if not shutil.which("go"): return print("left out: no go")
    with Server() as s:
        got = said(s, "go", "run", EXAMPLES + "/leaderboard.go", "-for", "3s", "-ago", "1500ms").splitlines()
        eq(got[0].split()[:2], ["player", "score"]); eq(len(got), 9)
        scores = [int(l.split()[2]) for l in got[1:]]
        eq(scores, sorted(scores, reverse=True)); assert not any("new" in l for l in got), got


def test_search():
    with Server() as s:
        assert "Chocolate cake" in said(s, "python3", EXAMPLES + "/search.py", "choclate cake").splitlines()[0]
        got = said(s, "python3", EXAMPLES + "/search.py", "spicy noodles", "--under", "20")
        assert "peanut noodles" in got.splitlines()[0] and "chili" not in got, got


def test_orders():
    if not shutil.which("rustc"): return print("left out: no rustc")
    with Server() as s:
        subprocess.run(["rustc", "--edition", "2021", "-D", "warnings", "-o", s.dir + "/orders", EXAMPLES + "/orders.rs"], check=True)
        for _ in range(2):
            got = said(s, s.dir + "/orders").splitlines()
            eq(got[-1], "9 orders, 9 made"); eq(sum("is gone" in l for l in got), 1); eq(sum("had left lying" in l for l in got), 1)


def test_flags():
    if not shutil.which("ruby"): return print("left out: no ruby")
    with Server() as s:
        watch = subprocess.Popen(["ruby", EXAMPLES + "/flags.rb", "watch", "ann"], env=with_env(s), stdout=subprocess.PIPE, text=True)
        try:
            watch.stdout.readline()
            for percent, how in ((100, "on"), (0, "off")):
                said(s, "ruby", EXAMPLES + "/flags.rb", "set", "dark-mode", str(percent))
                assert "dark-mode: " + how in watch.stdout.readline()
        finally: watch.kill(); watch.wait(); watch.stdout.close()


def test_visitors():
    if not shutil.which("java"): return print("left out: no java")
    with Server() as s:
        port = free_port()
        p = subprocess.Popen(["java", EXAMPLES + "/Visitors.java"], env=dict(with_env(s), PORT=str(port)), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            p.stdout.readline(); ask = lambda x: urllib.request.urlopen("http://127.0.0.1:%d/%s" % (port, x), timeout=20).read()
            for who in ("ann", "bo%20b", "ann"): eq(ask("?" + who), b"Hello!\n")
            eq(ask("numbers").split(), b"now 2, today 2, this week 2".split())
        finally: p.kill(); p.wait(); p.stdout.close()


def test_agent():
    with Server() as s:
        got = said(s, "python3", EXAMPLES + "/agent.py")
        assert got.rstrip().endswith("Ann is allergic to nuts and likes window seats."), got


def test_failover():
    got = subprocess.run([EXAMPLES + "/failover.sh", rig.BIN], env=dict(os.environ, BASEPORT=str(random.randrange(12000, 30000, 10))), capture_output=True, text=True, timeout=100)
    assert got.returncode == 0 and "writing goes on" in got.stdout and "what it missed" in got.stdout, got


def test_moving():
    if not (shutil.which("valkey-server") or shutil.which("redis-server")): return print("left out: neither valkey-server nor redis-server found")
    got = subprocess.run([EXAMPLES + "/moving.sh", rig.BIN], env=dict(os.environ, BASEPORT=str(random.randrange(12000, 30000, 10))), capture_output=True, text=True, timeout=100)
    assert got.returncode == 0 and "writing goes on" in got.stdout and "Left out: 0" in got.stdout, got


if __name__ == "__main__":
    main(globals())
