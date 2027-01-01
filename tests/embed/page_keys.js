// SQL about the keys that are in a page without a server, in a real browser. The same questions about the same keys go to a server, and have to
// get the same answers.
//   node tests/embed/page_keys.js build/playground build/bloodkv
const { chromium } = require("playwright"), { spawn } = require("node:child_process"), { createServer } = require("node:http"), { connect } = require("node:net");
const { mkdtempSync, readFileSync, rmSync } = require("node:fs"), assert = require("node:assert"), { deepStrictEqual: eq, match } = assert;
const TYPES = { html: "text/html", js: "text/javascript", mjs: "text/javascript", css: "text/css", svg: "image/svg+xml", wasm: "application/wasm" };
const [, , dir, bin] = process.argv, pause = (ms) => new Promise((f) => setTimeout(f, ms));

const far = 4102444800000, x = (h) => Buffer.from(h, "hex"), EVIL = `<img src=x onerror="document.title='got you'"><script>document.title='got you'</script>`;
const FIRST = [
  ["HSET", "user:1", "name", "Ana", "age", 31, "since", "2024-02-29", "plan", "free", "ok", "true"], ["HSET", "user:2", "name", "Bo", "age", 7.5, "zip", "00501", "seen", "2026-01-31T12:00:00Z"], ["HSET", "user:3:cart", "sku", "9007199254740993", "KEY", "x", "at", "2026-01-31 12:00:00"],
  ["HSET", "evil:1", EVIL, EVIL, "plain", "a,b\n\"c\""], ["HSET", "raw:1", x("ff00fe"), x("00ff"), "é", "ü\u0000"], ["HSET", x("ff00aa"), "a", x("c328")], ["HSET", "odd:'%_[*]\\", "a", 1],
  ["SET", "page:/", "home"], ["SET", "page:/a", "", "PXAT", far], ["SET", "page:raw", x("80ff61")], ["SET", "", "no name"], ["SET", "n", 5], ["SETBIT", "bits", 9, 1], ["SET", "page:evil", EVIL], ["SET", EVIL, 1],
  ["JSON.SET", "order:1", "$", '{"id":1,"land":"de","lines":[{"what":"pen","n":2},{"what":"ink","n":1}],"key":"mine","big":12345678901234567890}'], ["JSON.SET", "order:2", "$", '{"id":2,"land":null,"paid":true,"at":"2026-01-31"}'],
  ["JSON.SET", "list:1", "$", "[1,2,3]"], ["JSON.SET", "list:2", "$", '"just text"'], ["JSON.SET", "empty", "$", "{}"],
  ["ZADD", "scores", 310.5, "ann", -1, "bo", "inf", "cy", 1e300, "dee", 0.1, x("ff61")], ["ZADD", "scores:2", 1, "ann"], ["RPUSH", "jobs", "a", "b", "", x("fe"), "a"], ["SADD", "tags", "blood", "fast", x("ff")], ["SADD", "nums", 3, 1, 2],
  ["XADD", "events", "5-1", "type", "click", "page", "/", "n", 1], ["XADD", "events", "6-0", "type", "buy", "n", 2.5, "n", 9], ["XADD", "events", "1798666830978-7", "other", EVIL], ["XADD", "gone", "1-1", "a", 1], ["XDEL", "gone", "1-1"],
  ["TS.CREATE", "temp:in", "LABELS", "room", "in"], ["TS.ADD", "temp:in", 1000, 20.5], ["TS.ADD", "temp:in", 2000, -3], ["TS.ADD", "temp:out", 1500, 1e-7],
  ["PFADD", "about", "a", "b"], ["VADD", "films", "VALUES", 3, 0.9, 0.1, 0, "alien"], ["GEOADD", "places", 13.4, 52.5, "Berlin"], ["QPUSH", "mail", "hello"], ["SET", "short", "gone soon"],
];
const THEN = [
  ["HSET", "user:1", "plan", "pro", "age", 32], ["DEL", "user:2"], ["HSET", "user:4", "name", "Cy", "age", 50, "plan", "free"], ["SET", "page:/", "changed"], ["ZADD", "scores", 1, "ann"], ["DEL", "short"], ["JSON.SET", "order:1", "$.land", '"fr"'], ["RPUSH", "jobs", "c"],
  ["RENAME", "nums", "nums2"], ["XADD", "events", "1798666830979-0", "type", "late"], ["PEXPIREAT", "tags", far],
];
const NAMES = ["keys", "strings", "hashes", "fields", "json", "zset", "stream", "series", "list", "set"], MANY = Array.from({ length: 251 }, (_, i) => `SELECT key FROM keys('k${i}')`).join(" UNION ALL ");
/** `T` is a moment between the two. */
const questions = (T) => [
  ...NAMES.flatMap((n) => [`SELECT * FROM ${n}() ORDER BY ALL`, `SELECT * FROM ${n}('*s*') ORDER BY ALL`, `SELECT * FROM ${n}('nothing:*')`, `SELECT * FROM ${n}(as_of = '${T}') ORDER BY ALL`, `DESCRIBE SELECT * FROM ${n}()`, `SELECT count(*) FROM ${n}('user:1')`]),
  "SELECT type, count(*) AS keys FROM keys() GROUP BY type ORDER BY keys DESC, type", "SELECT * FROM hashes('user:?', all_varchar = true) ORDER BY key", "SELECT key, decode(encode(key)) = key, length(key) FROM keys() ORDER BY key",
  "SELECT name, age, age + 1, typeof(age), typeof(since) FROM hashes('user:1')", "SELECT o.id, l.what, l.n FROM (SELECT id, unnest(lines) AS l FROM json('order:1')) o ORDER BY what", "SELECT avg(score) FROM zset('scores') WHERE isfinite(score)",
  `SELECT now.key, was.plan AS before, now.plan FROM hashes('user:*') now JOIN hashes('user:*', as_of = '${T}') was USING (key) WHERE now.plan <> was.plan`, `SELECT key FROM keys() EXCEPT SELECT key FROM keys(as_of = '${T}') ORDER BY key`, `SELECT value FROM strings('page:/', as_of = '${new Date(T).toISOString()}')`,
  "SELECT u.name, s.score FROM hashes('user:*') u LEFT JOIN zset('scores') s ON lower(u.name) = s.member ORDER BY ALL", "SELECT a.key, b.key FROM keys('page:*') a, keys('page:*') b WHERE a.key < b.key ORDER BY ALL", "SELECT * FROM keys('odd:''%_[[]*') ORDER BY key",
  "SELECT * FROM keys(db = 3)", "SELECT * FROM hashes('far', db = 3)", "WITH k AS (SELECT * FROM keys()) SELECT count(*), sum(items) FROM k WHERE expires IS NOT NULL", "SUMMARIZE SELECT score FROM zset('scores') WHERE isfinite(score)", "SELECT key FROM keys() LIMIT 0",
  "SELECT sum(x.items) FROM (VALUES ('scores'), ('jobs')) v(k) JOIN keys() x ON x.key = v.k", "SELECT time, value FROM series('temp:*') WHERE time > '1970-01-01T00:00:01Z' ORDER BY time", "SELECT i, (SELECT count(*) FROM zset('scores') WHERE score > i) FROM range(3) t(i)",
  "SELECT count(*) FROM keys(); SELECT member FROM set('nums2') ORDER BY member",
  // What goes wrong goes wrong in the same words.
  "SELECT * FROM keys(1)", "SELECT * FROM keys('a', 'b')", "SELECT * FROM hashes('a', nope = 1)", "SELECT * FROM keys(db = 99)", "SELECT * FROM keys(db = 'x')", "SELECT * FROM keys(as_of = 'nonsense')", "SELECT * FROM keys(as_of = '-99999d')", "SELECT * FROM keys(as_of = '2999-01-01T00:00:00Z')", "SELECT * FROM keys(as_of = 5)",
  "SELECT nope FROM hashes('user:1')", "SELECT * FROM kyes()", "SELECT * FROM nix", "SELECT * FROM server.nix", "SELEC 1", "SELECT * FROM keys( WHERE", "SELECT CAST(name AS INTEGER) FROM hashes('user:1')", MANY,
];

(async () => {
  const wrong = [], files = createServer((q, a) => { if (q.url === "/empty") return a.setHeader("Content-Type", TYPES.html).end("<!doctype html>"); const f = q.url === "/" ? "index.html" : q.url.slice(1); try { const d = readFileSync(`${dir}/${f}`); a.setHeader("Content-Type", TYPES[f.split(".").pop()] ?? "application/octet-stream"); a.end(d); } catch { wrong.push(q.url); a.writeHead(404).end(); } });
  await new Promise((f) => files.listen(0, "127.0.0.1", f));
  const at = `http://127.0.0.1:${files.address().port}/`, browser = await chromium.launch(), tabs = await browser.newContext(), page = await tabs.newPage();
  page.on("pageerror", (e) => wrong.push(e.message)); page.on("console", (m) => m.type() === "error" && wrong.push(m.text())); page.on("dialog", (d) => { wrong.push(d.message()); d.dismiss(); });
  const home = mkdtempSync("/tmp/page_keys."), port = await new Promise((f) => { const s = createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => f(p)); }); });
  const server = spawn(bin, ["--port", port, "--dir", home, "--appendonly", "yes"], { stdio: "ignore" });
  /** Commands with any bytes to the server. */
  const tell = (v) => new Promise((yes, no) => {
    const s = connect(port, "127.0.0.1"), got = []; s.on("error", no); s.on("data", (d) => { got.push(d); if (Buffer.concat(got).includes("$3\r\nend\r\n")) { s.end(); const bad = /^-.*$/m.exec(Buffer.concat(got).toString("latin1")); bad ? no(new Error(bad[0])) : yes(); } });
    for (const c of [...v, ["ECHO", "end"]]) { s.write(`*${c.length}\r\n`); for (const y of c) { const d = Buffer.isBuffer(y) ? y : Buffer.from(String(y)); s.write(`$${d.length}\r\n`); s.write(d); s.write("\r\n"); } }
  });
  /** The same to the database that the page will open. */
  const keep = (v) => page.evaluate(async (v) => {
    const { open } = await import("./bloodkv.mjs"), db = await open({ name: "playground" });
    for (const c of v) db(...c.map((y) => (y.hex === undefined ? y : Uint8Array.from(y.hex.match(/../g) ?? [], (b) => parseInt(b, 16)))));
    await db.close();
  }, v.map((c) => c.map((y) => (Buffer.isBuffer(y) ? { hex: y.toString("hex") } : y))));
  const here = (q, more) => page.evaluate(([q, more]) => sql(q, more).then(({ columns, types, rows }) => ({ columns, types, rows }), (e) => e.message.replaceAll("\n", " ")), [q, more]);
  const there = async (q, more) => { const r = JSON.parse(await (await fetch(`http://127.0.0.1:${port}/sql`, { method: "POST", body: JSON.stringify({ query: q, ...more }) })).text(), (k, v, c) => (typeof v === "number" && Number.isInteger(v) && !Number.isSafeInteger(v) && /^-?\d+$/.test(c.source) ? c.source : v)); return r.error ? r.error.replace(/^ERR /, "") : { columns: r.result.columns, types: r.result.types, rows: r.result.rows }; };
  try {
    for (let i = 0; ; i++) try { await tell([]); break; } catch (e) { if (i > 100) throw e; await pause(50); }
    await page.goto(at + "empty");
    const both = async (v) => { await keep(v); await tell(v); };
    await both(FIRST); await both([["SELECT", 3], ["HSET", "far", "a", 1]]);
    await pause(30); const T = Date.now(); await pause(30);
    await both(THEN);
    await page.goto(at + "#sql"); await page.locator(".hello").waitFor();

    let n = 0;
    // What a key takes in memory is not the same on a machine with 32 bits. The order of columns comes from that of the keys, which differs from one start to the next. Each of the two began to remember at a time of its own.
    const plain = (r) => { if (!r.columns) return r.replace(/(known from )\d\S+Z on$/, "$1then on"); const by = r.columns.map((c, i) => [c, i]).sort((a, b) => (a[0] < b[0] ? -1 : 1)); return { columns: by.map(([c]) => c), types: by.map(([, i]) => r.types[i]), rows: r.rows.map((v) => JSON.stringify(by.map(([c, i]) => (c === "bytes" ? v[i] > 0 : v[i])))).sort() }; };
    const same = async (q, more) => { const [a, b] = await Promise.all([here(q, more), there(q, more)]); try { eq(plain(a), plain(b)); n++; } catch (e) { console.error(q.slice(0, 300)); if (!process.env.ALL) throw e; console.error(e.message.slice(0, 900)); } };
    for (const q of questions(T)) await same(q);
    // `Keys as of` is about all calls that do not say something else.
    for (const q of [...NAMES.map((n) => `SELECT * FROM ${n}() ORDER BY ALL`), `SELECT (SELECT count(*) FROM keys()), (SELECT count(*) FROM keys(as_of = '-0ms'))`]) await same(q, { as_of: String(T) });
    console.log(`${n} questions with the same answer`);

    // ---- what somebody sees who opens the page for the first time, on a phone and in a low window as well ----
    for (const [width, height, isMobile] of [[390, 664, true], [375, 553, true], [360, 560, true], [1280, 480], [1280, 720]]) {
      const c = await browser.newContext({ viewport: { width, height }, isMobile: !!isMobile }), p = await c.newPage();
      p.on("pageerror", (e) => wrong.push(e.message)); await p.goto(at + "#sql");
      const first = p.locator(".hello li button").first(); await first.waitFor(); await p.waitForFunction("bench.keys.length > 6");
      const box = await first.boundingBox(); assert(box.y > 0 && box.y + box.height <= height, `${width} x ${height}: the first example ends at ${box.y + box.height}`);
      eq(await p.evaluate("[document.scrollingElement, ...document.querySelectorAll('#sql, .b-main, #b-got')].map((e) => e.scrollTop)"), [0, 0, 0, 0]);
      match(await p.locator("#b-text").inputValue(), /^$/); await first.click(); await p.locator("#b-got .sheet", { hasText: "vectorset" }).waitFor(); match(await p.locator("#b-text").inputValue(), /FROM keys\(\)/);
      if (width === 1280 && height === 720) { await p.click('#b-tabs button[aria-label="New query"]'); await p.locator(".hello li button").nth(1).click(); await p.locator("#b-got", { hasText: "sku:42" }).waitFor(); }
      await c.close();
    }

    // ---- by hand ----
    const ask = async (q, want) => { await page.fill("#b-text", q); await page.press("#b-text", "Control+Enter"); await page.locator("#b-got", { hasText: want }).waitFor(); }, run = (...c) => page.evaluate((c) => run(...c), c);
    const state = (want) => page.locator("#b-state", { hasText: want }).waitFor();
    await page.setInputFiles("#b-file", { name: "people.csv", mimeType: "text/csv", buffer: Buffer.from("who,town\nAna,Paris\nCy,Rome\nDee,Oslo\n") });
    await page.locator("#b-tree", { hasText: "people.csv" }).waitFor(); await page.locator("#b-got", { hasText: "Oslo" }).waitFor();
    await page.click('#b-tabs button[aria-label="New query"]');
    await ask("SELECT u.key, p.town, u.age FROM 'people.csv' p JOIN hashes('user:*') u ON u.name = p.who ORDER BY u.key", "Rome"); await state(/^2 rows/);
    match((await page.locator("#b-got").innerText()).replace(/\s+/g, " "), /user:1 Paris 32 .*user:4 Rome 50/);
    eq((await here("SELECT p.who, was.age, now.age FROM 'people.csv' p LEFT JOIN hashes('user:*', as_of = '" + T + "') was ON was.name = p.who LEFT JOIN hashes('user:*') now ON now.name = p.who ORDER BY 1")).rows, [["Ana", 31, 32], ["Cy", null, 50], ["Dee", null, null]]);
    // An answer about keys can be looked at from all sides, although they may be others by then.
    await ask("SELECT member, score FROM zset('scores') WHERE isfinite(score)", "ann"); await run("ZADD", "scores", 7, "late"); await page.click('#b-looks button[value="overview"]'); await page.locator("#b-got", { hasText: "bo" }).waitFor(); assert(!/late/.test(await page.locator("#b-got").innerText()));
    // The next question sees what is there by then, and what has gone.
    await ask("SELECT value FROM strings('n')", "5"); await run("SET", "n", "6 now"); await ask("SELECT value FROM strings('n')", "6 now"); await run("DEL", "n"); await page.press("#b-text", "Control+Enter"); await state(/^0 rows/);

    // The past, as chosen above the answer. A minute ago there was nothing yet.
    await ask("SELECT 'n' || count(*) AS n FROM keys('user:*')", "n3"); await page.selectOption("#b-then", "-1m"); await page.press("#b-text", "Control+Enter"); await page.locator("#b-got", { hasText: "n0" }).waitFor();
    await ask(`SELECT 'n' || count(*) AS n FROM keys('user:*', as_of = '${T}')`, "n3"); await page.selectOption("#b-then", "");

    // Names and values may be anything, and stay what they are.
    await ask("SELECT * FROM fields('evil:*')", "got you"); await ask("SELECT * FROM fields() WHERE key LIKE '%xFF%'", "\\xFF\\x00\\xAA"); match(await page.locator("#b-got").innerText(), /\\xC3\\x28/);
    await page.click('#b-looks button[value="overview"]'); await page.locator("#b-got", { hasText: "xAA" }).waitFor(); await ask("SELECT * FROM keys() ORDER BY items LIMIT 100", "got you");
    await page.locator("#b-tree summary button", { hasText: "All kinds" }).click(); await page.locator("#b-kinds", { hasText: "user:*" }).waitFor(); await page.locator("#b-kinds", { hasText: "got you" }).waitFor();
    await page.click('#b-tabs button[aria-label="Close Kinds"]'); await page.locator("#b-tree li", { hasText: "user:*" }).first().locator("button.name").click(); await page.locator("#b-got", { hasText: "Ana" }).waitFor();
    eq(await page.title(), "BloodKV in your browser"); eq(await page.locator("#sql img, #sql script").count(), 0);

    // What goes wrong is said, and the next question works. Nothing is written.
    await ask("SELECT * FROM hashes('user:*', nope = 1)", 'Binder Error: hashes() has no option "nope"'); await ask("SELECT * FROM keys(as_of = 'nonsense')", /^a time is seconds since 1970/); await ask("SELECT * FROM 'none.csv', keys()", "No files found");
    await ask("COPY (SELECT 1 AS id, 2 AS n) TO hashes('new:{id}')", "Permission Error"); eq(await run("EXISTS", "new:1"), 0); await ask("SELECT 41 + 1 AS n", "42");
    // Keys are only looked at when somebody asks, not while they type.
    await page.fill("#b-text", "SELECT * FROM keys()"); await state("This is shown when it is run."); await page.fill("#b-text", "SELECT * FROM 'nope.csv'"); await state("No files found"); await page.fill("#b-text", "SELECT who FROM 'people.csv'"); await state(/^Preview/);
    // Each database has its own.
    await page.selectOption("#db", "3"); await page.click('a[href="#sql"]'); await ask("SELECT key, items FROM keys()", "far"); await state(/^1 row /); await page.locator("#b-tree li", { hasText: "far" }).waitFor(); await page.selectOption("#db", "0");

    // Many of them, and long ones.
    await page.evaluate(() => { const v = Array.from({ length: 30000 }, (_, i) => ["HSET", "many:" + i, "n", String(i), "t", "x".repeat(i % 50)]); return fetch("/pipeline", { method: "POST", headers: {}, body: JSON.stringify([...v, ["SET", "long", "y".repeat(3e6)]]) }).then((r) => r.json()).then(() => {}); });
    eq((await here("SELECT count(*), sum(n), max(length(t)) FROM hashes('many:*')")).rows, [[30000, String(29999 * 15000), 49]]); eq((await here("SELECT length(value) FROM strings('long')")).rows, [[3000000]]); eq((await here("SELECT n FROM hashes('many:*') LIMIT 10")).rows.length, 10);
  } finally { await browser.close(); files.close(); server.kill(); rmSync(home, { recursive: true, force: true }); }
  eq(wrong, []);
  console.log("page_keys.js: ok");
})().catch((e) => { console.error(e); process.exit(1); });
