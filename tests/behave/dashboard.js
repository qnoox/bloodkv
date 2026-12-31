// The dashboard in a real browser: node dashboard.js PORT PASSWORD, and for one of the parts in `apart` its name and what it needs (run by dashboard.py)
const { chromium } = require("playwright"), fs = require("node:fs");
const [port, password, part, ...more] = process.argv.slice(2), at = `http://127.0.0.1:${port}`;
const checks = []; let page;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); checks.push(what); };

const apart = {
  /** A disk that is full: `hog` is the file that fills it. */
  async full({ p, seen, cmd, fits }, hog) {
    const red = () => p.locator("#trouble").innerText(), full = /^MISCONF Errors writing to the log: .*No space left on device$/;
    await p.goto(at); await seen("#list-note", /^\d+ keys/);
    eq([full.test(await red()), full.test((await cmd("PING")).error), await p.locator("#login").isVisible()], [true, true, false], "with a full disk the page says so, and shows the keys");
    await p.fill("#pattern", "greeting"); await seen("#list-note", "1 key"); await p.click('[data-key="greeting"]'); await seen("#view pre", "hello"); await seen(".past .did", "hello");
    await p.locator(".past li button").last().click(); await seen(".then", "As it was"); await seen("#view pre", "hi");
    eq(full.test(await red()), true, "a key and its past can be read, and the red line stays");
    await p.click("text=Bring this back"); await p.waitForTimeout(200);
    eq([full.test(await red()), (await cmd("GET", "greeting")).result], [true, "hello"], "nothing changes");
    await p.click('a[href="#sql"]'); await p.fill("#b-text", "SELECT key, type FROM keys('greeting')"); await p.press("#b-text", "Control+Enter"); await seen("#b-got", "string");
    await p.click('a[href="#console"]'); await p.locator("#line").waitFor();
    for (const [l, a] of [["GET greeting", "hello"], ["SET greeting no", "(error) MISCONF"]]) { await p.fill("#line", l); await p.press("#line", "Enter"); await seen("#out div", a); }
    await p.locator("#line").pressSequentially("hge"); await seen("#hints button", "HGETALL");
    await p.click('a[href="#activity"]'); await p.locator("svg.plot").nth(3).waitFor(); await seen("#commands td", "SET"); await seen("#clients td", "default");
    eq(full.test(await red()), true, "SQL, the console and the activity work, too");
    await p.setViewportSize({ width: 360, height: 700 });
    for (const s of ["keys", "sql", "console", "activity"]) { await p.click(`a[href="#${s}"]`); await p.locator("#" + s).waitFor(); eq([await fits(), full.test(await red())], [true, true], `${s} fits a phone with the red line`); }
    await p.evaluate(() => trouble(new Error("/volumes/" + "f".repeat(64)))); eq(await fits(), true, "and so does a long path in it"); await p.evaluate(() => trouble(null));
    await p.click('a[href="#keys"]'); await p.locator('[data-key="greeting"]').waitFor();
    fs.rmSync(hog); await p.locator("#trouble").waitFor({ state: "hidden" });
    await p.click("#new"); await p.fill('input[aria-label="Name of the key"]', "room"); await p.fill("textarea", "again"); await p.click("text=Save"); await seen("#view pre", "again");
    eq((await cmd("GET", "room")).result, "again", "with room the red line leaves by itself, and keys can be changed");
    try { for (const f = fs.openSync(hog, "w"); ;) fs.writeSync(f, Buffer.alloc(4096)); } catch { }
    while (!(await cmd("SET", "filler", "x".repeat(3000))).error); await seen("#trouble", full);
    checks.push("and it comes while one is looking");
  },

  /** Users that lack a right the page asks for. */
  async rights({ p, seen, cmd, fits }) {
    await cmd("MSET", "app:1", "mine", "other", "not mine");
    const user = async (name, ...may) => { const r = await cmd("ACL", "SETUSER", name, "reset", "on", ">" + name, ...may); eq(r.result, "OK", `a user ${may.join(" ") || "without any right"}`); };
    const enter = async (name, pass = name) => { await p.fill("#user", name); await p.fill("#pass", pass); await p.press("#pass", "Enter"); }, leave = async () => { await p.click('a[href="#keys"]'); await p.click("#leave"); await p.locator("#login").waitFor(); };
    const keys = async (n) => { await seen("#list-note", `${n} keys`); await p.click('[data-key="app:1"]'); await seen("#view pre", "mine"); }, fine = async (what) => eq([await p.locator("#trouble").isVisible(), await p.locator("#login").isVisible()], [false, false], what);
    const go = (s) => p.click(`a[href="#${s}"]`), pulse = () => p.locator("#p-mem").innerText();
    await p.goto(at); await p.locator("#login").waitFor();

    await user("looker", "~*", "+@read", "+info", "+config|get");
    await enter("looker", "not it"); await seen("#wrong", /password/i); eq(await p.locator("#keys").isVisible(), false, "a wrong password shows nothing");
    await enter("looker"); await keys(2); await seen("#p-mem", /B$/); await fine("a user without PING gets in");
    await go("activity"); await p.locator("svg.plot").nth(3).waitFor(); await seen("#slow", "This user may not run SLOWLOG GET."); await seen("#clients", "This user may not run CLIENT LIST."); await go("console"); await seen("#hints", "This user may not run COMMAND DOCS.");
    await p.fill("#line", "HELP"); await p.press("#line", "Enter"); await seen("#out .bad", "No help here: This user may not run COMMAND DOCS.");
    await fine("and learns what else is kept back");
    await cmd("ACL", "SETUSER", "looker", "resetpass", ">another"); await seen("#wrong", /password/i);
    eq(await p.locator("main > section:visible").count(), 0, "a password that is over leads to the login");

    await user("blind", "~*", "+@all", "-info"); await enter("blind"); await go("keys"); await keys(2); eq(await pulse(), "–", "without INFO the numbers at the top are missing");
    await go("activity"); await seen("#charts", "This user may not run INFO."); await seen("#commands", "This user may not run INFO."); await seen("#clients td", "blind"); await seen("#slow", "None so far."); await p.check("#as-table"); await seen("#charts", "This user may not run INFO."); await p.uncheck("#as-table");
    await cmd("ACL", "LOG", "RESET"); await p.waitForTimeout(2500); eq((await cmd("ACL", "LOG")).result, [], "it is not asked for again every second"); await fine("the rest works"); await leave();

    await user("unsure", "~*", "+@all", "-config|get"); await enter("unsure"); await keys(2); await fine("a user without CONFIG GET gets in");
    eq([await p.locator("#db option").count(), /^This user may not run CONFIG GET\. /.test(await p.getAttribute("#db", "title"))], [16, true], "how many databases there are is a guess, and it says so");
    await p.selectOption("#db", "9"); await seen("#trouble", "there are only 4 databases"); eq(await p.locator("#list button").count(), 0, "a database that is not there shows no keys");
    await p.reload(); await keys(2); eq(await p.inputValue("#db"), "0", "and the page does not get stuck there"); await fine("nor says anything is wrong"); await leave();

    await user("lost", "~*", "+@all", "-scan"); await enter("lost"); await seen("#view", "This user may not run SCAN, which lists the keys."); await seen("#list-note", "The keys cannot be listed"); await seen("#p-mem", /B$/); await fine("a user without SCAN gets in");
    await go("console"); await p.fill("#line", "GET app:1"); await p.press("#line", "Enter"); await seen("#out div", "mine"); await go("activity"); await p.locator("svg.plot").nth(3).waitFor(); await leave();

    await user("part", "~app:*", "+@all"); await enter("part"); await keys(2); eq(await p.locator('[data-key="other"] .kind').innerText(), "?", "a key that this user may not read has no type");
    await p.click('[data-key="other"]'); await seen("#view", "This user may not read this key."); eq(await p.locator("#view button").count(), 0, "and nothing to press"); await fine("but nothing is wrong"); await leave();

    await user("poor", "~*", "+scan", "+type"); await enter("poor"); await p.click('[data-key="app:1"]'); await seen("#view", "This user may not run STRLEN."); await seen(".past", "This user may not run HISTORY."); await fine("what is missing of a key is said beside it"); await leave();

    await user("nobody"); await enter("nobody"); await seen("#view", "This user may not run SCAN"); await go("activity"); await seen("#charts", "This user may not run INFO."); await seen("#clients", "This user may not run CLIENT LIST."); await go("sql"); await p.locator("#b-text").waitFor(); await go("console"); await seen("#hints", "This user may not run COMMAND DOCS.");
    await fine("and one who may do nothing at all sees that"); await p.setViewportSize({ width: 360, height: 700 });
    for (const s of ["keys", "console", "activity"]) { await go(s); eq(await fits(), true, `${s} of that user fits a phone`); }
  },
};

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 } }), wrong = [];
  page = p;
  p.setDefaultTimeout(5000);
  p.on("pageerror", (e) => wrong.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !(part ? /status of 40[013]/ : /status of 40[01]/).test(m.text())) wrong.push(m.text()); });
  const seen = (s, t) => p.locator(s, { hasText: t }).first().waitFor();
  const cmd = async (...c) => (await (await fetch(at, { method: "POST", body: JSON.stringify(c), headers: { Authorization: `Bearer ${password}` } })).json()).result;

  const fits = () => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  if (part) {
    const say = async (...c) => (await fetch(at, { method: "POST", body: JSON.stringify(c), headers: password ? { Authorization: `Bearer ${password}` } : {} })).json();
    await apart[part]({ p, seen, cmd: say, fits }, ...more);
    eq(wrong, [], "the browser has nothing to complain about"); await b.close(); console.log(`${checks.length} checks`); return;
  }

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

  // Each answer as its parts: a table as its rows, all else as text.
  const answer = async (l) => {
    const n = await p.locator("#out > *").count();
    await p.fill("#line", l); await p.press("#line", "Enter"); await p.waitForFunction((n) => document.querySelectorAll("#out > *").length > n + 1, n);
    return p.evaluate((n) => [...document.querySelectorAll("#out > *")].slice(n + 1).map((e) => (e.querySelector("table") ? [...e.querySelectorAll("tr")].map((r) => [...r.cells].map((c) => [...c.children].map((x) => x.textContent).join(" "))) : e.innerText.trim())), n);
  };
  eq(await answer('SQL "SELECT 1 AS a"'), [[["a integer"], ["1"]]], "an answer to SQL is a table");
  eq(await answer(`SQL "SELECT NULL AS n, 'NULL' AS t, ['x', NULL, 'NULL', 'a, b', ' '] AS l, {x: 1, y: {z: NULL}} AS s, MAP{'2': 'b', '1': 'a'} AS m, 9007199254740993 AS big, 1.50::DECIMAL(5,2) AS d, true AS b, '<b>x</b>' AS h"`).then((x) => x[0][1]),
    ["NULL", "NULL", "[x, NULL, 'NULL', 'a, b', ' ']", "{'x': 1, 'y': {'z': NULL}}", "{'2': b, '1': a}", "9007199254740993", "1.50", "true", "<b>x</b>"], "with NULL and nested values, and every digit");
  eq(await p.locator("#out table").last().locator(".null").count(), 1, "NULL does not look like the word");
  eq([await answer('SQL "SELECT 1 AS a WHERE false"'), await answer('SQL "CREATE TEMP TABLE here(a INT)"'), (await answer('SQL "EXPLAIN SELECT 1"'))[0].split("\n")[0]], [[[["a integer"]], "0 rows"], ["OK"], "PROJECTION  (~1 rows)"], "no rows, nothing to say, and a plan");
  const [long, note] = await answer('SQL "SELECT range AS i, repeat(\'wide \', 9) AS a, repeat(\'wide \', 9) AS b, repeat(\'wide \', 9) AS c, repeat(\'wide\', 90) AS d FROM range(1300)"');
  eq([long.length, long.at(-1)[0], note.split("\n")[0]], [41, "39", "40 of 1,300 rows, 1,260 more"], "a long answer is cut and says so");
  await p.click("#out .rest button"); await seen("#out .rest", "540 of 1,300 rows, 760 more"); await p.click("#out .rest button"); await p.click("#out .rest button"); await p.locator("#out .rest button").waitFor({ state: "detached" });
  eq([await p.locator("#out table").last().locator("tr").count(), await p.locator("#out .rest").last().innerText()], [1301, "1,300 rows"], "all of it is there");
  const slides = () => p.evaluate(() => { const x = [...document.querySelectorAll("#out .scroll")].at(-1), o = document.getElementById("out"); return [x.scrollWidth > x.clientWidth, o.scrollWidth <= o.clientWidth]; });
  eq([await slides(), await fits()], [[true, true], true], "a wide one scrolls by itself");
  const all = await answer("HELP");
  eq([all[0].startsWith("string\n"), all.some((x) => /^hash\n.*HGETALL/.test(x)), await answer("help hget")], [true, true, ["HGET key field\nReturns the value of a field in a hash."]], "HELP knows all commands, and each of them");
  eq([await answer("help config get").then((x) => x[0].split("\n")[0]), await answer("help config").then((x) => x.length > 4), await answer("help nothing")], ["CONFIG GET parameter [parameter ...]", true, ["There is no command called NOTHING."]], "their parts, too");
  eq([await answer("select 3"), await answer("MULTI").then((x) => /needs a connection that lasts/.test(x[0])), await p.inputValue("#db")], [["(error) SELECT does nothing here: the console uses the database chosen at the top of the page, now 0"], true, "0"], "SELECT names the choice, and a transaction needs a connection");
  eq(await answer("INCRBY huge 9007199254740993"), ["(integer) 9007199254740993"], "a large number keeps its digits");

  await p.click('a[href="#activity"]'); await p.locator("svg.plot").nth(3).waitFor(); await seen("#commands td", "XADD"); await seen("#clients td", "default");
  await p.locator("svg.plot").first().hover(); await p.locator("#tip").waitFor(); await p.check("#as-table"); await seen("#samples th", "Memory"); await p.uncheck("#as-table");
  checks.push("activity shows charts, commands and clients");
  await p.setViewportSize({ width: 360, height: 700 });
  for (const s of ["keys", "console", "activity"]) { await p.click(`a[href="#${s}"]`); await p.locator("#" + s).waitFor(); eq(await fits(), true, `${s} fits a phone`); if (s === "console") eq(await slides(), [true, true], "and its tables scroll by themselves"); }
  await p.click("#leave"); await p.locator("#login").waitFor();
  eq(wrong, [], "the browser has nothing to complain about");
  await b.close();
  console.log(`${checks.length} checks`);
})().catch(async (e) => {
  console.error(e.message.split("\n").slice(0, 12).join("\n"), "\nafter:", checks.at(-1), "\npage:", (await page?.innerText("body").catch(() => ""))?.slice(0, 1500));
  process.exit(1);
});
