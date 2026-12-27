#!/usr/bin/env python3
"""The programs in examples/ do what they say."""
import json, os, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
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


def test_chat():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode: return print("left out: no node with Playwright")
    with Server("--http-origins", "null") as s:
        js = """
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(), at = 'file://' + process.argv[1] + '?server=http://127.0.0.1:' + process.argv[2];
  try {
    const [x, y] = [await b.newPage(), await b.newPage()];
    await x.goto(at); await y.goto(at); await x.waitForTimeout(300);
    await x.fill('#text', 'hello <b>there</b>'); await x.press('#text', 'Enter');
    for (const p of [x, y]) await p.locator('#log li', { hasText: 'ann hello <b>there</b>' }).waitFor({ timeout: 5000 });
    const z = await b.newPage(); await z.goto(at); await z.locator('#log li').waitFor({ timeout: 5000 });
  } finally { await b.close(); }
})().catch((e) => { console.error(e); process.exit(1); });"""
        r = subprocess.run(["node", "-e", js, os.path.abspath(EXAMPLES + "/chat.html"), str(s.port)], cwd=HERE, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-1500:]


if __name__ == "__main__":
    main(globals())
