#!/usr/bin/env python3
"""Makes the pictures in docs/images by running the real thing: python3 tools/pictures.py [name ...]

Those of a terminal need whatever the example needs, those of a browser Node with Playwright, the moving one ffmpeg."""
import json, math, os, random, re, shutil, subprocess, sys, tempfile, threading, time
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs/images")
sys.path[:0] = [os.path.join(ROOT, "tests/behave"), os.path.join(ROOT, "tests")]
os.chdir(ROOT)
wanted, sys.argv[1:] = sys.argv[1:], ["build/bloodkv"]
from rig import Server, free_port  # noqa: E402

RED, PALE, DIM, CYAN = "#e5484d", "#f3ecec", "#8d7f82", "#6fc3df"
WIDE, HIGH, LEFT, TOP = 8.43, 21, 24, 66


def text(x, y, s, fill, more=""):
    return f'<text x="{x:.1f}" y="{y}" textLength="{len(s) * WIDE:.1f}" lengthAdjust="spacingAndGlyphs" fill="{fill}" xml:space="preserve"{more}>{escape(s)}</text>'


def terminal(name, title, says, rows, colors=(), columns=96):
    """A film of a terminal, which plays once, so that whoever scrolls down later sees the end. Each row is (seconds after the one before, what was typed or None, what was printed or None)."""
    now, body, css = 0.6, [], []

    def appears(at, inside):
        n = len(css)
        css.append((n, at))
        body.append(f'<g class="a{n}">{inside}</g>')
    for i, (pause, typed, printed) in enumerate(rows):
        now += pause; y = TOP + i * HIGH
        if typed is not None:
            appears(now, text(LEFT, y, "$", RED))
            for word in re.finditer(r"\S+\s*", typed):
                now += 0.09
                appears(now, text(LEFT + (2 + word.start()) * WIDE, y, word[0].rstrip(), "#ffffff", ' font-weight="600"'))
            now += 0.35
        elif printed:
            spans, at = [], 0
            for m in re.finditer("|".join(f"(?P<c{j}>{r})" for j, (r, _) in enumerate(colors)) or "$^", printed):
                if printed[at:m.start()].strip(): spans.append((at, printed[at:m.start()], PALE))
                spans.append((m.start(), m[0], colors[int(m.lastgroup[1:])][1])); at = m.end()
            if printed[at:].strip(): spans.append((at, printed[at:], PALE))
            inside = ""
            for x, s, fill in spans:
                x += len(s) - len(s.lstrip()); inside += text(LEFT + x * WIDE, y, s.strip(), fill)
            appears(now, inside)
    whole = now + 5
    style = "".join(f"@keyframes a{n}{{0%,{t / whole * 100:.2f}%{{opacity:0}}{t / whole * 100 + .03:.2f}%,100%{{opacity:1}}}}.a{n}{{animation:a{n} {whole:.1f}s linear}}" for n, t in css)
    w, h = round(2 * LEFT + columns * WIDE), TOP + (len(rows) - 1) * HIGH + 24
    body = "\n".join(body)
    with open(os.path.join(OUT, name + ".svg"), "w") as f:
        f.write(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, DejaVu Sans Mono, monospace" font-size="14">
<title>{escape(says)}</title>
<style>{style}@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>
<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="10" fill="#171012" stroke="#3a2a2d"/>
<circle cx="22" cy="21" r="5.500" fill="{RED}"/><circle cx="41" cy="21" r="5.500" fill="#4a383b"/><circle cx="60" cy="21" r="5.500" fill="#4a383b"/>
<text x="{w / 2:.0f}" y="25" text-anchor="middle" fill="{DIM}" font-size="12">{escape(title)}</text>
{body}
</svg>
''')


def record(shown, command, env=None, longest=1.0, keep=lambda line: True):
    """Runs a command and notes when it printed what. Nobody wants to watch a long pause, so none is longer than `longest`."""
    rows, last = [(0.4, shown, None)], time.time()
    p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, **(env or {})}, bufsize=1)
    for line in p.stdout:
        now = time.time()
        if keep(line): rows.append((min(now - last, longest), None, line.rstrip("\n"))); last = now
    if p.wait(): sys.exit(f"{shown} ended with {p.returncode}")
    return rows


def at(s): return {"BLOODKV": f"http://127.0.0.1:{s.port}", "BLOODKV_ADDR": f"127.0.0.1:{s.port}", "PYTHONUNBUFFERED": "1"}


# ---- terminals ----

def failover():
    base = free_port()
    rows = record("examples/failover.sh", ["bash", "examples/failover.sh"], {"BASEPORT": str(min(base, 60000))}, longest=1.6)
    terminal("failover", "examples/failover.sh", "A server is killed while somebody writes. A replica takes over by itself, and nothing that was confirmed is lost.", rows,
             [(r"^\d\d:\d\d:\d\d\.\d+", DIM), (r"kill -9|writing fails", RED), (r"\b\d+ ms\b|\b\d{3,}\b", CYAN)], 100)


def moving():
    rows = record("examples/moving.sh", ["bash", "examples/moving.sh"], {"BASEPORT": str(min(free_port(), 60000))}, longest=1.6)
    terminal("moving", "examples/moving.sh", "From Redis to BloodKV while somebody writes. Nothing that was confirmed is lost.", rows,
             [(r"^\d\d:\d\d:\d\d\.\d+", DIM), (r"BloodKV", RED), (r"\b\d+ ms\b|\b\d{3,}\b", CYAN)], 100)


def leaderboard():
    with Server() as s:
        subprocess.run(["go", "build", "-o", s.dir + "-board", "examples/leaderboard.go"], check=True)
        try: rows = record("go run examples/leaderboard.go", [s.dir + "-board"], at(s), longest=1.2)
        finally: os.remove(s.dir + "-board")
    terminal("leaderboard", "examples/leaderboard.go", "A leaderboard that knows who has been climbing.", rows, [(r"^ +player.*", DIM), (r"▲ \d+", "#7ac77a"), (r"▼ \d+", RED), (r"\b\d+\b", CYAN)], 58)


def search():
    with Server() as s:
        rows = []
        for words in (['"choclate cake"'], ['"spicy noodles"', "--under 20"]):
            rows += record(" ".join(["python3 examples/search.py", *words]), ["python3", "examples/search.py", *" ".join(words).replace('" --', '"|--').replace('"', "").replace("--under ", "--under|").split("|")], at(s))
            rows.append((0.8, None, ""))
    terminal("search", "examples/search.py", "A search finds a chocolate cake in spite of a typing error, and noodles that take less than 20 minutes.", rows[:-1], [("█+", RED), (r"\d+ minutes", CYAN)], 70)


def orders():
    with Server() as s:
        subprocess.run(["rustc", "--edition", "2021", "-O", "-o", s.dir + "-orders", "examples/orders.rs"], check=True)
        try: rows = record("build/orders", [s.dir + "-orders"], at(s))
        finally: os.remove(s.dir + "-orders")
    terminal("orders", "examples/orders.rs", "Three workers share nine orders. One dies with an order in its hands, and another finishes it.", rows, [(r"drops the \w+ and is gone", RED), (r"which somebody had left lying", CYAN), (r"^\w+", DIM)], 62)


def agent():
    with Server() as s: rows = record("python3 examples/agent.py", ["python3", "examples/agent.py"], at(s), longest=1.3)
    rows = [(p, t, o if o is None or len(o) <= 104 else o[:103] + "…") for p, t, o in rows]
    terminal("agent", "examples/agent.py", "An agent writes a note, spoils it, looks at its history and brings the first version back.", rows, [(r"^→ \w+", RED), (r"\{.*\}$", CYAN), (r"^connected to|with the tools", DIM)], 106)


# ---- browsers ----

def browser(js, *args):
    """Runs a piece of JavaScript with `b`, a browser, and `see`, which opens a page."""
    found = dict(os.environ, NODE_PATH=os.environ.get("NODE_PATH") or subprocess.run(["npm", "root", "--global"], capture_output=True, text=True).stdout.strip())
    whole = """const { chromium } = require('playwright'), rest = (ms) => new Promise((y) => setTimeout(y, ms));
(async () => { const b = await chromium.launch(), a = process.argv.slice(1);
  const see = async (url, width, height, colorScheme, scale = 2) => { const p = await (await b.newContext({ viewport: { width, height }, colorScheme, deviceScaleFactor: scale })).newPage(); await p.goto(url); return p; };
  try { %s } finally { await b.close(); } })().catch((e) => { console.error(e); process.exit(1); });""" % js
    r = subprocess.run(["node", "-e", whole, *map(str, args)], env=found, timeout=300)
    if r.returncode: sys.exit("the browser failed")


def furnish(c):
    c.call("CLIENT", "SETNAME", "shop")
    c.call("JSON.SET", "user:1001", "$", '{"name":"Ada","plan":"free","visits":3}'); time.sleep(.3)
    c.call("JSON.SET", "user:1001", "$.plan", '"pro"'); time.sleep(.4)
    c.call("JSON.NUMINCRBY", "user:1001", "$.visits", 1); time.sleep(.2)
    c.call("JSON.SET", "user:1001", "$.email", '"ada@example.com"'); time.sleep(.3)
    c.call("JSON.SET", "user:1001", "$", '{"name":"oops"}')
    c.call("SET", "session:9f2c", "eyJ1c2VyIjoxMDAxfQ", "EX", 1800)
    c.call("SET", "greeting", "hello world"); c.call("SADD", "tags:post:7", "blood", "databases", "fast")
    c.call("HSET", "cart:1001", "sku:42", 2, "sku:77", 1, "sku:90", 12)
    c.call("ZADD", "scores", 310, "ann", 275, "bo", 190, "cy", 90, "dee")
    for who in ("ada", "bo", "cy"): c.call("QPUSH", "mail", json.dumps({"to": who}))
    for i in range(5): c.call("XADD", "events", "*", "type", "click", "page", "/p%d" % i)
    for v, w in (((1, 0, 0), "king"), ((.9, .1, 0), "queen")): c.call("VADD", "words", "VALUES", 3, *v, w)
    for i in range(12): c.call("SET", "page:%d" % i, "<html>" * i, "EX", 60 * (i + 1))


def dashboard():
    with Server() as s:
        furnish(s.client())
        going = True

        def shop():
            c, others, t0 = s.client(), [s.client() for _ in range(4)], time.time()
            while going:
                n = int(60 + 40 * math.sin((time.time() - t0) / 2.1) + random.random() * 25)
                c.many([random.choice([("get", "greeting"), ("incr", "visits"), ("hgetall", "cart:1001"), ("zincrby", "scores", 1, "ann"), ("zrange", "scores", 0, -1),
                                       ("set", "page:%d" % random.randrange(12), "<html>" * random.randrange(40), "ex", 600)]) for _ in range(n)])
                time.sleep(.02)
            del others
        t = threading.Thread(target=shop); t.start()
        try:
            browser("""
  const both = await Promise.all(["light", "dark"].map(async (scheme) => {
    const p = await see(a[0], 1280, 760, scheme);
    await p.click("nav >> text=Activity"); await rest(62000); await p.screenshot({ path: `${a[1]}/activity-${scheme}.png` });
    await p.click("nav >> text=Console"); await rest(500); const key = scheme === "light" ? "price" : "stock";
    for (const line of [`SET ${key} 10`, `SET ${key} 12`, `HISTORY ${key}`, `ASOF -3s GET ${key}`, `LOCK deploy:${key} ann 30000`, "ZRANGE scores 0 2 REV WITHSCORES"]) { await p.keyboard.type(line); await p.keyboard.press("Enter"); await rest(1100); }
    await p.keyboard.type("VS"); await rest(500); await p.screenshot({ path: `${a[1]}/console-${scheme}.png` });
    await p.click("nav >> text=Keys"); await p.click('[data-key="user:1001"]'); await rest(500);
    await p.click(".past li:nth-child(3) button"); await rest(500); await p.screenshot({ path: `${a[1]}/keys-${scheme}.png` });
  }));""", f"http://127.0.0.1:{s.port}", OUT)
        finally: going = False; t.join()


def sql():
    """Files and live keys in one question, as a chart."""
    dice = random.Random(7); plans = ("free", "pro", "team")
    with tempfile.TemporaryDirectory() as d, Server() as s:
        c = s.client()
        for i in range(400): c.call("HSET", f"user:{i}", "name", dice.choice(("Ada", "Bo", "Cy", "Dee", "Eli")), "plan", dice.choices(plans, (5, 3, 1))[0], "country", dice.choice(("DE", "FR", "SE", "US")))
        for i in range(30): c.call("ZADD", "scores", dice.randrange(500), f"user:{i}")
        for i in range(200): c.call("XADD", "clicks", "*", "page", f"/p{i % 9}", "user", dice.randrange(400))
        with open(d + "/sales.csv", "w") as f:
            f.write("id,day,customer,product,amount\n")
            for i in range(60000):
                day = min(363, int(364 * dice.random() ** .8))
                f.write(f"{i},{time.strftime('%Y-%m-%d', time.gmtime(1767225600 + day * 86400))},{dice.randrange(400)},{dice.choice(('tea', 'coffee', 'cups', 'filters'))},{dice.uniform(2, 60) * (1 + .3 * math.sin(day / 29)):.2f}\n")
        for q in ("COPY (SELECT * FROM 'sales.csv') TO 'sales.parquet'", "COPY (SELECT product, count(*) AS stock FROM 'sales.csv' GROUP BY ALL) TO 'stock.xlsx'"):
            subprocess.run([os.path.abspath("build/bloodkv"), "sql", q], cwd=d, check=True, stdout=subprocess.DEVNULL)
        browser("""for (const scheme of ["light", "dark"]) {
    const p = await see(a[0] + "/#sql", 1280, 760, scheme), q = `-- A file on this computer, and the keys of the server
SELECT date_trunc('month', s.day) AS month, u.plan, round(sum(s.amount)) AS sold
FROM 'sales.parquet' s
JOIN hashes('user:*') u ON u.key = 'user:' || s.customer
GROUP BY ALL
ORDER BY month;`;
    await p.setInputFiles("#b-file", [a[2] + "/sales.parquet", a[2] + "/stock.xlsx"]); await p.locator("#b-state", { hasText: "rows" }).waitFor(); await rest(800);
    await p.fill("#b-text", q); await p.press("#b-text", "Control+Enter"); await p.locator("#b-state", { hasText: "36 rows" }).waitFor();
    await p.click('#b-looks button[value="plot"]'); await rest(900); await p.mouse.move(1000, 560); await rest(400);
    await p.screenshot({ path: `${a[1]}/sql-${scheme}.png` }); }""", f"http://127.0.0.1:{s.port}", OUT, d)


def notebook():
    """Text, questions and charts in one plain .sql file."""
    with Server() as s:
        browser("""for (const scheme of ["light", "dark"]) {
    const p = await see(a[0] + "/#sql", 1280, 900, scheme);
    await p.setInputFiles("#b-file", a[2]); await p.getByRole("button", { name: "Run all" }).click();
    await p.locator(".cell", { hasText: "earned" }).last().locator("td").first().waitFor(); await rest(900);
    await p.screenshot({ path: `${a[1]}/notebook-${scheme}.png` }); }""", f"http://127.0.0.1:{s.port}", OUT, os.path.join(ROOT, "examples/coffee.sql"))


def seats():
    with Server() as s:
        port = free_port(); p = subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", "examples/seats.php"], env={**os.environ, **at(s)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(1); c = s.client()
            for seat in "B4 B5 C1 C2 C3 E6 E7 E8 F1".split(): c.call("SET", "seat:" + seat, "sold:x")
            for seat in "D2 D3 A9".split(): c.call("SET", "seat:" + seat, "y", "EX", 100)
            browser("""for (const scheme of ["light", "dark"]) {
    const p = await see(a[0], 600, 500, scheme); for (const x of scheme === "light" ? ["D5", "D6"] : ["C5", "C6"]) await p.click(`button[value=${x}]`);
    await p.screenshot({ path: `${a[1]}/seats-${scheme}.png` }); await p.click(".pay"); }""", f"http://127.0.0.1:{port}", OUT)
        finally: p.kill(); p.wait()


def chat():
    with Server("--http-origins", "null") as s:
        browser("""for (const scheme of ["light", "dark"]) {
    const url = `file://${a[1]}/examples/chat.html?server=${a[0]}`, p = await see(url, 600, 500, scheme), q = await see(url, 600, 500, scheme); await rest(400);
    if (scheme === "light") { await q.fill("#name", "bo");
      for (const [who, what] of [[p, "Is the new server up?"], [q, "Since this morning. I pulled the plug twice to see."], [p, "And?"], [q, "Nothing missing. This page has no backend, by the way."], [p, "None at all?"], [q, "Forty lines of HTML and a database."]]) { await who.fill("#text", what); await who.press("#text", "Enter"); await rest(250); } }
    await p.fill("#text", "I want one"); await rest(300); await p.screenshot({ path: `${a[2]}/chat-${scheme}.png` }); }""", f"http://127.0.0.1:{s.port}", ROOT, OUT)


def board():
    """Two windows next to each other, a pointer, and what it does."""
    if not shutil.which("ffmpeg"): sys.exit("the moving picture needs ffmpeg")
    for scheme in ("light", "dark"):
        with Server("--http-origins", "null") as s, tempfile.TemporaryDirectory() as d:
            c = s.client()
            for i, (column, words) in enumerate([(0, "Write the docs"), (0, "Order pizza"), (0, "Ask for help"), (1, "Test on ARM"), (2, "Pick a name")]): c.call("HSET", "board", "c%d" % i, str(column) + words); time.sleep(.05)
            page = os.path.join(d, "two.html")
            with open(page, "w") as f:
                f.write("""<meta charset=utf-8><style>:root{color-scheme:light dark}body{margin:0;display:flex;gap:14px;padding:14px;background:light-dark(#e6dcdb,#0c0809);height:calc(100vh - 28px)}
iframe{flex:1;border:0;border-radius:12px;box-shadow:0 2px 14px #0003}#hand{pointer-events:none;position:fixed;z-index:9;width:22px;height:22px;margin:-3px 0 0 -4px;transition:left .45s ease,top .45s ease;left:46%%;top:88%%}</style>
<iframe id=a src="file://%s/examples/board.html?server=%s"></iframe><iframe id=b src="file://%s/examples/board.html?server=%s"></iframe>
<svg id=hand viewBox="0 0 24 24"><path d="M4 2l16 11-7 1.500 4 7-3 1.500-4-7-5 5z" fill="#fff" stroke="#222" stroke-width="1.500"/></svg>""" % ((ROOT, "http://127.0.0.1:%d" % s.port) * 2))
            browser("""
  const p = await see("file://" + a[0], 1400, 500, a[2], 1), left = p.frameLocator("#a"), right = p.frameLocator("#b"), t0 = Date.now(), list = []; let on = true, n = 0;
  await left.locator("article").first().waitFor(); await right.locator("article").first().waitFor(); await rest(400);
  const filming = (async () => { while (on) { const f = `${a[1]}/${String(n++).padStart(4, "0")}.png`; await p.screenshot({ path: f }); list.push([Date.now() - t0, f]); await rest(25); } })().catch(() => {});
  const go = async (x, y) => { await p.evaluate(([x, y]) => { const h = document.getElementById("hand"); h.style.left = x + "px"; h.style.top = y + "px"; }, [x, y]); await rest(520); };
  const to = async (what) => { const r = await what.boundingBox(); await go(r.x + r.width / 2, r.y + r.height / 2); };
  const press = async (what) => { await to(what); await what.click(); await rest(420); };
  const move = (w, text, where) => press(w.getByRole("button", { name: `${where}: ${text}` }));
  await rest(700);
  await move(left, "Write the docs", "To Doing"); await move(right, "Test on ARM", "To Done"); await move(right, "Ask for help", "To Doing");
  await press(left.getByRole("button", { name: "Remove: Order pizza" })); await move(left, "Write the docs", "To Done"); await rest(500);
  const bar = left.locator("#time"), r = await bar.boundingBox(), max = +(await bar.getAttribute("max"));
  await to(bar); await p.evaluate(() => { document.getElementById("hand").style.transition = "none"; });
  const slide = async (v) => { await p.evaluate(([x, y]) => { const h = document.getElementById("hand"); h.style.left = x + "px"; h.style.top = y + "px"; }, [r.x + 7 + (r.width - 14) * v / max, r.y + r.height / 2]); await bar.fill(String(v)); await rest(480); };
  for (let v = max; v >= max - 3; v--) await slide(v);
  await rest(700); await p.evaluate(() => { document.getElementById("hand").style.transition = ""; });
  await press(left.getByRole("button", { name: "Bring this back" })); await rest(1900);
  on = false; await filming;
  require("fs").writeFileSync(a[1] + "/list.txt", list.map(([t, f], i) => `file '${f}'\\nduration ${((list[i + 1]?.[0] ?? t + 1500) - t) / 1000}`).join("\\n") + `\\nfile '${list.at(-1)[1]}'\\n`);""", page, d, scheme)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", d + "/list.txt", "-vf",
                            "fps=12,scale=1180:-1:flags=lanczos,split[x][y];[x]palettegen=max_colors=96:stats_mode=diff[p];[y][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", f"{OUT}/board-{scheme}.gif"], check=True)


def social():
    """What others see when somebody posts a link. It has to be uploaded by hand: Settings, Social preview."""
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "social.html")
        with open(page, "w") as f:
            f.write(f"""<meta charset=utf-8><style>body{{margin:0;height:640px;background:#171012;color:#f3ecec;font:600 34px/1.4 system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:34px}}
p{{margin:0}} b{{color:#e5484d}} code{{font:26px ui-monospace,monospace;background:#261b1e;border:1px solid #3a2a2d;border-radius:12px;padding:16px 26px}}</style>
<img src="file://{OUT}/banner-dark.svg" width=820><p>Every key has a past. <b>Look at it, query it, bring it back.</b></p><code>ASOF -5m GET price &nbsp; · &nbsp; HISTORY price &nbsp; · &nbsp; REVERT price -5m</code>""")
        browser('const p = await see("file://" + a[0], 1280, 640, "dark", 1); await p.screenshot({ path: a[1] + "/social.png" });', page, OUT)


if __name__ == "__main__":
    all_of_them = {f.__name__: f for f in (failover, moving, leaderboard, search, orders, agent, dashboard, sql, seats, chat, board, social)}
    for name in wanted or all_of_them:
        t = time.time(); all_of_them[name](); print(f"{name:12} {time.time() - t:5.1f}s", flush=True)
