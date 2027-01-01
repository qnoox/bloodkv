// The playground in a real browser: the dashboard with the engine inside, as WebAssembly.
//   node tests/embed/playground.js build/playground
const { chromium } = require("playwright");
const { createServer } = require("node:http"), { readFileSync } = require("node:fs"), assert = require("node:assert"), { strictEqual: eq, match } = assert;
const TYPES = { html: "text/html", js: "text/javascript", mjs: "text/javascript", css: "text/css", svg: "image/svg+xml", wasm: "application/wasm" };

(async () => {
  const wrong = [];
  const files = createServer((q, a) => {
    const f = q.url === "/kv/" ? "index.html" : q.url.replace(/^\/kv\//, "");
    try { const d = readFileSync(`${process.argv[2]}/${f}`); a.setHeader("Content-Type", TYPES[f.split(".").pop()] ?? "application/octet-stream"); a.end(d); } catch { wrong.push(q.url); a.writeHead(404).end(); }
  });
  const asked = [], big = Buffer.from("id,v\n" + Array.from({ length: 100000 }, (_, i) => `${i},${i * 3}\n`).join(""));
  const web = createServer((q, a) => {
    const [, how, name] = q.url.split("/"), r = /bytes=(\d+)-(\d+)/.exec(q.headers.range ?? "");
    if (how !== "closed") a.setHeader("Access-Control-Allow-Origin", "*");
    a.setHeader("Access-Control-Allow-Headers", "range");
    if (q.method === "OPTIONS") return a.end();
    if (name !== "big.csv") return a.writeHead(404).end();
    if (how === "parts") { asked.push(q.headers.range); a.setHeader("Access-Control-Expose-Headers", "content-range"); }
    if (!r) return a.end(big);
    const d = big.subarray(+r[1], +r[2] + 1);
    a.writeHead(206, { "Content-Range": `bytes ${r[1]}-${+r[1] + d.length - 1}/${big.length}` }); a.end(d);
  });
  await new Promise((f) => files.listen(0, "127.0.0.1", f)); await new Promise((f) => web.listen(0, "127.0.0.1", f));
  const browser = await chromium.launch(), tabs = await browser.newContext(), page = await tabs.newPage();
  page.on("pageerror", (e) => wrong.push(e.message)); page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  try {
    const at = `http://127.0.0.1:${files.address().port}/kv/`; // not at the root, as on GitHub Pages
    // What others see when somebody shares the link: all of it in the page as it comes, with whole addresses.
    const html = await (await fetch(at)).text(), here = "https://qnoox.github.io/bloodkv/", text = "A Redis-compatible store with time travel and SQL, running in this page. Nothing to install.";
    const tag = (name) => new RegExp(`<meta (?:name|property)="${name}" content="([^"]*)">`).exec(html)?.[1];
    eq(JSON.stringify(["description", "og:title", "og:description", "og:url", "og:image", "og:image:width", "og:image:height", "twitter:card"].map(tag)), JSON.stringify([text, "BloodKV in your browser", text, here, here + "social.png", "1280", "640", "summary_large_image"]));
    const picture = Buffer.from(await (await fetch(at + tag("og:image").slice(here.length))).arrayBuffer());
    eq([picture.toString("latin1", 1, 4), picture.readUInt32BE(16), picture.readUInt32BE(20), picture.length < 1e6].join(), "PNG,1280,640,true");

    await page.goto(at);
    await page.click('button[data-key="user:1001"]');
    await page.click(".past li:nth-child(3) button");
    match(await page.locator("#view").innerText(), /"visits": 4/);
    await page.getByRole("button", { name: "Bring this back" }).click();
    await page.locator(".past li", { hasText: "RESTORE" }).waitFor();

    await page.click('a[href="#console"]');
    const ask = async (line, want) => {
      const n = await page.locator("#out > *").count();
      await page.fill("#line", line); await page.press("#line", "Enter");
      await page.waitForFunction((n) => document.querySelectorAll("#out > *").length >= n + 2, n);
      match((await page.locator("#out > *").last().innerText()).trim(), want);
    };
    await ask("JSON.GET user:1001 $.plan", /^\["pro"\]$/);
    await ask("SET hello there", /^OK$/);
    await ask("ASOF -10m GET hello", /nil/);
    await ask("FLUSHALL", /^OK$/);
    await ask("DBSIZE", /0$/);
    await ask("REVERT user:1001 " + (Date.now() - 60000), /^OK$/);
    await ask("SET late x PX 50", /^OK$/); await page.waitForTimeout(60); await ask("EXISTS late", /0$/);
    await ask("REVERT late " + (Date.now() - 1e7), /^OK$/); const made = await page.evaluate(async () => String((await run("HISTORY", "late", "WITHIDS"))[0][0]));
    await ask("REVERT late " + made, /^OK, without an expiry: the old one has passed$/); await ask("TTL late", /-1$/); await ask("DEL late", /1$/);
    await ask("LOCK door ann 600000", /\d$/); const anns = await page.evaluate(async () => String((await run("HISTORY", "door", "WITHIDS"))[0][0])); await ask("UNLOCK door ann", /1$/); await ask("LOCK door ben 600000", /\d$/);
    await ask("REVERT door " + anns, /^\(error\) ERR somebody holds this lock now, and REVERT does not take it from them/); await ask("DEL door", /1$/);
    await ask("SET mine 1", /^OK$/);
    await ask("NONSENSE", /unknown command/);
    await ask("HELP hget", /^HGET key field\n/);

    // What is typed between MULTI and EXEC is a transaction. What the page itself asks meanwhile is not, and goes on.
    const beats = async () => { const n = await page.evaluate("samples.length"); await page.waitForFunction((n) => samples.length > n + 1, n); eq(await page.locator("#trouble").isVisible(), false); };
    const type = async (...lines) => { for (const [line, want] of lines) await ask(line, want); }, OK = /^OK$/, QUEUED = /^QUEUED$/;
    const look = async (value) => { await page.click('a[href="#keys"]'); await page.click('button[data-key="mine"]'); await page.locator("#view pre", { hasText: value }).waitFor(); }, back = () => page.click('a[href="#console"]');
    await type(["MULTI", OK], ["SET mine 2", QUEUED], ["GET mine", QUEUED], ["LPUSH mine x", QUEUED], ["INFO", QUEUED], ["CONFIG GET databases", QUEUED]);
    await beats(); await look(/^1$/); await back();
    await page.selectOption("#db", "3"); await back(); await ask("SET far 1", QUEUED); await page.selectOption("#db", "0"); await back();
    await ask("EXEC", /^1\) "OK"\n2\) "2"\n3\) \(error\) WRONGTYPE .*\n4\) "bloodkv_version:.*\n5\) 1\) "databases"\n   2\) "16"\n6\) "OK"$/);
    await type(["GET mine", /^2$/], ["EXISTS far", /0$/], ["EXEC", /EXEC without MULTI/], ["DISCARD", /DISCARD without MULTI/]);
    await page.selectOption("#db", "3"); await back(); await type(["GET far", /^1$/], ["DEL far", /1$/]); await page.selectOption("#db", "0"); await back();
    await type(["MULTI", OK], ["SET mine 3", QUEUED], ["DISCARD", OK], ["GET mine", /^2$/]);
    // One that the engine does not take spoils all of it.
    for (const [line, why] of [["NONSENSE", /unknown command/], ["GET", /wrong number/], ["MULTI", /can not be nested/], ["SELECT 1", /chosen at the top of the page, now 0$/]]) await type(["MULTI", OK], ["SET mine 3", QUEUED], [line, why], ["EXEC", /EXECABORT/], ["GET mine", /^2$/]);
    // WATCH sees what is changed in the console and in the rest of the page, and nothing else.
    await type(["WATCH mine", OK], ["GET mine", /^2$/]); await beats(); await type(["MULTI", OK], ["WATCH mine", /not allowed inside a transaction/], ["INCR mine", QUEUED], ["EXEC", /^1\) \(integer\) 3$/]);
    await type(["WATCH mine", OK], ["SET mine 3", OK], ["MULTI", OK], ["INCR mine", QUEUED], ["EXEC", /^\(nil\)$/], ["MULTI", OK], ["INCR mine", QUEUED], ["EXEC", /^1\) \(integer\) 4$/]);
    await type(["WATCH none mine", OK], ["MULTI", OK], ["SET mine lost", QUEUED]); await look(/^4$/); await page.click("#view >> text=Edit"); await page.fill("textarea", "5"); await page.click("text=Save"); await page.locator("#view pre", { hasText: /^5$/ }).waitFor(); await back();
    await type(["EXEC", /^\(nil\)$/], ["WATCH mine", OK], ["SET mine 6", OK], ["UNWATCH", OK], ["MULTI", OK], ["UNWATCH", QUEUED], ["EXEC", /^1\) "OK"$/]);
    await type(["SET mine 6 PX 200", OK], ["WATCH mine", OK]); await page.waitForTimeout(250); await type(["MULTI", OK], ["SET mine lost", QUEUED], ["EXEC", /^\(nil\)$/], ["SET mine 1", OK]);
    await type(["SELECT 1", /^\(error\) SELECT does nothing here: .* now 0$/], ["HELLO 3", /needs a connection that lasts/], ["DBSIZE", /1$/]); await beats();

    // Files are asked by the engine in the page.
    await page.click('a[href="#sql"]');
    await page.click("#b-run"); await page.locator("#b-state", { hasText: /^Write a question first, or pick an example below\.$/ }).waitFor(); await page.locator("#b-got .hello li button").first().waitFor();
    await page.setInputFiles("#b-file", { name: "people.csv", mimeType: "text/csv", buffer: Buffer.from("name,age\nAna,41\nBo,1\n") });
    await page.locator("#b-tree", { hasText: "people.csv" }).waitFor();
    await page.click('#b-tabs button[aria-label="New query"]');
    await page.fill("#b-text", "SELECT sum(age) AS years FROM 'people.csv'"); await page.press("#b-text", "Control+Enter");
    await page.locator("#b-got", { hasText: "42" }).waitFor();
    // Boards filter without a server, too.
    const bar = { kind: "bar", x: 0, y: [1], by: -1 }, figure = (t) => page.locator("#b-board .figure", { hasText: new RegExp(`^${t}$`) }).waitFor();
    await page.setInputFiles("#b-file", { name: "people.board.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({ bloodkv: "board", name: "People", tiles: [{ title: "Each", query: "SELECT name, age FROM 'people.csv'", look: "plot", plot: bar }, { title: "All", query: "SELECT sum(age) AS years FROM 'people.csv'" }] })) });
    await figure(42); await page.locator('#b-board [aria-label="Ana: 41"]').click(); await figure(41); await page.locator("#board-only button").click(); await figure(42);
    await page.click('#b-tabs button[aria-label="Close People"]'); await page.locator("#b-text").waitFor();

    // The database of an app, first without the file that has its newest changes.
    const [db, log] = require("./app.js"), give = (...v) => page.setInputFiles("#b-file", v.map(([name, buffer]) => ({ name, mimeType: "", buffer })));
    await give(["app.db", db]);
    await page.locator("#b-got", { hasText: "users" }).waitFor();
    match(await page.locator("#b-text").inputValue(), /^-- If there is a file app\.db-wal beside this one/);
    await give(["app.db-wal", log], ["app.db", db]);
    await page.locator("#b-got", { hasText: "orders" }).waitFor();

    // So are files on the web: in parts where the other side says how long they are, and as a whole where it does not.
    const question = async (q, want) => { await page.fill("#b-text", q); await page.press("#b-text", "Control+Enter"); await page.locator("#b-got", { hasText: want }).waitFor(); };
    const far = `http://127.0.0.1:${web.address().port}`;
    await question(`SELECT count(*) AS n, sum(v)::BIGINT AS s FROM '${far}/parts/big.csv'`, String(3 * 99999 * 50000));
    assert(asked.length > 2 && asked.every((x) => /^bytes=\d+-\d+$/.test(x)), asked.join(" "));
    await question(`SELECT count(*) AS n, sum(v)::BIGINT + 1 AS s FROM '${far}/quiet/big.csv'`, String(3 * 99999 * 50000 + 1)); // not what is there already
    await question(`SELECT * FROM '${far}/closed/big.csv'`, "does not let pages read it");
    await question(`SELECT * FROM '${far}/parts/none.csv'`, "not found");
    await question("SELECT key, type FROM keys()", "mine");
    wrong.splice(0, wrong.length, ...wrong.filter((x) => !/CORS policy|ERR_FAILED|status of 404/.test(x)));

    await page.click('a[href="#activity"]');
    await page.locator("#commands td", { hasText: "PTTL" }).waitFor();
    eq(await page.locator("#trouble").isVisible(), false);

    // After a reload all of it is there again, the past included. A transaction that was open is gone, as with a connection that ended.
    await back(); await type(["MULTI", OK], ["SET mine lost", QUEUED]);
    await page.goto("about:blank"); await page.goto(at);
    await look(/^1$/);
    await page.locator(".past li", { hasText: "FLUSHALL" }).waitFor();
    await back(); await type(["EXEC", /EXEC without MULTI/], ["GET mine", /^1$/]); await page.click('a[href="#keys"]');
    eq(await page.locator("button[data-key]").count(), 1);
    // A second tab does not get in the way of the first.
    const second = await tabs.newPage();
    await second.goto(at); await second.locator('button[data-key="greeting"]').waitFor(); await second.close();

    // The same without the dashboard around it.
    const said = await page.evaluate(async () => {
      const { open } = await import("./bloodkv.mjs"), out = [], fails = (p) => p.then(() => "fine", (e) => e.message);
      let db = await open({ name: "a" });
      for (let i = 0; i < 3000; i++) db("SET", "k" + i, "v".repeat(i));
      out.push(await fails(open({ name: "a" })));
      db("DEL", "k7"); await db.close();
      db = await open({ name: "a" });
      out.push(db("DBSIZE"), db("STRLEN", "k2999"), db("HISTORY", "k7").length);
      // The page dies without closing anything: what `sync` promised is there.
      db("SET", "late", 1); await db.sync();
      // Without locks the last one to open it is the one who may write.
      Object.defineProperty(navigator, "locks", { value: undefined, configurable: true });
      const quiet = { onerror() { } }, b = await open({ name: "b", ...quiet }); b("SET", "x", 1); await b.sync();
      const c = await open({ name: "b", ...quiet }); out.push(c("GET", "x")); c("SET", "x", 2); await c.sync();
      b("SET", "x", 3); out.push(await fails(b.sync())); await c.close();
      const d = await open({ name: "b" }); out.push(d("GET", "x")); await d.close();
      return out;
    });
    eq(JSON.stringify(said), JSON.stringify(['"a" is open already, maybe in another tab', 2999, 2999, 2, "1", '"b" was opened elsewhere, and is only kept there now', "2"]));
    await page.goto("about:blank"); await page.goto(at);
    eq(await page.evaluate(async () => { const db = await (await import("./bloodkv.mjs")).open({ name: "a" }); return db("GET", "late") + db("DBSIZE"); }), "13000");
    eq(wrong.join("\n"), "");
  } catch (e) {
    console.error(["what the page says:", ...wrong, await page.locator("body").innerText().catch(() => "")].join("\n").slice(0, 3000));
    throw e;
  } finally { await browser.close(); files.close(); web.close(); }
  console.log("playground.js: ok");
})().catch((e) => { console.error(e); process.exit(1); });
