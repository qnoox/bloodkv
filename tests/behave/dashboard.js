// The dashboard in a real browser: node dashboard.js PORT PASSWORD (run by dashboard.py)
const { chromium } = require("playwright");
const [port, password] = process.argv.slice(2), at = `http://127.0.0.1:${port}`;
const checks = []; let page;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); checks.push(what); };

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 } }), wrong = [];
  page = p;
  p.setDefaultTimeout(5000);
  p.on("pageerror", (e) => wrong.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/status of 40[01]/.test(m.text())) wrong.push(m.text()); });
  const seen = (s, t) => p.locator(s, { hasText: t }).first().waitFor();
  const cmd = async (...c) => (await (await fetch(at, { method: "POST", body: JSON.stringify(c), headers: { Authorization: `Bearer ${password}` } })).json()).result;

  await p.goto(at);
  await p.fill("#pass", "not it"); await p.press("#pass", "Enter"); await seen("#wrong", /password/i);
  eq(await p.locator("#keys").isVisible(), false, "a wrong password shows nothing");
  await p.fill("#pass", password); await p.press("#pass", "Enter"); await seen("#view", "This database is empty");
  checks.push("the right password shows an empty database");

  await p.click("#new"); await p.fill('input[aria-label="Name of the key"]', "greeting"); await p.fill("textarea", "hello"); await p.click("text=Save"); await seen("#view pre", "hello");
  await p.click("#view >> text=Edit"); await p.fill("textarea", "<b>bye</b>"); await p.click("text=Save"); await seen("#view pre", "<b>bye</b>");
  eq(await cmd("GET", "greeting"), "<b>bye</b>", "a key can be made and changed; markup stays text");
  await p.locator(".past li button").last().click(); await seen(".then", "As it was"); await seen("#view pre", "hello");
  await p.click("text=Bring this back"); await p.locator(".then").waitFor({ state: "detached" });
  eq(await cmd("GET", "greeting"), "hello", "the timeline brings an old value back");

  await cmd("HSET", "user:1", "name", "Ada", "born", "1815"); await cmd("RPUSH", "line", "a", "b"); await cmd("ZADD", "score", "1.5", "x"); await cmd("SADD", "tags", "t"); await cmd("XADD", "log", "1-1", "k", "v"); await cmd("JSON.SET", "doc", "$", '{"a":[1,2]}');
  await cmd("SET", "bytes\u0001", "x"); await cmd("SET", "soon", "x", "EX", "90");
  await p.press("#pattern", "Enter"); await seen("#list-note", "9 keys");
  const shown = {};
  for (const [k, t] of [["user:1", "Ada"], ["line", "b"], ["score", "1.5"], ["tags", "t"], ["log", "k=v"], ["doc", '"a"'], ["soon", "x"]]) { await p.click(`[data-key="${k}"]`); await seen("#view h1", k); await seen("#view td, #view pre", t); shown[k] = await p.locator("#view .facts span").first().innerText(); }
  eq(shown, { "user:1": "hash", line: "list", score: "sorted set", tags: "set", log: "stream", doc: "JSON", soon: "text" }, "every type shows");
  await seen("#view .facts", /expires in (90|8\d) s/);
  await p.click("#view .facts >> text=expires in"); await p.fill(".expiry input", "5000"); await p.press(".expiry input", "Enter"); await seen("#view .facts", "expires in 1.4 h");
  eq((await cmd("TTL", "soon")) > 4900, true, "a key can be told to expire");
  await p.click("#view .facts >> text=expires in"); await p.press(".expiry input", "Escape"); await seen("#view .facts button", "expires in 1.4 h");
  await p.click("#view .facts >> text=expires in"); await p.click(".expiry >> text=Never"); await seen("#view .facts", "never expires");
  eq(await cmd("TTL", "soon"), -1, "and to stay");
  await p.click('[data-key="user:1"]'); await seen("#view h1", "user:1");
  await p.fill('input[aria-label="New field"]', "died"); await p.fill('input[aria-label="New value"]', "1852"); await p.click("#view .add >> text=Add"); await seen("#view td", "1852");
  await p.click('button[aria-label="Remove born"]'); await p.locator("#view td", { hasText: "1815" }).waitFor({ state: "detached" });
  eq(await cmd("HGETALL", "user:1"), ["name", "Ada", "died", "1852"], "fields can be added and removed");
  await p.fill("#pattern", "user"); await seen("#list-note", "1 key"); await p.fill("#pattern", ""); await seen("#list-note", "9 keys");
  await p.click('[data-key="line"]'); await seen("#view h1", "line"); await p.click("#view >> text=Delete"); await seen("#view", "This key is gone, but its past is still here.");
  eq(await cmd("EXISTS", "line"), 0, "a key can be deleted, and its past stays");

  // Job queues and locks. Each step has a time of its own, so that the timeline can be asked for it.
  const pick = async (k) => { await p.click(`[data-key="${k}"]`); await seen("#view h1", k); }, cells = async (s = "#view tbody tr") => (await p.evaluate((s) => [...document.querySelectorAll(s)].map((e) => e.innerText), s)).map((x) => x.split("\t").map((y) => y.trim()).filter(Boolean));
  const step = async (...c) => { await cmd(...c); await p.waitForTimeout(3); };
  await step("QPUSH", "mail", "to ann", "ID", "j1", "RETRIES", "0"); await step("QPOP", "mail"); await step("QNACK", "mail", "j1"); await step("QPUSH", "mail", "to bob", "ID", "j2"); await step("QPOP", "mail", "VISIBILITY", "3500000");
  await step("QPUSH", "mail", "to cem", "ID", "j3", "DELAY", "7000000"); await step("QPUSH", "mail", "to dee", "ID", "j4"); const token = await cmd("LOCK", "door", "alice", "600000");
  await p.press("#pattern", "Enter"); await seen("#list-note", "10 keys");
  await pick("mail"); await seen("#view td", "to ann");
  eq(await cells(), [["ready", "to dee", "j4", "0"], ["delayed", "to cem", "j3", "0", "1.9 h"], ["active", "to bob", "j2", "1", "58 min"], ["dead", "to ann", "j1", "1", "Retry"]], "a queue shows its jobs");
  eq(await p.locator("#view .facts").allInnerTexts().then((x) => x.map((y) => y.split("\n").filter((z) => !/memory/.test(z)))), [["job queue", "4 jobs", "never expires"], ["1 ready", "1 delayed", "1 active", "1 dead", "0 done", "Retry the dead"]], "and how many there are");
  await p.click('button[aria-label="Retry j1"]'); await seen("#view .facts", "0 dead"); eq(await cmd("QPOP", "mail", "COUNT", "5"), [["j1", "to ann", 1], ["j4", "to dee", 1]], "a dead job gets another go");
  await p.fill('input[aria-label="New job"]', "to eve"); await p.click("#view .add >> text=Add"); await seen("#view td", "to eve");
  await p.locator(".past li button").last().click(); await seen(".then", "As it was"); await seen("#view .facts", "1 ready");
  eq(await cells(), [["ready", "to ann", "j1", "0"]], "a queue as it was");
  // Two changes in one millisecond, each with a state of its own.
  let quick, both;
  for (let i = 0; !both; i++) {
    quick = "quick" + i;
    await fetch(at + "/pipeline", { method: "POST", body: JSON.stringify([["QPUSH", quick, "to fay", "ID", "j1"], ["QPOP", quick]]), headers: { Authorization: `Bearer ${password}` } });
    const [[a], [b]] = await cmd("HISTORY", quick); both = a === b;
    if (!both) await cmd("DEL", quick);
  }
  await p.press("#pattern", "Enter"); await pick(quick); await seen("#view .facts", "1 active");
  await p.locator(".past li button").last().click(); await seen(".then", "As it was"); await seen("#view .facts", "1 ready");
  eq(await cells(), [["ready", "to fay", "j1", "0"]], "between two changes in one millisecond");
  eq(await p.locator('.past li button[aria-current="true"]').allInnerTexts().then((x) => x.map((y) => /QPUSH/.test(y))), [true], "the timeline marks just that one");
  await p.locator(".past li button").nth(1).click(); await seen("#view .facts", "1 active"); await p.locator(".past li button").last().click(); await seen("#view .facts", "1 ready");
  await p.click("text=Bring this back"); await p.locator(".then").waitFor({ state: "detached" }); await seen("#view .facts", "1 ready");
  eq(await cmd("QPOP", quick), [["j1", "to fay", 1]], "and it can be brought back"); await cmd("DEL", quick); await p.press("#pattern", "Enter");
  await pick("door"); await seen("#view td", "alice");
  eq(await cells(), [["Held by", "alice"], ["Token", String(token)], ["Ends", "in 10 min"]], "a lock shows who holds it");

  // More entries than one page holds: 1,200, so 500, 1,000, and all of them.
  const many = Array.from({ length: 1200 }, (_, i) => i), name = (i) => "e" + i, sizes = async () => [await p.locator("#view tbody tr").count(), (await p.locator("#view .rest span").allInnerTexts())[0] || ""];
  await cmd("HSET", "big:hash", ...many.flatMap((i) => [name(i), String(i)])); await cmd("SADD", "big:set", ...many.map(name)); await cmd("RPUSH", "big:list", ...many.map(name)); await cmd("ZADD", "big:zset", ...many.flatMap((i) => [String(i), name(i)]));
  for (const i of many) await cmd("XADD", "big:stream", `1-${i + 1}`, "n", name(i));
  for (const i of many) await cmd("QPUSH", "big:jobs", name(i));
  await p.press("#pattern", "Enter"); await seen("#list-note", "16 keys");
  for (const [k, col] of [["hash", 0], ["set", 0], ["list", 1], ["zset", 1], ["stream", 1], ["jobs", 1]]) {
    await pick("big:" + k); const steps = [];
    for (;;) { const s = await sizes(); steps.push(s); if (!s[1]) break; await p.click("#view .rest button"); await p.waitForFunction((n) => document.querySelectorAll("#view tbody tr").length > n, s[0]); }
    const got = new Set((await cells()).map((r) => r[col].replace("n=", "")));
    eq([steps.length, steps[0][0] >= 500 && steps[0][0] < 600, / of 1,200$/.test(steps[0][1]), steps.at(-1), got.size], [3, true, true, [1200, ""], 1200], `every entry of a long ${k} can be seen`);
  }
  await pick("big:zset"); await p.click("#view .rest button"); await p.click('button[aria-label="Remove e700"]'); await seen("#view .rest", "1,000 of 1,199"); eq(await cmd("ZSCORE", "big:zset", "e700"), null, "removing an entry keeps the place");
  await p.locator(".past li button").nth(1).click(); await seen(".then", "As it was"); await p.click("#view .rest button"); await p.click("#view .rest button"); await p.locator("#view .rest").waitFor({ state: "detached" });
  eq((await sizes())[0], 1199, "the past has pages, too");

  await cmd("TS.CREATE", "temp"); await cmd("TS.MADD", ...many.flatMap((i) => ["temp", String(1e12 + i * 1000), String(i / 2)]));
  await p.press("#pattern", "Enter"); await seen("#list-note", "17 keys"); await pick("temp"); await seen("#view .facts", "1,200 items");
  await p.click("#view .rest button"); await seen("#view .rest", "1,000 of 1,200"); await p.click("#view .rest button"); await p.locator("#view .rest").waitFor({ state: "detached" });
  const ends = await cells(); eq([ends.length, ends[0][1], ends.at(-1)[1]], [1200, "599.5", "0"], "a time series shows its samples, the newest first");

  await p.click('a[href="#console"]'); await p.locator("#line").waitFor();
  const say = async (l, t) => { await p.fill("#line", l); await p.press("#line", "Enter"); await seen("#out div", t); };
  await say('SET "two words" "a\\nb"', "OK"); await say("LPUSH greeting x", "WRONGTYPE"); await say("ZRANGE score 0 -1", '1) "x"');
  await p.locator("#line").pressSequentially("hge"); await seen("#hints button", "HGETALL"); await p.press("#line", "Tab");
  eq(await p.inputValue("#line"), "HGET ", "Tab completes a command");
  await seen("#hints .usage", "key field"); await p.press("#line", "ArrowUp");
  eq(await p.inputValue("#line"), "ZRANGE score 0 -1", "arrow up brings the last line back");

  await p.click('a[href="#activity"]'); await p.locator("svg.plot").nth(3).waitFor(); await seen("#commands td", "XADD"); await seen("#clients td", "default");
  await p.locator("svg.plot").first().hover(); await p.locator("#tip").waitFor(); await p.check("#as-table"); await seen("#samples th", "Memory"); await p.uncheck("#as-table");
  checks.push("activity shows charts, commands and clients");
  await p.setViewportSize({ width: 360, height: 700 });
  for (const s of ["keys", "console", "activity"]) { await p.click(`a[href="#${s}"]`); await p.locator("#" + s).waitFor(); eq(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `${s} fits a phone`); }
  await p.click("#leave"); await p.locator("#login").waitFor();
  eq(wrong, [], "the browser has nothing to complain about");
  await b.close();
  console.log(`${checks.length} checks`);
})().catch(async (e) => {
  console.error(e.message.split("\n").slice(0, 12).join("\n"), "\nafter:", checks.at(-1), "\npage:", (await page?.innerText("body").catch(() => ""))?.slice(0, 1500));
  process.exit(1);
});
