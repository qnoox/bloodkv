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

  /** Values that are long: the timeline does without them, and whoever opens one gets all of it. */
  async long({ p, seen, cmd }) {
    const n = 400000, old = Array.from({ length: 30 }, (_, i) => `${i} ` + "xé".repeat(n / 2) + ` end ${i}`), sizes = [];
    for (const v of old) eq((await cmd("SET", "page", v)).result, "OK", "a long value");
    await cmd("SET", "page", "short");
    p.on("response", async (r) => { if (/"HISTORY"/.test(r.request().postData() || "")) sizes.push((await r.body().catch(() => null))?.length ?? Infinity); });
    await p.goto(at); await p.click('[data-key="page"]'); await seen("#view pre", "short"); await seen(".past .did", "SET short");
    const did = await p.locator(".past .did").allInnerTexts(); eq([did.length, did[2].slice(0, 12), did.some((x) => x.includes("\\x")), sizes.length, sizes[0] < 60000], [32, "SET 29 xéxéx".slice(0, 12), false, 1, true], "a timeline of long values is short");
    const whole = (v) => p.waitForFunction((v) => document.querySelector("#view pre")?.textContent === v, v);
    for (const [k, v] of [[2, old[29]], [31, old[0]]]) { await p.locator(".past li button").nth(k).click(); await seen(".then", "As it was"); await whole(v); } checks.push("a moment that is opened shows all of it");
    await p.click("text=Bring this back"); await p.locator(".then").waitFor({ state: "detached" }); await whole(old[0]); eq((await cmd("GET", "page")).result === old[0], true, "and comes back as a whole");
    await p.click("#view >> text=Edit"); eq(await p.locator("#view textarea").evaluate((t) => t.value.length), old[0].length, "nor is it edited in part"); await p.click("text=Save"); await whole(old[0]); eq((await cmd("GET", "page")).result === old[0], true, "or saved so");
    eq(sizes.every((x) => x < 60000), true, "none of this asked for the long ones");
  },

  /** A key that had run out when somebody brings it back: it has no end then, and the page says so until one goes on. */
  async over({ p, seen, cmd, fits }) {
    const said = "It is back without an expiry: the old one has passed.", back = async (n) => { await p.locator(".past li button").nth(n).click(); await seen(".then", "As it was"); await p.click("text=Bring this back"); await p.locator(".then").waitFor({ state: "detached" }); };
    await cmd("SET", "late", "old", "PX", 100); while ((await cmd("EXISTS", "late")).result) await p.waitForTimeout(20); await cmd("SET", "late", "new", "EX", 600); await cmd("SET", "other", "x");
    await p.goto(at); await p.click('[data-key="late"]'); await seen("#view pre", "new"); eq([await p.locator("#view .back").count(), await p.locator("#view .facts").innerText().then((x) => /expires in/.test(x))], [0, true], "the key as it is now");
    await back(2); await seen("#view .back", said); eq([await p.locator("#view pre").innerText(), await p.locator("#view .facts").innerText().then((x) => /never expires/.test(x)), await p.locator("#trouble").isVisible()], ["old", true, false], "it is back, and the page says what is different");
    await p.setViewportSize({ width: 360, height: 700 }); eq(await fits(), true, "on a phone as well"); await p.setViewportSize({ width: 1280, height: 800 });
    await p.click("#view >> text=never expires"); await p.fill("#view .expiry input", "300"); await p.click("#view .expiry >> text=Set"); await p.locator("#view .expiry").waitFor({ state: "detached" }); eq(await p.locator("#view .back").count(), 0, "with an end of its own again, that is over");
    await back(3); eq([await p.locator("#view pre").innerText(), await p.locator("#view .back").count()], ["new", 0], "one that still has time comes back with it, and nothing is said");
    // Fields with an end of their own, a hash with one as well, and a lock.
    for (const k of ["hash", "two"]) { await cmd("HSET", k, "f", "1", "g", "2"); await cmd("HPEXPIRE", k, "150", "FIELDS", "2", "f", "g"); } await cmd("PEXPIRE", "two", "150"); await cmd("LOCK", "door", "ann", "150"); await p.waitForTimeout(200);
    for (const k of ["hash", "two"]) await cmd("HSET", k, "new", "3"); await cmd("LOCK", "door", "ben", "600000"); await p.reload(); await p.locator('[data-key="door"]').waitFor();
    for (const [k, n, said, there, also] of [["hash", 2, "It is back, 2 fields without an expiry: the old ones have passed.", /f\s+1[^]*g\s+2/, "fields come back without theirs"], ["two", 2, "It is back, the key and 2 fields without an expiry: the old ones have passed.", /f\s+1[^]*g\s+2/, "both at once"],
      ["door", 2, "The lock is not back: its time has passed.", /ben/, "a lock stays with whoever has it"]]) { await p.click(`[data-key="${k}"]`); await seen("#view h1", k); await back(n); await seen("#view .back", said); eq([await p.locator("#view .back").innerText(), there.test(await p.locator("#view").innerText())], [said, true], also); }
    // One that somebody holds now is not taken away, and the page says why.
    await cmd("LOCK", "gate", "ann", "600000"); await cmd("UNLOCK", "gate", "ann"); await cmd("LOCK", "gate", "ben", "600000"); await p.reload(); await p.click('[data-key="gate"]'); await seen("#view td", "ben");
    await p.locator(".past li button").nth(3).click(); await seen("#view td", "ann"); await p.click("text=Bring this back"); await seen("#trouble", "somebody holds this lock now, and REVERT does not take it from them: wait until they release it or its time is over");
    eq([(await cmd("LOCKINFO", "gate")).result[1], await p.locator(".then").count()], ["ben", 1], "nothing has changed, and the page is still at that moment"); await p.click("text=Back to now"); await seen("#view td", "ben"); eq(await p.locator("#trouble").isVisible(), false, "and the red line goes");
  },

  /** Tables and sets of vectors: what is in them, now and in the past, and what their timeline says. */
  async tables({ p, seen, cmd, fits }) {
    const IMG = "<img src=x onerror=document.title='broken'>", sql = async (q) => { const r = await cmd("SQL", q); eq(r.error, undefined, q.slice(0, 60)); }, name = (k) => `"${k.replaceAll('"', '""')}"`;
    const pick = async (k) => { await p.fill("#pattern", k.slice(0, 6)); await p.waitForFunction((k) => { const b = [...document.querySelectorAll("#list button")].find((b) => b.dataset.key === k); if (b) { document.getElementById("view").replaceChildren(); b.click(); } return b; }, k); await p.waitForFunction((k) => document.querySelector("#view h1")?.textContent === k && document.querySelector("#view .past"), k); };
    const table = () => p.evaluate(() => [...document.querySelectorAll("#view .scroll tr")].map((r) => [...r.cells].filter((c) => c.className !== "act" && (c.tagName === "TD" || c.textContent)).map((c) => (c.children.length ? [...c.children].map((x) => x.textContent).join(" ") : c.textContent)))), line = () => p.locator(".past .did").allInnerTexts(), facts = () => p.locator("#view > .facts span").allInnerTexts().then((v) => v.filter((x) => !/memory/.test(x)));
    const back = async (n) => { const b = p.locator(".past li button").nth(n), t = await b.locator("time").innerText(); await b.click(); await p.waitForFunction((n) => document.querySelectorAll(".past li button")[n]?.getAttribute("aria-current"), n); if (n) await seen(".then", t); };
    await p.goto(at); await seen("#view", "This database is empty");

    const odd = `it's "a" sélect; -- ${IMG}`;
    await sql(`CREATE TABLE ${name(odd)}(day DATE, ${name(IMG)} VARCHAR, "n" DECIMAL(9,2))`);
    await sql(`INSERT INTO ${name(odd)} VALUES ('2026-01-01', '${IMG.replaceAll("'", "''")}', 1.5), ('2026-01-02', NULL, 2), (NULL, 'NULL', 3)`);
    await sql(`DELETE FROM ${name(odd)} WHERE n = 2`); await sql(`UPDATE ${name(odd)} SET n = n + 1`); await sql(`ALTER TABLE ${name(odd)} ADD COLUMN more INTEGER`); await sql(`INSERT INTO ${name(odd)} VALUES (NULL, 'last', NULL, 9)`);
    await p.press("#pattern", "Enter"); await pick(odd);
    const heads = ["day date", IMG + " varchar", "n decimal(9,2)"];
    eq([await facts(), await table()], [["table", "4 columns", "3 rows"], [[...heads, "more integer"], ["2026-01-01", IMG, "2.50", "NULL"], ["NULL", "NULL", "4.00", "NULL"], ["NULL", "last", "NULL", "9"]]], "a table shows its columns, with their types, and its rows");
    eq(await p.locator("#view .scroll .null").count(), 5, "NULL does not look like the word");
    eq(await line(), ["as it is", "1 row more", "1 column more", "changed", "1 row less", "3 rows more", "made with 3 columns"], "its timeline speaks as people do");
    await back(4); eq([await facts(), await table()], [["table", "3 columns", "2 rows"], [heads, ["2026-01-01", IMG, "1.50"], ["NULL", "NULL", "3.00"]]], "and shows it as it was");
    await back(6); eq([await facts(), await table(), await p.locator("#view .rows").innerText().then((x) => /No rows\.$/.test(x))], [["table", "3 columns", "0 rows"], [heads], true], "without any rows, too");

    // The same under SQL, now and then.
    const got = () => p.locator("#b-got .sheet").innerText().then((x) => [/last/.test(x), /1\.5/.test(x)]), ask = async (n) => { await p.click('a[href="#keys"]'); await back(n); await p.click("#view >> text=Open in SQL"); await seen("#b-state", /rows/); await p.locator("#b-got .sheet .line").first().waitFor(); };
    await ask(4); eq([await got(), /as_of = '\d+-\d+'/.test(await p.inputValue("#b-text")), await p.locator("#b-tabs .tab").count()], [[false, true], true, 1], "a button opens it under SQL as it was");
    await ask(0); eq([await got(), await p.inputValue("#b-text"), await p.locator("#b-tabs .tab").count()], [[true, false], `SELECT *\nFROM server.${name(odd)}\nLIMIT 1000;`, 2], "and as it is");
    await p.selectOption("#b-then", "-1h"); await ask(0); eq([await got(), await p.inputValue("#b-then"), await p.locator("#b-tabs .tab").count()], [[true, false], "", 2], "which is now, whatever was chosen there, and in the tab that is there already");
    await p.click('a[href="#keys"]');

    // What the timeline does not know it does not say.
    await back(6); await p.click("text=Bring this back"); await p.locator(".then").waitFor({ state: "detached" }); await sql(`INSERT INTO ${name(odd)} VALUES (NULL, 'a', 1), (NULL, 'b', 2)`); await sql(`DELETE FROM ${name(odd)} WHERE n = 2`); await cmd("EXPIRE", odd, "5000"); await cmd("DEL", odd);
    await p.fill("#pattern", ""); await p.evaluate((k) => show(k), odd); await seen("#view", "This key is gone");
    eq((await line()).slice(1, 7), ["deleted", "EXPIRE 5000", "changed", "2 rows more", "RESTORE", "1 row more"], "after something else, rows that went cannot be counted");
    const pack = (...v) => p.evaluate((v) => told([["1-1", v.map((x) => btoa(x))]])[0][1], v);
    eq([await pack("TABLE._LATER", "k", "BKS\x01\x00"), await pack("TABLE._CHANGE", "k", "1", "FOLD", "\x01\xff"), await pack("TABLE._MAKE", "k", "NX", "\x01\xff", "2", "\xff"), await pack("restore", "k", "0", "\x01")], ["TABLE._LATER", "TABLE._CHANGE", "made and 2 rows", "RESTORE"], "and of what it does not know it says the name");

    // Many rows, columns and letters.
    await sql("CREATE TABLE long AS SELECT range AS i, range / 4 AS q, 'land ' || range % 5 AS land FROM range(250)"); await pick("long");
    eq(await line(), ["as it is", "made with 3 columns and 250 rows"], "a table that is made of something has rows at once"); eq(await p.locator(".past .did").last().evaluate((e) => e.scrollWidth <= e.clientWidth), true, "and all of that can be read");
    const steps = []; for (;;) { steps.push([(await table()).length - 1, (await p.locator("#view .rest").allInnerTexts())[0]?.split("\n")[0] || ""]); if (!steps.at(-1)[1]) break; await p.click("#view .rest button"); await p.waitForFunction((n) => document.querySelectorAll("#view tbody tr").length > n, steps.at(-1)[0]); }
    eq([steps, new Set((await table()).slice(1).map((r) => r[0])).size, (await table()).at(-1)], [[[100, "100 of 250"], [200, "200 of 250"], [250, ""]], 250, ["249", "62.25", "land 4"]], "its rows come a page at a time");
    await sql(`CREATE TABLE wide AS SELECT ${Array.from({ length: 400 }, (_, i) => `range + ${i} AS c${i}`).join(", ")} FROM range(1000)`); await pick("wide");
    eq([(await table()).length - 1, (await table())[0].length, await p.locator("#view .rest").innerText().then((x) => x.split("\n")[0])], [50, 400, "50 of 1,000"], "a very wide one has shorter pages");
    await sql("CREATE TABLE deep AS SELECT (SELECT string_agg(md5(range::VARCHAR), '') FROM range(20000)) AS t, repeat('w', 3000) AS w, [range, NULL] AS l, {a: 'NULL', b: 1} AS s, 170141183460469231731687303715884105727 AS h, 'ab'::BLOB AS b FROM range(20)"); let bytes = 0; const count = async (r) => { if (r.request().postData()?.includes("LIMIT")) bytes += (await r.body().catch(() => "")).length; };
    p.on("response", count); await pick("deep"); await p.waitForTimeout(100); p.off("response", count);
    const [, one] = await table(); eq([one.map((x) => x.length).slice(0, 2), one[0].at(-1), one.slice(2), bytes > 10000 && bytes < 100000], [[1000, 1000], "…", ["[0, NULL]", "{'a': 'NULL', 'b': 1}", "170141183460469231731687303715884105727", "ab"], true], "of long values only the start is sent and shown");

    // The timeline takes only the beginning of what was written, unless that is not enough to count the columns.
    await sql("CREATE TABLE rows AS SELECT random() AS x FROM range(200000)"); for (let i = 0; i < 4; i++) await sql("UPDATE rows SET x = x + 1"); await sql(`CREATE TABLE broad AS SELECT ${Array.from({ length: 2000 }, (_, i) => `1 AS c${i}`).join(", ")}`);
    eq(await p.evaluate(async () => { const a = await history_of("rows"), b = await history_of("broad"); return [a.size < 20000, a.cut, told(a.list).map((x) => x[1]), told(b.list).map((x) => x[1])]; }), [true, false, ["changed", "changed", "changed", "changed", "made with 1 column and 200,000 rows"], ["made with 2,000 columns and 1 row"]], "large changes of a table do not weigh on its timeline");

    // Changes with very many words: only as many as come in time, whole ones, and the older ones when asked.
    for (let i = 0; i < 5; i++) await fetch(at, { method: "POST", body: JSON.stringify(["RPUSH", "heavy"].concat(Array.from({ length: 200000 }, (_, k) => "x" + (k + i)))) });
    const some = await p.evaluate(async () => { const g = await history_of("heavy", null, 0); return [g.cut, g.list.length, told(g.list).every(([id, d]) => /^\d+-\d+$/.test(id) && /^RPUSH x\d /.test(d)), g.list.flat(2).every((x) => x.length <= WORD_MOST)]; });
    eq([some[0], some[1] > 0 && some[1] < 5, ...some.slice(2)], [true, true, true, true], "older changes are not waited for");
    await p.evaluate(async () => document.querySelector("#view .past").replaceWith(past_list("heavy", await history_of("heavy", null, 0), null))); await seen(".past .rest", /Older changes take longer: these are \d+(\.\d)? MB already/);
    for (let i = 0; i < 9 && (await p.locator(".past .rest").count()); i++) { await p.evaluate(() => { state.past.most = 5000; }); await p.click(".past .rest button"); await p.waitForTimeout(500); }
    eq((await line()).at(-1).slice(0, 14), "RPUSH x0 x1 x2", "until they are asked for");

    // Vectors.
    const add = (n, ...more) => cmd("VADD", "films", "VALUES", "3", String(n), "1", "0.5", ...more);
    await add(1, "alien"); await pick("films"); eq([await table(), await facts()], [[["Member"], ["alien"]], ["vectors", "1 item"]], "a set of vectors shows its members");
    await add(2, IMG, "SETATTR", `{"by": "${IMG}"}`); await add(3, "b".repeat(3000)); await p.evaluate(() => show("films"));
    await seen("#view th", "Attributes"); eq(await table(), [["Member", "Attributes"], [IMG, `{"by": "${IMG}"}`], ["alien", ""], ["b".repeat(999) + "…", ""]], "and what is attached to them");
    await seen("#view .facts", "vector-dim 3"); await cmd("VSETATTR", "films", IMG, '{"by": "nobody"}'); await p.click('button[aria-label="Remove alien"]'); await p.locator("#view td", { hasText: "alien" }).waitFor({ state: "detached" });
    eq([(await cmd("VRANGE", "films", "-", "+")).result, (await line())[1], await p.locator("#view td.act button").count()], [[IMG, "b".repeat(3000)], "VREM alien", 2], "each member can be removed");
    await back(4); eq([(await table()).slice(1, 3), await facts()], [[[IMG, `{"by": "${IMG}"}`], ["alien", ""]], ["vectors", "2 items"]], "as they were, too"); eq(await p.locator("#view td.act").count(), 0, "where nothing can be removed"); await back(5); eq(await table(), [["Member"], ["alien"]], "before anything was attached");
    await cmd("DEL", "films"); await p.evaluate(async () => { const c = []; for (let i = 0; i < 1200; i++) c.push(["VADD", "films", "VALUES", "2", String(i), "1", "m" + i, ...(i % 2 ? ["SETATTR", `{"i":${i}}`] : [])]); await all(c); await show("films"); });
    const all = async () => { for (let i = 0; i < 2; i++) { const n = await p.locator("#view tbody tr").count(); await p.click("#view .rest button"); await p.waitForFunction((n) => document.querySelectorAll("#view tbody tr").length > n, n); } const v = (await table()).slice(1); return [v.length, new Set(v.map((r) => r[0])).size, v.every(([m, a]) => a === (m.slice(1) % 2 ? `{"i":${m.slice(1)}}` : "")), await p.locator("#view .rest").count()]; };
    eq(await all(), [1200, 1200, true, 0], "thousands of them a page at a time"); await back(1); eq(await all(), [1200, 1200, true, 0], "and in the past");

    await p.selectOption("#db", "1"); await pick("bytes"); for (const n of [500, 1000, 1150]) { await seen("#view .rest", `${n.toLocaleString("en-US")} of 1,300`); if (n < 1150) await p.click("#view .rest button"); }
    eq([await p.locator("#view .rest").innerText(), await p.locator("#view tbody tr").count(), (await table()).at(-1)], ["1,150 of 1,300. The names of the others are no text, and cannot be asked for from here.", 1150, ["\\xff729"]], "and names that are no text as far as they go"); eq(await p.evaluate(() => [...document.querySelectorAll("#view tbody tr")].every((r) => !r.querySelector("button") === r.cells[0].textContent.startsWith("\\x"))), true, "only what can be named can be removed"); await p.selectOption("#db", "0"); await seen("#view", "Pick a key");

    await p.setViewportSize({ width: 360, height: 700 }); await sql(`CREATE TABLE "${"n".repeat(300)}"(a INTEGER)`); await cmd("VADD", "vast", "VALUES", "1", "1", "v".repeat(5000), "SETATTR", `{"a":"${"w".repeat(5000)}"}`);
    for (const k of ["long", "wide", "deep", "films", "vast", "n".repeat(300)]) { await pick(k); eq([await fits(), await p.evaluate(() => { const v = document.getElementById("view"); return v.scrollWidth <= v.clientWidth; })], [true, true], `${k.slice(0, 9)} fits a phone`); }
    await p.setViewportSize({ width: 1280, height: 800 });

    await p.evaluate(() => { self.BLOODKV_ALONE = true; }); await pick("long"); eq([await p.locator("#view .split .none").innerText(), await p.locator("#view >> text=Open in SQL").count()], ["Tables are read by SQL, which needs a server for keys. This page has none.", 0], "a page without a server says that it cannot show a table"); await p.evaluate(() => { delete self.BLOODKV_ALONE; });

    // Without the right to ask, the reason.
    const enter = async (user, ...may) => { eq((await cmd("ACL", "SETUSER", user, "reset", "on", ">pw", "~*", ...may)).result, "OK", `a user ${may.join(" ")}`); await p.evaluate((a) => { state.auth = a; }, "Basic " + Buffer.from(user + ":pw").toString("base64")); };
    await enter("asker", "+@all", "-sql", "-vgetattr"); await pick("long");
    eq([await p.locator("#view .split .none").innerText(), await p.locator("#view >> text=Open in SQL").count(), await line()], ["This user may not run SQL.", 0, ["as it is", "made with 3 columns and 250 rows"]], "a user who may not run SQL sees that");
    await pick("films"); eq([await p.locator("#view .split .none").first().innerText(), (await table())[0], (await table())[1]], ["This user may not run VGETATTR.", ["Member"], ["m0"]], "or that what is attached is kept back");
    eq([await p.title(), await p.locator("#trouble").isVisible(), await p.locator("img").count()], ["BloodKV", false, 2], "nothing of what was shown has become a part of the page");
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
  await p.evaluate(() => all([["FT.SUGADD", "hints", "coffee", "2"], ["FT.SUGADD", "hints", "<b>cocoa", "5"], ["FT.SUGADD", "hints", "tea", "1"]])); await p.fill("#pattern", "hints"); await seen("#list-note", "1 key"); await p.click('[data-key="hints"]');
  await seen("#view .facts", "suggestions"); await seen("#view .facts", "3 items"); eq((await cells()).map((r) => r[0]), ["<b>cocoa", "coffee", "tea"], "suggestions show their texts, the best first");
  await cmd("DEL", "hints"); await p.fill("#pattern", ""); await p.press("#pattern", "Enter"); await seen("#list-note", "17 keys");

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
