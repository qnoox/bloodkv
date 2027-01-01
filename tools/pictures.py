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
    const p = await see(a[0] + "/#sql", 1080, 1110, scheme);
    await p.setInputFiles("#b-file", a[2]); await p.getByRole("button", { name: "Run all" }).click();
    await p.locator("#b-note td", { hasText: "espresso" }).waitFor(); await rest(900);
    await p.screenshot({ path: `${a[1]}/notebook-${scheme}.png` }); }""", f"http://127.0.0.1:{s.port}", OUT, os.path.join(ROOT, "examples/coffee.sql"))


def cafe(d):
    """A year of a small chain of cafes, in all the files that people keep such things in."""
    dice = random.Random(7); drinks = (("espresso", 2.4), ("flat white", 3.9), ("cold brew", 4.4), ("tea", 2.9)); cities = ("Rome", "Osaka", "Oslo", "Lima")
    with open(d + "/sales.csv", "w") as f:
        f.write("id,sold,city,drink,cups,paid\n")
        for i in range(60000):
            day = min(363, int(364 * dice.random() ** .8)); warm = .5 - .5 * math.cos((day - 20) / 364 * 2 * math.pi)
            what, price = dice.choices(drinks, (5, 4, 1 + 5 * warm, 4 - 2 * warm))[0]; cups = dice.choice((1, 1, 1, 2, 2, 3))
            at = 1767225600 + day * 86400 + int(3600 * min(20, max(6, dice.gauss(10.5, 3))))
            f.write(f"{i + 1},{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(at))},{dice.choices(cities, (17, 13, 10, 8))[0]},{what},{cups},{'' if dice.random() < .02 else f'{cups * price:.2f}'}\n")
    ask = lambda q: subprocess.run([os.path.abspath("build/bloodkv"), "sql", q], cwd=d, check=True, stdout=subprocess.DEVNULL)
    os.makedirs(d + "/logs")
    ask("COPY (SELECT sold, city, 'till-' || id % 4 AS till, id % 97 = 0 AS slow FROM 'sales.csv' LIMIT 9000) TO 'logs/january.json'")
    ask("COPY (SELECT sold, city, 'till-' || id % 4 AS till, id % 89 = 0 AS slow FROM 'sales.csv' LIMIT 9000 OFFSET 9000) TO 'logs/february.json'")
    ask("COPY (SELECT * FROM 'sales.csv') TO 'sales.parquet'")
    ask("COPY (SELECT * FROM (VALUES ('espresso', 0.31, 'Kenya'), ('flat white', 0.74, 'Kenya'), ('cold brew', 0.92, 'Brazil'), ('tea', 0.18, 'India')) t(drink, cost, origin)) TO 'costs.xlsx'")
    ask("COPY (SELECT city, count(*) * 3 AS seats FROM 'sales.csv' GROUP BY ALL) TO 'cafes.ods'")
    return [d + "/" + f for f in ("sales.csv", "sales.parquet", "costs.xlsx", "cafes.ods", "logs/january.json")]


def workbench():
    """Files as tables, what is in their columns, and a board."""
    board = {"bloodkv": "board", "name": "Cafes", "every": 10, "tiles": [
        {"title": "Cups this year", "look": "rows", "query": "SELECT sum(cups) AS cups FROM 'sales.csv'"},
        {"title": "Earned", "look": "rows", "query": "SELECT round(sum(paid)) AS paid FROM 'sales.csv'"},
        {"title": "Cups a month", "look": "plot", "wide": True, "query": "SELECT date_trunc('month', sold) AS month, drink, sum(cups)::INTEGER AS cups FROM 'sales.csv' GROUP BY ALL ORDER BY month"},
        {"title": "By city", "look": "plot", "query": "SELECT city, round(sum(paid)) AS paid FROM 'sales.csv' GROUP BY ALL ORDER BY paid DESC"},
        {"title": "Best guests, live", "look": "rows", "query": "SELECT member AS guest, score AS points FROM zset('points') ORDER BY points DESC LIMIT 6"}]}
    with tempfile.TemporaryDirectory() as d, Server() as s:
        c = s.client(); files = cafe(d)
        for who, points in (("ada", 412), ("bo", 377), ("cy", 341), ("dee", 298), ("eli", 251), ("fay", 220), ("gus", 180)): c.call("ZADD", "points", points, who)
        for i in range(120): c.call("HSET", f"user:{i}", "name", f"guest {i}", "plan", ("free", "pro")[i % 3 == 0])
        with open(d + "/cafes.board.json", "w") as f: json.dump(board, f)
        browser("""const [url, out, board, ...files] = a;
  const ask = async (p, q, says) => { await p.fill("#b-text", q); await p.press("#b-text", "Control+Enter"); await p.locator("#b-state", { hasText: says }).waitFor(); };
  await Promise.all(["light", "dark"].map(async (scheme) => {
    const p = await see(url + "/#sql", 1080, 770, scheme), shot = async (name) => { await p.mouse.move(5, 750); await rest(700); await p.screenshot({ path: `${out}/${name}-${scheme}.png` }); };
    await p.setInputFiles("#b-file", files); await p.locator("#b-state", { hasText: "rows" }).waitFor(); await rest(800);
    await ask(p, `-- A CSV file and an Excel sheet
SELECT s.sold, s.city, s.drink, c.origin, s.cups, s.paid,
       round(s.paid - s.cups * c.cost, 2) AS earned
FROM 'sales.csv' s
JOIN 'costs.xlsx' c USING (drink)
ORDER BY s.sold;`, "60,000 rows"); await shot("files");
    await ask(p, `FROM 'sales.csv';`, "60,000 rows"); await p.click('#b-looks button[value="overview"]'); await rest(1500); await shot("overview");
    await p.setViewportSize({ width: 1180, height: 1060 }); await p.setInputFiles("#b-file", board); await p.locator("#b-board svg.chart").nth(1).waitFor(); await p.locator("#b-board td", { hasText: "ada" }).waitFor(); await shot("figures"); }));""",
                f"http://127.0.0.1:{s.port}", OUT, d + "/cafes.board.json", *files)


def ask():
    """Questions about files and keys, without opening anything."""
    with tempfile.TemporaryDirectory() as d, Server() as s:
        cafe(d); c = s.client(); rows = []
        for i in range(120): c.call("HSET", f"user:{i}", "plan", ("free", "pro", "free", "team")[i % 4])
        for q in ("SELECT origin, sum(cups) AS cups FROM 'sales.csv' JOIN 'costs.xlsx' USING (drink) GROUP BY ALL", "COPY (FROM 'logs/*.json' WHERE slow) TO 'slow.parquet'", "SELECT plan, count(*) AS users FROM hashes('user:*') GROUP BY ALL ORDER BY users"):
            rows += record(f'bloodkv sql "{q}"', ["sh", "-c", 'cd "$0" && exec "$@"', d, os.path.abspath("build/bloodkv"), "sql", "-p", str(s.port), q], longest=.12)
            rows.append((1.2, None, ""))
    terminal("ask", "bloodkv sql", "Three questions on the command line: a CSV file joined with an Excel sheet, a folder of JSON files turned into Parquet, and the keys of a running server.", rows[:-1], [("[\u2500-\u257f]+", "#5b484c"), (r"\b(?:varchar|hugeint|bigint)\b", DIM), (r"^\d+ rows?", CYAN)], 112)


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


def features():
    """What BloodKV can do, at a glance: a wide picture, and a narrow one for phones. The numbers come from the documentation."""
    table = open("docs/speed.md").read().split("**32 at a time**")[1]
    fast = {r[1]: [int(n.replace(",", "")) for n in r[2:]] for r in re.finditer(r"^\| (\w+) \| ([\d,]+)/s.*?\| ([\d,]+)/s.*?\| ([\d,]+)/s", table, re.M) for r in [[None, *r.groups()]]}
    times = lambda what: f"{fast[what][0] / fast[what][1]:.1f}".removesuffix(".0") + "\u00d7"
    theirs = re.search(r"\| (Redis \d+\.\d+)", table)[1]
    commands = int(re.search(r"^(\d+) commands", open("docs/commands.md").read(), re.M)[1]) // 10 * 10
    SOFT, CODE = "#bfb0b3", "#ff9a9e"
    t = lambda x, y, s, size=13.5, fill=PALE, more="": f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{fill}"{" " + more if more else ""}>{escape(s)}</text>'
    bold, mid, mono = 'font-weight="700"', 'text-anchor="middle"', 'class="m"'
    card = lambda x, y, w, h, more="": f'<rect x="{x + .5:g}" y="{y + .5:g}" width="{w - 1:g}" height="{h - 1:g}" rx="12" fill="#231418" stroke="#472b30"{more}/>'

    def bars(x, y, wide):
        o = [t(x, y + 12, "SET per second", 14, PALE, bold)]
        for i, (name, n) in enumerate(zip(("BloodKV", "Redis", "Valkey"), fast["SET"])):
            yy, b = y + 26 + i * 24, (wide - 166) * n / max(fast["SET"])
            o.append(t(x, yy + 12, name, 13.5, PALE if i == 0 else SOFT, bold if i == 0 else ""))
            o.append(f'<rect class="grow" style="animation-delay:{i * .15:.2f}s" x="{x + 74:g}" y="{yy:g}" width="{b:.1f}" height="15" rx="4" fill="{"url(#hot)" if i == 0 else "#6d5a5e"}"/>')
            o.append(t(x + 82 + b, yy + 12, f"{n / 1e6:.1f} million" if n > 999_999 else f"{n / 1e3:.0f},000", 13.5, PALE if i == 0 else SOFT, bold if i == 0 else ""))
        return "".join(o) + t(x, y + 114, "64 clients, 32 at a time, log on disk, 4 cores", 12, SOFT)

    def big(x, y, n, says, size=46):
        return f'<text x="{x:g}" y="{y:g}" font-size="{size}" font-weight="800" fill="url(#hot)" text-anchor="middle" letter-spacing="-1">{n}</text>' + "".join(t(x, y + 24 + i * 17, s, 13.5, PALE, mid) for i, s in enumerate(says))

    def past(x, y, w, h):
        """The one thing that others do not have. It plays in three scenes; whoever does not get to see it move gets the second."""
        a, b, ty = x + 46, x + w - 40, y + h - 46
        at = [a + (b - a) * k for k in (0, .27, .55, .8, 1)]
        o = [f'<rect x="{x + .5:g}" y="{y + .5:g}" width="{w - 1:g}" height="{h - 1:g}" rx="12" fill="url(#deep)" stroke="#8f2a35"/>', t(x + 22, y + 38, "Every key has a past", 25, "#ffffff", bold),
             t(x + 22, y + 61, "Look at it, query it, bring it back.", 15, "#ffd9da")]
        o.append(f'<path d="M{a:g} {ty:g}H{b:g}" stroke="#ffb3b6" stroke-opacity=".45" stroke-width="2"/>')
        for k, (px, when, what) in enumerate(zip(at, ("-9 min", "-7 min", "-5 min", "-2 min", "now"), ("2 items", "5 items", "7 items", "deleted", ""))):
            o.append(f'<circle cx="{px:g}" cy="{ty:g}" r="5" fill="{"#ffb3b6" if k < 3 else "#3a0f15"}" stroke="#ffb3b6" stroke-width="2"/>' + t(px, ty + 24, when, 12.5, "#ffd9da", mid))
            if what: o.append(t(px, ty - 16, what, 12.5, "#ffd9da", mid))
        for k, (px, typed, reply) in enumerate(((at[4], "GET cart", "(nil)"), (at[2], "ASOF -5m GET cart", '"7 items"'), (at[4], "REVERT cart -5m", "OK, all 7 are back"))):
            o.append(f'<g class="s s{k + 1}"><circle class="halo" cx="{px:g}" cy="{ty:g}" r="11" fill="none" stroke="#ffffff" stroke-width="2.5"/>'
                     f'<rect x="{x + 22:g}" y="{y + 78:g}" width="{w - 44:g}" height="34" rx="8" fill="#14090c" fill-opacity=".72"/>'
                     + t(x + 36, y + 100, typed, 15, "#ffffff", mono + ' font-weight="600"') + t(x + w - 36, y + 100, reply, 15, CODE if k else SOFT, mono + ' text-anchor="end"') + "</g>")
        return "".join(o)

    def sql(x, y, w, h):
        o = [card(x, y, w, h), t(x + 20, y + 34, "SQL on files and live keys", 18, "#ffffff", bold)]
        for i, line in enumerate(("SELECT city, sum(total)", "FROM 'sales.xlsx'", "GROUP BY ALL")): o.append(t(x + 20, y + 66 + i * 22, line, 15, CODE, mono))
        for i, tall in enumerate((30, 52, 41, 64)): o.append(f'<rect class="rise" style="animation-delay:{.3 + i * .12:.2f}s" x="{x + w - 92 + i * 19:g}" y="{y + 116 - tall:g}" width="13" height="{tall}" rx="3" fill="url(#hot)"/>')
        return "".join(o) + t(x + 20, y + h - 40, "Excel, CSV, Parquet, JSON, DuckDB,", 13.5, SOFT) + t(x + 20, y + h - 21, "folders and S3 are tables. So are keys.", 13.5, SOFT)

    tiles = (("Speaks Redis", "Your client library just", "works. So does HTTP.", "M3 6h9v7H7l-4 3zM21 11h-6v5h3l3 3z"),
             ("Search and vectors", "Words, tags, places,", "and what is similar.", "M10 4a6 6 0 1 1 0 12a6 6 0 1 1 0-12zM14.500 14.500L20 20M8 10h4M10 8v4"),
             ("Queues and locks", "Retries, delays, rate", "limits. All built in.", "M6 11V8a6 6 0 0 1 12 0v3M4 11h16v9H4zM12 14v3"),
             ("AI agent memory", "They connect over MCP.", "Mistakes can be undone.", "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM19 17v4M17 19h4"),
             ("Stays up", "A replica takes over in", "seconds. Clusters, too.", "M2 12h5l2.500-7 4.500 14 2.500-7H22"),
             ("Backups, encryption", "To S3, all by themselves.", "Back to any moment.", "M12 3l8 3v6c0 5-4 8-8 9c-4-1-8-4-8-9V6zM8.500 12l2.500 2.500 4.500-5"),
             ("Dashboard inside", "Keys, charts, notebooks,", "part of the program.", "M3 4h18v16H3zM3 9h18M8 17v-4M12 17v-6M16 17v-3"),
             ("Runs anywhere", "Server, C library, in the", "browser, at the edge.", "M12 3a9 9 0 1 1 0 18a9 9 0 1 1 0-18zM3 12h18M12 3c-5 5-5 13 0 18M12 3c5 5 5 13 0 18"))

    def tile(x, y, w, h, title, one, two, icon):
        return (card(x, y, w, h) + f'<path transform="translate({x + 14:g} {y + 16:g})" d="{icon}" fill="none" stroke="#ff5c66" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
                + t(x + 48, y + 30, title, 15, "#ffffff", bold) + (t(x + 48, y + 51, one + " " + two, 13.5, SOFT) if w > 300 else t(x + 48, y + 51, one, 13, SOFT) + t(x + 48, y + 69, two, 13, SOFT)))

    kinds = ("Strings", "Hashes", "Lists", "Sets", "Sorted sets", "Streams", "JSON", "Time series", "Vectors", "Bloom filters", "Geo", "Pub/Sub", "Lua")
    beat = lambda y, w: "".join(f'<path{c} d="M0 {y:g}H{w * .44:g}l7-9 8 9h9l6-34 11 58 9-40 6 16h10l8-7 8 7H{w:g}" fill="none" stroke-width="2" stroke-linejoin="round"/>' for c in (' stroke="#472b30"', ' class="beat" pathLength="100"'))

    def whole(name, w, h, body):
        says = (f"What BloodKV can do. {times('SET')} the writes of {theirs}, {times('GET')} the reads, with 32 commands at a time, {commands}+ commands, no dependencies. Every key has a past that can be looked at and brought back. SQL on files and live keys. "
                + " ".join(f"{a}: {b} {c}" for a, b, c, _ in tiles))
        with open(os.path.join(OUT, name + ".svg"), "w") as f:
            f.write(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" font-family="system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif">
<title>{escape(says)}</title>
<defs><linearGradient id="hot"><stop stop-color="#e5333f"/><stop offset="1" stop-color="#ff7a5c"/></linearGradient>
<linearGradient id="deep" x2="1" y2="1"><stop stop-color="#a51d2d"/><stop offset="1" stop-color="#4a0f18"/></linearGradient>
<radialGradient id="glow" cx=".5" cy="0" r=".8"><stop stop-color="#5a1420"/><stop offset="1" stop-color="#160a0d"/></radialGradient></defs>
<style>
.m{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,DejaVu Sans Mono,monospace}}
.s{{opacity:0}}.s2{{opacity:1}}.s1{{animation:s1 10s infinite}}.s2{{animation:s2 10s infinite}}.s3{{animation:s3 10s infinite}}
.halo{{transform-box:fill-box;transform-origin:center;animation:halo 1.6s ease-in-out infinite}}
.grow{{transform-box:fill-box;transform-origin:0 0;animation:grow 1.1s cubic-bezier(.2,.8,.2,1) backwards}}
.rise{{transform-box:fill-box;transform-origin:0 100%;animation:rise .9s cubic-bezier(.2,.8,.2,1) backwards}}
.beat{{stroke:#ff4d5a;stroke-dasharray:16 100;stroke-dashoffset:-41;stroke-linecap:round;animation:beat 3.6s linear infinite}}
@keyframes s1{{0%,26%{{opacity:1}}30%,96%{{opacity:0}}100%{{opacity:1}}}}
@keyframes s2{{0%,28%{{opacity:0}}32%,60%{{opacity:1}}64%,100%{{opacity:0}}}}
@keyframes s3{{0%,62%{{opacity:0}}66%,94%{{opacity:1}}98%,100%{{opacity:0}}}}
@keyframes halo{{50%{{transform:scale(1.25);opacity:.55}}}}
@keyframes grow{{from{{transform:scaleX(0)}}}}
@keyframes rise{{from{{transform:scaleY(0)}}}}
@keyframes beat{{from{{stroke-dashoffset:16}}to{{stroke-dashoffset:-100}}}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="18" fill="url(#glow)" stroke="#472b30"/>
{body}
</svg>
''')

    facts = ((times("SET"), ("the writes", "of " + theirs)), (times("GET"), ("the reads", "of " + theirs)), (f"{commands}+", ("commands", "on board")), ("0", ("dependencies,", "no modules")))
    o = [bars(28, 24, 420)] + [big(515 + i * 134, 78, *f) for i, f in enumerate(facts)] + [beat(166, 1000)]
    o += [past(24, 196, 590, 196), sql(626, 196, 350, 196)]
    o += [tile(24 + i % 4 * 239.5, 404 + i // 4 * 96, 233.5, 86, *x) for i, x in enumerate(tiles)]
    o.append(t(500, 624, "  \u00b7  ".join(kinds), 13, SOFT, mid))
    whole("features", 1000, 644, "\n".join(o))
    o = [bars(22, 20, 416)] + [big(66 + i * 109, 186, *f, 39) for i, f in enumerate(facts)] + [beat(274, 460)]
    o += [past(14, 304, 432, 196), sql(14, 510, 432, 196)] + [tile(14, 716 + i * 76, 432, 68, *x) for i, x in enumerate(tiles)]
    o += [t(230, 1350 + i * 21, "  \u00b7  ".join(k), 13.5, SOFT, mid) for i, k in enumerate((kinds[:6], kinds[6:10], kinds[10:]))]
    whole("features-narrow", 460, 1412, "\n".join(o))


def social():
    """What others see when somebody posts a link. It has to be uploaded by hand: Settings, Social preview.
    It is often shown as small as a hand: few words, large, and nothing that matters near the edge."""
    HOT, SOFT, AT, Y = "#ff5a5f", "#cdbdc0", (150, 395, 640, 885, 1130), 470
    said = (("2 items", "-9 min"), ("5 items", "-7 min"), ("7 items", "-5 min"), ("deleted", "-2 min"), ("7 items", "now"))
    dots = []
    for k, (x, (what, when)) in enumerate(zip(AT, said)):
        gone, hot = k == 3, k in (2, 4)
        if hot: dots.append(f'<circle cx="{x}" cy="{Y}" r="25" fill="{HOT}" opacity=".28"/>')
        dots.append(f'<circle cx="{x}" cy="{Y}" r="13" fill="{"#1c0d11" if gone else HOT if hot else "#ffc2c4"}" stroke="{"#ffc2c4" if gone else "none"}" stroke-width="4"/>')
        dots.append(f'<text x="{x}" y="{Y + 62}" font-size="33" font-weight="700" fill="{"#a08a8e" if gone else "#fff" if hot else SOFT}"{" text-decoration='line-through'" if gone else ""}>{what}</text>')
        dots.append(f'<text x="{x}" y="{Y + 98}" font-size="24" fill="{SOFT}">{when}</text>')
    with tempfile.TemporaryDirectory() as d:
        page = os.path.join(d, "social.html")
        with open(page, "w") as f:
            f.write(f"""<!doctype html><meta charset=utf-8><style>body{{margin:0}}svg{{display:block}}</style>
<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="640" viewBox="0 0 1280 640" font-family="Inter, system-ui, sans-serif">
<defs><radialGradient id="glow" cx=".5" cy="0" r=".95"><stop stop-color="#74182a"/><stop offset=".55" stop-color="#2c0f17"/><stop offset="1" stop-color="#14090c"/></radialGradient>
<linearGradient id="hot"><stop stop-color="#ff4d5a"/><stop offset="1" stop-color="#ff8a66"/></linearGradient>
<marker id="tip" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto"><path d="M0 0L10 5L0 10Z" fill="{HOT}"/></marker></defs>
<rect width="1280" height="640" fill="url(#glow)"/>
<image href="file://{OUT}/banner-dark.svg" x="22" y="26" width="771" height="230" transform="translate(28 26) scale(.5)"/>
<text x="1206" y="105" font-size="27" font-weight="600" fill="{SOFT}" text-anchor="end">speaks Redis &#160;·&#160; runs SQL &#160;·&#160; written in Blood</text>
<g font-size="92" font-weight="800" letter-spacing="-3"><text x="70" y="252" fill="#fff">Every key has a past.</text>
<text x="70" y="350" fill="url(#hot)">Bring it back.</text></g>
<path d="M{AT[0]} {Y}H{AT[4]}" stroke="#8d6a70" stroke-width="4"/>
<path d="M{AT[2] + 14} {Y - 32}C{AT[2] + 90} {Y - 122} {AT[4] - 90} {Y - 122} {AT[4] - 20} {Y - 38}" fill="none" stroke="{HOT}" stroke-width="6" stroke-linecap="round" marker-end="url(#tip)"/>
<g text-anchor="middle">{"".join(dots)}</g>
</svg>""")
        browser('const p = await see("file://" + a[0], 1280, 640, "dark", 1); await p.screenshot({ path: a[1] + "/social.png" });', page, OUT)
    # The same pixels in less than half the bytes: some who show it leave out large pictures.
    from PIL import Image
    file = os.path.join(OUT, "social.png"); Image.open(file).convert("RGB").save(file, optimize=True)


if __name__ == "__main__":
    all_of_them = {f.__name__: f for f in (failover, moving, leaderboard, search, orders, agent, dashboard, sql, notebook, workbench, ask, seats, chat, board, features, social)}
    for name in wanted or all_of_them:
        t = time.time(); all_of_them[name](); print(f"{name:12} {time.time() - t:5.1f}s", flush=True)
