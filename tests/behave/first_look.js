// What one sees of a copy of a Redis, in a real browser: node first_look.js LINK PORT_OF_THE_REDIS [FIELDS] (run by kinds.py)
// FIELDS are the lines of INFO that say what the copy is of, for a server that does not say it itself.
const { chromium } = require("playwright"), { readFileSync } = require("node:fs"), net = require("node:net");
const [link, from, fields] = process.argv.slice(2), at = new URL(link).origin, shots = process.env.SHOTS;
const checks = []; let page;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); checks.push(what); };
/** Commands for the Redis itself. The page only sees what arrives in the copy. */
const redis = (...cmds) => new Promise((yes, no) => {
  const s = net.connect(from, "127.0.0.1"); let n = 0; s.on("error", no); s.on("close", yes);
  s.on("data", (d) => { n += d.toString("latin1").split("\r\n").length - 1; if (n >= cmds.length) s.end(); });
  s.write(cmds.map((c) => `*${c.length}\r\n` + c.map((x) => `$${Buffer.byteLength(String(x))}\r\n${x}\r\n`).join("")).join(""));
});

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 }, timezoneId: "America/New_York" }), wrong = []; page = p; p.setDefaultTimeout(10000);
  const rules = (await fetch(at + "/")).headers.get("content-security-policy");
  // WEB=web tries the files of a folder without building the server again.
  await p.route((u) => (process.env.WEB && (/\.(js|css|lz)$/.test(u.pathname) || u.pathname === "/")) || (fields && u.pathname === "/bench.js"), async (r) => {
    const n = new URL(r.request().url()).pathname.slice(1) || "index.html"; if (r.request().method() !== "GET") return r.continue();
    let body = process.env.WEB ? readFileSync(n === "sql.lz" ? "build/sql.lz" : process.env.WEB + "/" + n) : await (await r.fetch()).text();
    if (fields && n === "bench.js") body += `\n{ const was = show_origin; show_origin = (i) => was({ ...i, ...${fields} }); }`;
    return r.fulfill({ headers: { "Content-Security-Policy": rules }, body, contentType: n.endsWith(".js") ? "text/javascript" : n.endsWith(".css") ? "text/css" : n.endsWith("lz") ? "application/octet-stream" : "text/html" });
  });
  p.on("pageerror", (e) => wrong.push(e.message)); p.on("dialog", (d) => { wrong.push("a dialog: " + d.message()); d.dismiss(); });
  p.on("console", (m) => { if (m.type() === "error" && !/status of 40[01]/.test(m.text())) wrong.push(m.text()); });
  const soon = async (f, want, what) => { for (let i = 0; i < 150 && JSON.stringify(await f()) !== JSON.stringify(want); i++) await p.waitForTimeout(100); eq(await f(), want, what); };
  const list = () => p.evaluate(() => [...document.querySelectorAll("#b-kinds tbody tr")].map((r) => [r.querySelector(".k-go")?.textContent, ...[".k-type", ".k-n", ".k-out"].map((c) => r.querySelector(c).textContent)]));
  const kind = async (name) => (await list()).find((x) => x[0] === name), origin = () => p.locator("#origin").innerText();
  const go = (name) => p.locator("#b-kinds .k-go").filter({ hasText: new RegExp("^" + name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$") }).click();
  const state = (t) => p.locator("#b-state", { hasText: t }).waitFor(), text = () => p.inputValue("#b-text");
  const column = (n) => p.evaluate((n) => [...document.querySelectorAll(".sheet .line")].map((l) => l.querySelectorAll('[role="cell"]')[n]?.textContent), n);
  const tabs = () => p.locator("#b-tabs .pick").allInnerTexts();
  const hostile = "<img src=x onerror=alert(1)>:*", quotes = "it's; DROP TABLE keys --:*";

  // ---- the first screen ----
  await p.goto(link); await p.locator("#b-kinds .k-go").first().waitFor();
  eq((await tabs())[0].trim().startsWith("Kinds"), true, "the kinds of keys come first");
  eq(await list(), [["big:*", "string", "20 keys", "never"], ["user:*", "hash", "300 keys", "never"], ["user:*:settings", "hash", "300 keys", "never"], ["session:*", "string", "200 keys", "all"], [hostile, "string", "40 keys", "never"], [quotes, "string", "40 keys", "never"], ["half:*", "string", "40 keys", "50 %"], ["queue", "list", "1 key", "never"]], "each with its type, how many there are and how many run out, the largest first");
  eq(await p.locator("#b-kinds h1").innerText(), "941 keys, 8 kinds", "all of them are counted");
  eq(await p.evaluate(() => { const v = kinds.rows.map((k) => k.bytes); return v.every((x) => x > 0) && !kinds.rows.some((k) => k.about); }), true, "and measured");
  eq(/^A copy of Redis [\d.]+ at 127\.0\.0\.1:\d+ · read only · up to date · open since \d\d:\d\d$/.test((await origin()).trim()), true, "it says of what it is a copy, and since when: " + await origin());
  eq(await p.evaluate(() => document.querySelectorAll("#b-kinds img, #b-tree img, #b-kinds script").length), 0, "names are text, never HTML");
  eq(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, "it fits");
  if (shots) await p.screenshot({ path: shots + "/first.png" });

  // ---- a click ----
  await go("user:*"); await state("300 rows");
  eq(await text(), "SELECT * EXCLUDE (theme)\nFROM hashes('user:*')\nWHERE key NOT GLOB 'user:*:*'\nLIMIT 1000;", "a click shows the question, and leaves out what a longer name has");
  eq((await column(0)).every((k) => /^user:\d+$/.test(k)), true, "and only its own keys"); eq(await p.locator(".sheet [role=columnheader]").allInnerTexts().then((v) => v.map((x) => x.split("\n")[0]).filter(Boolean)), ["key", "name", "plan", "age"], "and fields");
  const n = (await tabs()).length; await p.locator("#b-tabs .pick").first().click(); await go("user:*"); await state("300 rows"); eq((await tabs()).length, n, "a second click opens no second tab");
  for (const [name, want] of [[hostile, "40 rows"], [quotes, "40 rows"], ["queue", "3 rows"]]) { await p.locator("#b-tabs .pick").first().click(); await go(name); await state(want); checks.push(`${name} can be asked for`); }
  eq(await p.evaluate(() => document.querySelectorAll(".sheet img, #b-tabs img").length), 0, "in the table and the tabs, too");

  // ---- estimates say so, and what does not work, too ----
  const how = () => p.locator("#b-kinds .k-how").innerText(), slow = (f) => p.evaluate((f) => { window.real ||= count_kinds; count_kinds = eval(f); kinds.rows = []; kinds.at = 0; safe(refresh_keys)(); }, f);
  await p.locator("#b-tabs .pick").first().click(); await slow("(v) => new Promise((yes) => setTimeout(yes, 4000)).then(() => real(v))");
  await soon(async () => /^Estimated from \d+ names\. All of them are being counted/.test(await how().catch(() => "")), true, "until all are counted it says that the numbers are estimates");
  await soon(async () => /counted, not estimated/.test(await how().catch(() => "")), true, "and then that they are none");
  await p.evaluate(() => type_kinds(["session:a*"])); await slow("() => Promise.reject(new Error('it took too long'))"); await soon(async () => [/because counting all of them did not work: it took too long$/.test(await how().catch(() => "")), (await p.locator("#b-kinds h1").innerText().catch(() => ""))], [true, "≈ 941 keys, 9 kinds"], "also when they cannot be counted at all, with a pattern of one's own");
  await p.evaluate(() => { type_kinds([]); count_kinds = real; return refresh_keys(); }); await soon(async () => (await list())[1], ["user:*", "hash", "300 keys", "never"], "counted again");
  await p.evaluate(() => { count_kinds = () => Promise.reject(new Error("it took too long")); return refresh_keys(true); }); eq([/counting once more did not work: it took too long/.test(await how()), (await list())[1][2]], [true, "300 keys"], "a list that cannot be counted once more stays, and says of when it is");
  await p.evaluate(() => { count_kinds = real; return refresh_keys(true); });

  // ---- a pattern that somebody changes ----
  await p.locator("#b-tabs .pick").first().click();
  const change = async (name, to) => { const r = p.locator("#b-kinds tr", { has: p.locator(`[data-id=${JSON.stringify(name)}]`) }); await r.hover(); await r.locator(".k-edit").first().click(); await p.fill("#b-kinds input", to); await p.press("#b-kinds input", "Enter"); };
  await change("string session:*", "session:a*");
  await soon(async () => [(await kind("session:a*"))?.[2], (await kind("session:*"))?.[2]], ["100 keys", "100 keys"], "a pattern can be changed, and the rest is still counted");
  await go("session:*"); await state("100 rows"); eq((await column(0)).some((k) => k.startsWith("session:a")), false, "and shows only what the new pattern has not"); await p.locator("#b-tabs .pick").first().click();
  await go("session:a*"); await state("100 rows"); eq((await column(0)).every((k) => k.startsWith("session:a")), true, "which shows its own"); await p.locator("#b-tabs .pick").first().click();
  await p.reload(); await p.locator("#b-kinds .k-go").first().waitFor(); await soon(async () => (await kind("session:a*"))?.[2], "100 keys", "it stays after a reload");
  await p.click('#b-kinds [title="Back to what was found"]'); await soon(async () => [(await kind("session:a*"))?.[2], (await kind("session:*"))?.[2]], [undefined, "200 keys"], "and can be taken back");

  // ---- changes in the Redis ----
  await p.click('#b-tabs button[aria-label="New query"]');
  await p.fill("#b-text", "SELECT plan, count(*) AS n FROM hashes('user:*') WHERE key NOT GLOB 'user:*:*' GROUP BY plan ORDER BY plan"); await p.press("#b-text", "Control+Enter"); await state("2 rows");
  await p.click('#b-looks button[value="plot"]'); await p.locator("#b-got svg").first().waitFor(); await p.selectOption("#b-pin", "new"); await p.locator("#b-board svg.chart").waitFor();
  await p.evaluate(() => { const s = [...document.querySelectorAll("#b-board select")].find((s) => s.closest("label")?.textContent.startsWith("Asks again")); s.value = "2"; s.dispatchEvent(new Event("change")); });
  const chart = () => p.evaluate(() => document.querySelector("#b-board svg.chart")?.outerHTML), was = await chart();
  await redis(...Array.from({ length: 60 }, (_, i) => ["HSET", "user:" + (i + 1), "plan", "gold"]), ...Array.from({ length: 25 }, (_, i) => ["SADD", "team:" + (100 + i), "x"]));
  await soon(async () => /gold/.test(await chart()) && (await chart()) !== was, true, "a change in the Redis moves a pinned chart");
  await p.locator("#b-tabs .pick").first().click(); await soon(() => kind("team:*"), ["team:*", "set", "25 keys", "never"], "a new kind shows up by itself");

  // ---- what was before is not known ----
  await p.locator("#b-tabs .pick").nth(1).click(); await p.fill("#b-text", "SELECT count(*) FROM hashes('user:*', as_of = '-1h')"); await p.press("#b-text", "Control+Enter");
  await p.locator("#b-got", { hasText: "Not known: this copy begins at" }).waitFor(); checks.push("for a time before the copy it says that this is not known");
  // The server reads a time without a zone as UTC. The browser is in New York here.
  const known = (list) => p.evaluate((v) => v.map((x) => !not_known(x)), list), s = await p.evaluate(() => bench.copy.since), forms = (ms) => { const d = new Date(ms).toISOString(), ny = new Date(ms - 18000000).toISOString().slice(0, 19); return [d, d.slice(0, 19), d.slice(0, 19).replace("T", " "), ny + "-05:00", String(ms), `${ms}-0`, String(Math.floor(ms / 1000)), (ms / 1000).toFixed(3)]; };
  eq([await known(forms(s - 5000)), await known(forms(s + 2000))], [Array(8).fill(false), Array(8).fill(true)], "however the time is written");
  eq(await known(["-1h", "-3000", "-1d", "-3600s", "-0s", "-1ms", ""]), [false, false, false, false, true, true, true], "or how long ago it was");
  eq(await p.evaluate(async () => { const v = []; for (const q of ["SELECT 1 AS a -- as_of = '-1h'", "SELECT 'as_of = ''-1h''' AS a", "SELECT 1 AS a FROM keys('*', As_Of := '-1h')"]) v.push(await sql(q).then(() => "asked", (e) => e.message.slice(0, 9))); return v; }), ["asked", "asked", "Not known"], "a comment or a text about it does not count");
  await p.focus("#b-then"); eq(await p.evaluate(() => { const o = [...document.querySelector("#b-then").options].find((o) => o.value === "-1d"); return [o.disabled, /not known/.test(o.textContent)]; }), [true, true], "also in the list of times");
  await p.selectOption("#b-then", { index: await p.evaluate(() => document.querySelector("#b-then").options.length - 1) }); await p.fill("#b-text", "SELECT count(*) AS n FROM hashes('user:*') WHERE plan = 'gold'"); await p.press("#b-text", "Control+Enter"); await state("1 row"); await soon(() => column(0), ["0"], "and what was when it was opened can be asked for");
  await p.click('nav a[href="#keys"]'); await p.fill("#pattern", "queue"); await p.press("#pattern", "Enter"); await p.locator("#list button", { hasText: "queue" }).click(); await p.locator("#view .past", { hasText: "What was before" }).waitFor();
  eq([await p.locator("#new").isVisible(), await p.locator("#view button", { hasText: /^(Delete|Edit|Remove|Add)$/ }).filter({ visible: true }).count(), await p.locator("#origin").isVisible()], [false, 0, true], "nothing is offered that a copy refuses, and the line is there on each page");

  // ---- the source goes away ----
  await redis(["SHUTDOWN", "NOSAVE"]).catch(() => {});
  await soon(async () => /the source is gone since \d\d:\d\d, this is what it had · trying again/.test(await origin()), true, "it says when the source is gone");
  await p.click('nav a[href="#sql"]'); await p.locator("#b-tabs .pick").first().click(); eq((await kind("user:*"))[2], "300 keys", "and what it had is still there");

  await p.setViewportSize({ width: 360, height: 760 }); await p.waitForTimeout(200); eq(await p.evaluate(() => [document.documentElement.scrollWidth <= innerWidth, document.querySelector("#b-kinds").scrollWidth <= innerWidth]), [true, true], "it fits a phone");
  eq(await p.evaluate(() => new Set([...document.querySelectorAll("#b-kinds .k-bar")].filter((x) => x.tagName === "TD").map((x) => Math.round(x.getBoundingClientRect().width))).size), 1, "and its bars have one scale");
  if (shots) await p.screenshot({ path: shots + "/phone.png" });
  eq(wrong, [], "the browser has nothing to complain about");
  await b.close(); console.log(`first_look.js: ok, ${checks.length} checks`);
})().catch(async (e) => {
  console.error(e.message.split("\n").slice(0, 12).join("\n"), "\nafter:", checks.at(-1), "\npage:", (await page?.innerText("body").catch(() => ""))?.slice(0, 1200));
  process.exit(1);
});
