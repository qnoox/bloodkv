#!/usr/bin/env python3
"""`bloodkv open`: a file in the browser. The browser is one of ours that writes down what it was given, and a real one where there is."""
import base64, json, os, re, shutil, signal, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

from rig import BIN, main

HERE = os.path.dirname(os.path.abspath(__file__))


class Opened:
    """A `bloodkv open` in a folder of its own, with a file next to it."""
    def __init__(self, *args, browser=True):
        self.d = tempfile.mkdtemp(prefix="bloodkv-open-", dir=os.environ.get("TMPDIR"))
        os.makedirs(self.d + "/bin"); os.makedirs(self.d + "/data")
        with open(self.d + "/data/it's 100%.csv", "w") as f: f.write("land,n\nde,1\nfr,2\n")
        with open(self.d + "/data/notes.sql", "w") as f: f.write("-- %% [markdown]\n-- # Größe & Co\n\n-- %%\nSELECT 6 * 7 AS answer\n")
        with open(self.d + "/secret.txt", "w") as f: f.write("n\n1\n")
        if browser:
            opener = self.d + "/bin/" + ("open" if sys.platform == "darwin" else "xdg-open")
            with open(opener, "w") as f: f.write('#!/bin/sh\nprintf %%s "$1" > "%s/seen.new"; mv "%s/seen.new" "%s/seen"\n' % (self.d, self.d, self.d))
            os.chmod(opener, 0o755)
        for x in ("sh", "uname", "mv"): os.symlink(shutil.which(x), self.d + "/bin/" + x)
        self.before = set(os.listdir(self.d))
        self.p = subprocess.Popen([BIN, "open", *args], cwd=self.d, env={**os.environ, "PATH": self.d + "/bin"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.said, self.link = [], None
        for line in self.p.stdout:
            self.said.append(line)
            if line.startswith("Open "): self.link = line[5:].strip(); break
        assert self.link, "".join(self.said)
        self.base, _, h = self.link.partition("#")
        self.has = {k: v[0] for k, v in urllib.parse.parse_qs(h).items()}

    def ask(self, query, key=None):
        r = urllib.request.Request(self.base + "sql", data=json.dumps({"query": query}).encode(), headers={"Authorization": "Basic " + base64.b64encode(("default:" + (self.has["key"] if key is None else key)).encode()).decode()})
        try: return json.load(urllib.request.urlopen(r, timeout=10))
        except urllib.error.HTTPError as e: return e.code

    def seen(self):
        for _ in range(100):
            if os.path.exists(self.d + "/seen"): return open(self.d + "/seen").read()
            time.sleep(0.05)

    def __enter__(self): return self

    def __exit__(self, *_):
        self.p.send_signal(signal.SIGINT)
        try: rest = self.p.communicate(timeout=20)[0]
        finally:
            if self.p.poll() is None: self.p.kill()
        left = set(os.listdir(self.d)) - self.before - {"seen"}
        assert not left, "left behind: %s\n%s" % (left, rest)
        shutil.rmtree(self.d, ignore_errors=True)


def test_a_file():
    with Opened("data/it's 100%.csv") as o:
        assert o.has["file"] == "it's 100%.csv", o.link
        assert re.fullmatch("[0-9a-f]{32}", o.has["key"]), o.link
        assert o.base.startswith("http://127.0.0.1:"), o.link
        assert o.seen() == o.link, o.seen()
        r = o.ask("SELECT * FROM 'it''s 100%.csv'")
        assert r["result"]["rows"] == [["de", 1], ["fr", 2]], r
        assert o.ask("SELECT 1", key="wrong") == 401
        # Nothing outside of its folder.
        assert "error" in str(o.ask("SELECT * FROM '../secret.txt'")).lower() or o.ask("SELECT * FROM '../secret.txt'") == 400


def test_a_folder_is_the_one_we_are_in():
    with Opened(browser=False) as o:
        assert set(o.has) == {"key"}, o.link
        r = o.ask("SELECT count(*) FROM 'data/*.csv'")
        assert r["result"]["rows"] == [[2]], r
    assert not o.p.returncode, o.p.returncode


def test_a_notebook():
    with Opened("data/notes.sql", "--no-browser") as o:
        assert o.has["as"] == "notes" and "Größe & Co" in o.has["ask"] and "%%" in o.has["ask"], o.link
        time.sleep(0.3); assert not os.path.exists(o.d + "/seen")


def test_what_is_not_there():
    r = subprocess.run([BIN, "open", "nothing.csv"], capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "there is no nothing.csv" in r.stderr, r


def test_in_a_real_browser():
    if not shutil.which("node") or subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode:
        print("left out: no node with Playwright")
        return
    with Opened("data/it's 100%.csv", "--no-browser") as o, Opened("data/notes.sql", "--no-browser") as n:
        r = subprocess.run(["node", "-e", """
const { chromium } = require("playwright"), [file, note] = process.argv.slice(1), want = (x, y) => { if (JSON.stringify(x) !== JSON.stringify(y)) throw new Error(JSON.stringify(x) + " is not " + JSON.stringify(y)); };
(async () => {
  const b = await chromium.launch(), c = await b.newContext(), p = await c.newPage(); p.setDefaultTimeout(8000);
  await p.goto(file); await p.locator("#b-state", { hasText: "2 rows" }).waitFor();
  want((await p.locator(".sheet .line").first().innerText()).split("\\n").slice(1), ["de", "1"]); want(new URL(p.url()).hash, "#sql");
  await p.evaluate(() => { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.copied = t; } } }); });
  await p.selectOption("#b-copy", "link"); await p.locator("#b-state", { hasText: "copied" }).waitFor(); const link = await p.evaluate(() => window.copied); want(/#sql=[\\w-]+$/.test(link), true);
  const text = await p.inputValue("#b-text"); await p.evaluate(() => localStorage.clear()); await p.goto("about:blank"); await p.goto(link); await p.waitForFunction((t) => document.querySelector("#b-text").value === t, text);
  want(await p.locator(".sheet").count(), 0);                                   // shown, but not asked
  const q = await c.newPage(); await q.goto(note); await q.locator("#b-note h1", { hasText: "Größe & Co" }).waitFor(); await q.click("#note-all"); await q.locator("#b-note .figure", { hasText: "42" }).waitFor();
  await b.close();
})().catch((e) => { console.error(e.message); process.exit(1); });""", o.link, n.link], cwd=HERE, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]


if __name__ == "__main__":
    main(globals())
