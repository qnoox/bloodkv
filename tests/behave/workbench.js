// SQL in the dashboard, in a real browser: node workbench.js PORT PASSWORD FOLDER (run by workbench.py)
const { chromium } = require("playwright"), { readFileSync } = require("node:fs");
const [port, password, dir] = process.argv.slice(2), at = `http://127.0.0.1:${port}`;
const checks = []; let page;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); checks.push(what); };

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 }, acceptDownloads: true }), wrong = [], sent = [];
  page = p;
  p.setDefaultTimeout(8000);
  // WEB=web tries the files of a folder without building the server again.
  const rules = (await fetch(at + "/")).headers.get("content-security-policy");
  if (process.env.WEB) await p.route((u) => /\.(js|css|lz)$/.test(u.pathname) || u.pathname === "/", (r) => { const n = new URL(r.request().url()).pathname.slice(1) || "index.html"; return r.fulfill({ headers: { "Content-Security-Policy": rules }, body: readFileSync(n === "sql.lz" ? "build/sql.lz" : process.env.WEB + "/" + n), contentType: { js: "text/javascript", css: "text/css", html: "text/html", lz: "application/octet-stream" }[n.split(".").at(-1)] }); });
  p.on("pageerror", (e) => wrong.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/status of 40[01]/.test(m.text())) wrong.push(m.text()); });
  p.on("request", (r) => { if (!r.url().startsWith("blob:")) sent.push([r.url(), r.postData() || ""]); });
  const cmd = async (...c) => (await (await fetch(at, { method: "POST", body: JSON.stringify(c), headers: { Authorization: `Bearer ${password}` } })).json()).result;
  const state = (t) => p.locator("#b-state", { hasText: t }).waitFor();
  // In one step: allInnerTexts() looks for the rows first, and reads them when they may have been drawn anew.
  const cells = () => p.evaluate(() => [...document.querySelectorAll(".sheet .line")].map((l) => [...l.querySelectorAll('[role="cell"]')].map((c) => c.textContent)));
  // Rows are drawn a little later than they are counted.
  const shows = async (want, name, part = (x) => x) => { const now = async () => part(await cells()); for (let i = 0; i < 60 && JSON.stringify(await now()) !== JSON.stringify(want); i++) await p.waitForTimeout(50); eq(await now(), want, name); };
  const wipe = () => p.evaluate(() => { document.querySelector("#b-state").textContent = ""; });     // what was said before does not count
  const run = async (q, want) => { await wipe(); await p.fill("#b-text", q); await p.press("#b-text", "Control+Enter"); if (want) await state(want); };

  for (let i = 0; i < 30; i++) await cmd("HSET", "user:" + i, "land", ["de", "fr", "se"][i % 3], "age", String(20 + i));
  await p.goto(at + "/#sql"); await p.fill("#pass", password); await p.press("#pass", "Enter"); await p.locator("#b-text").waitFor();
  eq(/og:|github\.io/.test(await (await fetch(at + "/")).text()), false, "the page of a server names no address of ours");
  await p.locator("#b-tree button", { hasText: "user:*" }).waitFor();
  checks.push("the keys of the server are there");
  eq([await p.locator("#origin").isVisible(), await p.locator("#b-kinds").isVisible(), await p.locator("#b-tabs .pick").allInnerTexts()], [false, false, ["Query 1"]], "a server that is no copy begins with an empty question");
  // Run without a question says what to do, and what it says is gone with the first letter.
  const say = () => p.locator("#b-state").innerText();
  await p.click("#b-run"); eq(await say(), "Write a question first, or pick an example below.", "Run with nothing written says so"); eq(await p.locator("#b-got .hello li button").count(), 3, "and the examples are there");
  await p.fill("#b-text", "SELECT"); eq(await say(), "", "until something is written"); await p.fill("#b-text", " \n"); await p.press("#b-text", "Control+Enter"); await state("Write a question first, or"); await p.fill("#b-text", "");
  const q = await b.newPage(); q.setDefaultTimeout(8000); let slow = 0;
  await q.route((u) => u.pathname === "/", async (r) => { if ((r.request().postData() || "").includes('"replication"')) { slow++; await q.waitForTimeout(1000); } return r.continue(); });
  await q.goto(at + "/#sql"); await q.fill("#pass", password); await q.press("#pass", "Enter"); await q.fill("#b-text", "SELECT 41 + 1 AS n"); await q.waitForTimeout(1500);
  eq([slow, await q.inputValue("#b-text"), (await q.locator("#b-dye").innerText()).trim()], [1, "SELECT 41 + 1 AS n", "SELECT 41 + 1 AS n"], "what is typed at once stays, also when the server takes its time"); await q.close();
  for (let i = 0; i < 20; i++) await cmd("HSET", `shop:${i}:cart`, "sku", String(i));
  await p.click("#b-again"); await p.locator("#b-tree li", { hasText: "shop:*:cart" }).waitFor(); checks.push("the keys of a server have the same kinds as those of a copy");
  await p.locator("#b-tree summary button", { hasText: "All kinds" }).click(); await p.locator("#b-kinds tr", { hasText: "user:*" }).waitFor(); eq(await p.locator("#b-kinds tbody .k-n").allInnerTexts(), ["30", "20"], "all kinds of keys can be looked at");
  await p.click('#b-tabs button[aria-label="Close Kinds"]');

  await p.uncheck("#b-live");
  await wipe(); await p.setInputFiles("#b-file", dir + "/sales.csv"); await state("1,000 rows");
  await shows(["2026-01-01", "de", "0.5"], "a file that is opened shows its rows", (x) => x[0]);
  await run("SELECT land, count(*) AS n, sum(amount) AS sold FROM 'sales.csv' GROUP BY land ORDER BY land", "3 rows");
  await shows([["de", "1667"], ["fr", "1667"], ["se", "1666"]], "a question about a file", (x) => x.map((r) => r.slice(0, 2)));
  eq(sent.some(([, d]) => d.includes("sales.csv")), false, "nothing about it goes to the server");

  await run("SELECT s.land, count(*) AS n FROM 'sales.csv' s JOIN hashes('user:*') u ON u.land = s.land GROUP BY ALL ORDER BY 1", "3 rows");
  await shows(["16670", "16670", "16660"], "a file and live keys in one question", (x) => x.map((r) => r[1]));
  await run("SELECT max(age) AS oldest FROM hashes('user:*')", "1 row"); await shows( [["49"]], "keys alone");
  await run("-- nothing", "Write a question first."); await shows([["49"]], "with an answer below there are no examples to pick"); eq(await say(), "Write a question first.", "so the line does not name them");
  await run("COPY (SELECT land, count(*) AS n, 'ü' AS t FROM 'sales.csv' GROUP BY land) TO hashes('land:{land}')", "1 row"); await shows( [["3"]], "and says how many");
  eq(await cmd("HGETALL", "land:fr"), ["n", "1667", "t", "ü"], "a file becomes keys");
  await run("COPY (SELECT 1 AS id) TO hashes('no key')"); await p.locator("#b-got", { hasText: "every row needs a key of its own" }).waitFor(); checks.push("and says why when it cannot");

  // Tables of the server. One that is made here stays here.
  await run("CREATE TABLE server.sales AS SELECT day, land, amount FROM 'sales.csv'"); await p.locator('#b-tree button[title="server.sales"]').waitFor();
  eq(await cmd("TYPE", "sales"), "table", "a file becomes a table of the server");
  await run("INSERT INTO sales SELECT day, 'no', 1 FROM 'sales.csv' LIMIT 10", "1 row"); await run("SELECT land, count(*) AS n FROM sales GROUP BY land ORDER BY land", "4 rows");
  await shows([["de", "1667"], ["fr", "1667"], ["no", "10"], ["se", "1666"]], "and gets more rows");
  await run("SELECT count(*) AS n FROM sales a JOIN 'sales.csv' b ON a.land = b.land AND a.day = b.day AND a.amount = b.amount WHERE a.land = 'de'", "1 row"); checks.push("together with a file");
  await run("CREATE TABLE mine AS SELECT * FROM sales WHERE land = 'no'", "1 row"); eq(await cmd("EXISTS", "mine"), 0, "a table without a place is here");
  await run("DROP TABLE server.sales"); await p.locator('#b-tree button[title="server.sales"]').waitFor({ state: "detached" }); eq(await cmd("EXISTS", "sales"), 0, "it can be dropped");

  await run("SELECT i, i % 7 AS d FROM range(300000) t(i)", "300,000 rows");
  await p.evaluate(() => { document.querySelector(".sheet").scrollTop = 26 * 200000; });
  await p.locator(".sheet .line", { hasText: "200005" }).first().waitFor(); checks.push("any row can be reached");
  // The table is as large as the window lets it be. Whoever is somewhere in it stays there, and what is typed into a filter stays, too.
  const size = p.viewportSize(); await p.fill('.sheet input >> nth=0', "typing"); await p.setViewportSize({ width: size.width - 60, height: size.height - 80 }); await p.waitForTimeout(500);
  eq(await p.evaluate(() => [Math.round(document.querySelector(".sheet").scrollTop / 26), [...document.querySelectorAll(".sheet .line")].some((x) => x.innerText.includes("200005")), document.activeElement.value]), [200000, true, "typing"], "another size of the window changes nothing");
  await p.fill('.sheet input >> nth=0', ""); await p.setViewportSize(size); await p.waitForTimeout(500);
  await p.locator('.sheet button[role="columnheader"]').first().click(); await p.locator('.sheet button[role="columnheader"]').first().click();
  await p.evaluate(() => { document.querySelector(".sheet").scrollTop = 0; });
  await p.waitForFunction(() => document.querySelector(".sheet .line")?.innerText.includes("299999")); checks.push("a long answer can be sorted");
  await p.fill('.sheet input >> nth=1', "=3"); await p.press('.sheet input >> nth=1', "Enter"); await state("42,857 of 300,000"); checks.push("and filtered");
  await run("SELECT i::INTEGER AS i, i % 7 AS seven, CASE WHEN i < 100000 THEN 'early' ELSE 'late' END AS part, CASE WHEN i % 4 > 0 THEN i / 8 END AS gaps, DATE '2026-01-01' + (i // 1000)::INTEGER AS day FROM range(300000) t(i)", "300,000 rows");
  await p.click('#b-looks button[value="overview"]'); await p.locator(".cards").waitFor(); await p.locator(".so-far").waitFor({ state: "detached" });
  const seen = await p.locator(".cards article").evaluateAll((v) => v.map((x) => x.innerText.replace(/\s+/g, " ")));
  for (const [i, says] of [[0, "to 299,999"], [0, "average 149,999.5"], [1, "different 7"], [2, "late 67 %"], [2, "early 33 %"], [3, "empty 25 %"], [4, "to 2026-10-27"]]) if (!seen[i].includes(says)) throw new Error(`an overview of all rows: ${says} is not in ${seen[i]}`);
  checks.push("an overview is of all rows, not only of the first"); await p.click('#b-looks button[value="rows"]');

  const sold = "SELECT substr(day::VARCHAR, 1, 7) AS month, land, sum(amount) AS sold FROM 'sales.csv' GROUP BY ALL ORDER BY month";
  await run(sold, "12 rows");
  await p.click('#b-looks button[value="plot"]'); await p.locator("#b-got svg").first().waitFor(); checks.push("a chart");
  await p.click('#b-looks button[value="overview"]'); await p.locator("#b-got", { hasText: "different" }).waitFor(); checks.push("an overview");
  await p.click('#b-looks button[value="rows"]');

  for (const end of ["csv", "tsv", "json", "ndjson", "parquet", "xlsx", "xls", "ods"]) {
    await run(sold, "12 rows");
    const [d] = await Promise.all([p.waitForEvent("download"), p.selectOption("#b-save", end)]), to = `${dir}/back.${end}`; await d.saveAs(to);
    if (end === "csv") eq(readFileSync(to, "utf8").split("\n").length, 14, "an answer can be saved");
    await wipe(); await p.setInputFiles("#b-file", to); await state("12 rows");
    await run(`SELECT count(*) AS n, count(DISTINCT land) AS l FROM 'back.${end}'`, "1 row"); await shows( [["12", "3"]], `and read again as ${end}`);
  }
  await run(sold, "12 rows");
  const [db] = await Promise.all([p.waitForEvent("download"), p.selectOption("#b-save", "duckdb")]); await db.saveAs(dir + "/back.duckdb");
  await wipe(); await p.setInputFiles("#b-file", dir + "/back.duckdb"); await state("1 row");
  await run(`SELECT count(*) AS n, count(DISTINCT land) AS l FROM back."back-ods"`, "1 row"); await shows([["12", "3"]], "a database opens as one, with its tables");

  await run("SELECT nothing FROM 'sales.csv'"); await p.locator("#b-got .bad", { hasText: 'Referenced column "nothing" not found' }).waitFor(); checks.push("a mistake is explained");
  await p.fill("#b-text", "select land,count(*) from 'sales.csv' where amount>5 group by land"); await p.click("#b-tidy");
  await p.waitForFunction(() => document.querySelector("#b-text").value.includes("\nFROM 'sales.csv'\nWHERE")); checks.push("a text can be laid out");
  await p.check("#b-live"); await p.fill("#b-text", "SELECT land FROM 'sales.csv' LIMIT 2"); await state("Preview"); await shows(2, "rows show up while typing", (x) => x.length);
  await p.uncheck("#b-live");

  await run("SELECT count(*) FROM range(100000000) a(i), range(1000) b(j) WHERE (i * j) % 7 = 3"); await p.waitForTimeout(300); await p.click("#b-stop"); await p.locator("#b-run").waitFor({ timeout: 6000 }); checks.push("a question can be stopped");
  await run("SELECT 41 + 1 AS x", "1 row"); await shows( [["42"]], "and the next one works");

  await run("SELECT i % 10 AS k, count(*) AS n FROM range(300000) t(i) JOIN range(1000) u(j) ON i = j GROUP BY k ORDER BY k", "10 rows"); await p.click('#b-looks button[value="plan"]'); await p.locator(".plan .most").waitFor();
  const steps = (await p.locator(".plan tbody b").allInnerTexts()); eq([steps[0], steps.includes("Hash join"), steps.filter((x) => x === "Generate series").length], ["Order by", true, 2], "a plan shows where the time goes");
  await run("EXPLAIN SELECT 1 AS a"); await p.locator(".plan .note", { hasText: "without doing it" }).waitFor(); checks.push("and EXPLAIN looks like one");
  await run("SELECT 41 + 1 AS x", "1 row");
  await p.selectOption("#b-pin", "new"); await p.locator("#b-board .figure", { hasText: "42" }).waitFor(); checks.push("an answer can be pinned to a board");
  await p.click('#b-tabs button[aria-label="New query"]'); await run("SELECT land, count(*) AS n FROM hashes('user:*') GROUP BY ALL ORDER BY land", "3 rows");
  await p.click('#b-looks button[value="plot"]'); await p.locator("#b-got svg").first().waitFor(); await p.selectOption("#b-pin", { index: 1 }); await p.locator("#b-board svg.chart").waitFor(); checks.push("and a chart of live keys next to it");
  const [f] = await Promise.all([p.waitForEvent("download"), p.click("#b-board >> text=Save as a file")]); await f.saveAs(dir + "/mine.board.json");
  const [bp] = await Promise.all([p.waitForEvent("download"), p.click("#b-board >> text=Save as a page")]); await bp.saveAs(dir + "/board.html");
  const wall = await b.newPage(); wall.on("console", (m) => { if (m.type() === "error") wrong.push(m.text()); }); await wall.goto("file://" + dir + "/board.html");
  eq([await wall.locator("article").count(), await wall.locator(".figure").innerText(), await wall.locator("svg").count(), await wall.locator("script, button").count()], [2, "42", 1, 0], "a board can be shown around as a page"); await wall.close();
  await p.click('#b-tabs button[aria-label="Close Board 1"]');
  await wipe(); await p.setInputFiles("#b-file", dir + "/mine.board.json"); await p.locator("#b-board svg.chart").waitFor(); eq(await p.locator("#b-board article").count(), 2, "a board can be saved and opened");
  await p.click('#b-tabs button[aria-label="New query"]');

  // Charts on a board that filter each other, and one range of time for all of them.
  const rows = Array.from({ length: 5000 }, (_, i) => ({ month: i % 12 + 1, day: i % 28 + 1, land: ["de", "fr", "se"][i % 7 % 3] })), many = (f) => rows.filter(f).length.toLocaleString("en-US");
  const odd = ["it's", 'a"b;--', "\\", "ü 100% _", "' OR 1=1 --", "$1", ""], bar = { kind: "bar", x: 0, y: [1], by: -1 };
  // A file comes to the front once it has been read, so that has to be over before a board is opened.
  await wipe(); await p.setInputFiles("#b-file", { name: "visits.csv", mimeType: "text/csv", buffer: Buffer.from("day,land\n" + rows.map((r) => `2026-${String(r.month).padStart(2, "0")}-${String(r.day).padStart(2, "0")},${r.land}\n`).join("")) }); await state("1,000 rows");
  await wipe(); await p.setInputFiles("#b-file", { name: "odd.csv", mimeType: "text/csv", buffer: Buffer.from("word,size,big,seen\n" + odd.map((w, i) => `${w && '"' + w.replaceAll('"', '""') + '"'},${i / 10},${9007199254740993n + BigInt(i)},2026-05-0${i + 1} 12:30:00\n`).join("")) }); await state("7 rows");
  const board = (name, tiles, more = {}) => JSON.stringify({ bloodkv: "board", name, every: 0, ...more, tiles: tiles.map(([title, query, plot]) => ({ title, query, look: plot ? "plot" : "rows", ...(plot ? { plot } : {}) })) }, null, 2);
  const open = async (text) => { await p.setInputFiles("#b-file", { name: "x.board.json", mimeType: "application/json", buffer: Buffer.from(text) }); await p.locator("#board-note", { hasText: "As of" }).waitFor(); };
  const text_now = async () => { const [f] = await Promise.all([p.waitForEvent("download"), p.click("#b-board >> text=Save as a file")]); await f.saveAs(dir + "/now.board.json"); return readFileSync(dir + "/now.board.json", "utf8"); };
  const tile = (n) => p.locator("#b-board .tile").nth(n), pick = (n, name) => tile(n).locator(`[aria-label^=${JSON.stringify(name)}]`).first().click();
  const soon = async (now, want, what) => { for (let i = 0; i < 80 && JSON.stringify(await now()) !== JSON.stringify(want); i++) await p.waitForTimeout(50); eq(await now(), want, what); };
  const tiles_say = (want, what) => soon(() => p.evaluate((n) => n.map((i) => document.querySelectorAll("#b-board .tile")[i]?.querySelector(".figure, .empty")?.textContent), Object.keys(want).map(Number)), Object.values(want), what);
  const chips = () => p.locator("#board-only button").evaluateAll((v) => v.map((x) => x.innerText.replace(/\s+/g, " "))), apart = () => p.locator("#b-board .left").allTextContents();

  const plain_board = board("Filters", [["Lands", "SELECT land, count(*) AS n FROM 'visits.csv' GROUP BY land ORDER BY land", bar], ["Months", "SELECT date_trunc('month', day) AS month, count(*) AS n FROM 'visits.csv' GROUP BY month ORDER BY month", { ...bar, kind: "line" }],
    ["All", "SELECT count(*) AS n FROM 'visits.csv'"], ["Guests", "SELECT count(*) AS n FROM hashes('user:*')"], ["Fixed", "SELECT 42 AS x"], ["Both", "SELECT strftime(s.day, '%Y-%m') AS month, land, count(*) AS n FROM 'visits.csv' s GROUP BY ALL ORDER BY month", { kind: "stack", x: 0, y: [2], by: 1 }]]);
  await open(plain_board); await tiles_say({ 2: "5,000", 3: "30", 4: "42" }, "a board without filters shows everything"); await soon(async () => [await chips(), await apart()], [[], ["", "", "", "", "", ""]], "and says nothing about filters");
  const before = sent.length; await pick(0, "de:"); await tiles_say({ 2: many((r) => r.land === "de"), 3: "10", 4: "42" }, "a click on a bar filters the others, files and live keys");
  const asked = sent.slice(before).map(([, d]) => d).filter((d) => d.includes("land")); eq([asked.length > 0, asked.every((d) => !/'de'|"de"[^\]]/.test(d) && JSON.parse(d).params[0] === "de")], [true, true], "the value travels apart from the question");
  eq([await tile(0).locator("[data-part]").count(), await tile(0).locator(".off").count(), await tile(0).locator('[aria-pressed="true"]').getAttribute("aria-label")], [3, 2, `de: ${many((r) => r.land === "de")}`], "the chart itself goes on to show all of its bars, the others pale");
  await soon(async () => [await chips(), await apart()], [["land de ×"], ["", "", "", "", "not filtered by land", ""]], "what is filtered can be seen, and what does not follow");
  eq(JSON.parse(await text_now()).only, [{ column: "land", is: "de", tile: 0 }], "the filter is part of the text of the board");
  await pick(0, "fr:"); await tiles_say({ 2: many((r) => r.land === "fr") }, "another bar takes its place"); await pick(0, "fr:"); await tiles_say({ 2: "5,000", 3: "30" }, "a second click takes the filter away");
  eq(await text_now(), plain_board, "and leaves nothing behind in the text");
  await pick(1, "2026-02:"); await tiles_say({ 2: many((r) => r.month === 2), 3: "30" }, "a point of a line stands for the whole month"); await pick(0, "se:"); await tiles_say({ 2: many((r) => r.month === 2 && r.land === "se"), 3: "10" }, "two filters at once");
  await soon(async () => [await chips(), await apart()], [["month 2026-02 ×", "land se ×"], ["", "", "", "not filtered by month", "not filtered by month, land", ""]], "each has its place");
  await p.locator("#board-only button").first().focus(); await p.keyboard.press("Enter"); await tiles_say({ 2: many((r) => r.land === "se") }, "a filter can be taken away with the keyboard"); await p.keyboard.press("Enter"); await tiles_say({ 2: "5,000" }, "and the next one after it");
  await pick(5, "2026-03 · fr:"); await tiles_say({ 2: many((r) => r.month === 3 && r.land === "fr") }, "a part of a stacked bar stands for both"); eq(JSON.parse(await text_now()).only, [{ column: "month", of: "day", is: "2026-03", from: "2026-03-01", until: "2026-04-01", tile: 5 }, { column: "land", is: "fr", tile: 5 }], "months that are text, too"); await pick(5, "2026-03 · fr:"); await tiles_say({ 2: "5,000" }, "and gives both back");
  await tile(5).locator(".keys [data-part]", { hasText: "se" }).click(); await tiles_say({ 2: many((r) => r.land === "se") }, "a name in the legend can be chosen as well");
  await tile(5).locator('[data-part][tabindex="0"]').focus(); await p.keyboard.press("Enter"); await tiles_say({ 2: "5,000" }, "a chart can be used with the keyboard"); await p.keyboard.press("ArrowLeft"); await p.keyboard.press(" "); await tiles_say({ 2: many((r) => r.land === "fr") }, "from part to part with the arrows");

  // What is chosen stays with its chart, with the board, and in what is shown around.
  await p.locator("#b-board article").nth(5).hover(); await p.click('[aria-label="Further to the front: Both"]'); await p.locator("#board-note", { hasText: "As of" }).waitFor(); await tile(4).locator(".off").first().waitFor(); eq(JSON.parse(await text_now()).only[0].tile, 4, "a chart that moves keeps its filter");
  const filtered = await text_now(), [shown_page] = await Promise.all([p.waitForEvent("download"), p.click("#b-board >> text=Save as a page")]); await shown_page.saveAs(dir + "/filtered.html"); eq(readFileSync(dir + "/filtered.html", "utf8").includes('<p class="note">Only land: fr</p>'), true, "a page to show around says what is left out");
  await p.click('#b-tabs button[aria-label="Close Filters"]'); await open(filtered); await tiles_say({ 2: many((r) => r.land === "fr"), 3: "10" }, "a board opens with its filters"); eq(await text_now(), filtered, "and is saved as the same text");
  await p.locator("label", { hasText: "Asks again" }).locator("select").selectOption("2"); await cmd("HSET", "user:30", "land", "fr", "age", "7"); await tiles_say({ 3: "11" }, "it keeps them when it asks again by itself"); await cmd("DEL", "user:30"); await tiles_say({ 3: "10" }, "every time");
  await p.locator("label", { hasText: "Asks again" }).locator("select").selectOption("0"); await p.locator("#board-only button").click(); await tiles_say({ 3: "30" }, "until they are taken away");

  // One range of time.
  const time = p.locator("#board-time select").first(); await time.selectOption("own"); await p.fill('#board-time [aria-label="From"]', "2026-02-10"); await p.fill('#board-time [aria-label="To"]', "2026-03-05");
  await tiles_say({ 2: many((r) => (r.month === 2 && r.day >= 10) || (r.month === 3 && r.day <= 5)), 3: "30" }, "one range of time for the whole board, both days included"); await soon(async () => [await chips(), (await apart())[3]], [["time 2026-02-10 to 2026-03-05 ×"], "not filtered by time"], "it can be seen as well");
  eq(JSON.parse(await text_now()).time, { from: "2026-02-10", to: "2026-03-05" }, "and is part of the text"); await pick(0, "de:"); await tiles_say({ 2: many((r) => r.land === "de" && ((r.month === 2 && r.day >= 10) || (r.month === 3 && r.day <= 5))) }, "together with a filter");
  await time.selectOption("7 days"); eq(JSON.parse(await text_now()).time, { last: "7 days" }, "or the last so many days"); await time.selectOption(""); await tiles_say({ 2: many((r) => r.land === "de") }, "or all of it"); await p.locator("#board-only button").click(); await tiles_say({ 2: "5,000" }, "and all is as before"); eq(JSON.parse(await text_now()).time, undefined, "in the text, too");
  const back = (h) => new Date(Date.now() - h * 36e5).toISOString().slice(0, 19).replace("T", " "); await cmd("HSET", "visit:1", "came", back(0.5), "left", back(0)); await cmd("HSET", "visit:2", "came", back(50), "left", back(0.2));
  await open(board("Visits", [["All", "SELECT count(*) AS n FROM hashes('visit:*')"], ["Left", "SELECT max(\"left\") IS NOT NULL AS n FROM hashes('visit:*')"], ["Counted", "SELECT count(\"left\") AS n FROM hashes('visit:*')"]], { time: { last: "3 hours" } }));
  await tiles_say({ 0: "1", 2: "2" }, "each question by the column of time that it speaks of, or by its first one"); eq(await p.locator("#board-time select").first().inputValue(), "3 hours", "a range that somebody wrote is one of the choices");
  await p.selectOption("#board-by select", "left"); await tiles_say({ 0: "2", 2: "2" }, "or by the one that is chosen"); await p.selectOption("#board-by select", "came"); await tiles_say({ 0: "1", 2: "1" }, "for all");

  // Any value: quotes, nothing at all, numbers that JavaScript would round, ranges, moments.
  await open(board("Odd", [["Words", "SELECT word, count(*) AS n FROM 'odd.csv' GROUP BY word", { ...bar, kind: "pie" }], ["Sizes", "SELECT size FROM 'odd.csv'", { kind: "histogram", x: 0, y: [], by: -1 }], ["Points", "SELECT seen, size FROM 'odd.csv'", { ...bar, kind: "dots" }], ["Which", "SELECT string_agg(coalesce(word, 'none'), ' + ' ORDER BY size) AS w FROM 'odd.csv'"], ["Big", "SELECT big, 1 AS n FROM 'odd.csv'", { ...bar, kind: "heat", by: 1 }], ["Lost", "SELECT upper(word) AS word, count(*) AS n FROM 'odd.csv' GROUP BY 1 ORDER BY 1", bar]], { only: [{ column: "word", is: odd[0] }] }));
  await tiles_say({ 3: odd[0] }, "a filter that somebody wrote"); await tile(0).locator("[data-part]").click({ position: { x: 4, y: 87 } }); await tiles_say({ 3: odd.map((x) => x || "none").join(" + ") }, "a click on the slice that is left takes it away");
  for (const w of odd) { await open(board("Odd one", [["Which", "SELECT string_agg(coalesce(word, 'none'), ' + ') AS w FROM 'odd.csv'"], ["One", "SELECT word, 1 AS n FROM 'odd.csv' WHERE word IS NOT DISTINCT FROM " + (w ? `'${w.replaceAll("'", "''")}'` : "NULL"), bar]])); await tile(1).locator("[data-part]").click(); await tiles_say({ 0: w || "none" }, `the value ${w || "(empty)"}`); await p.click('#b-tabs button[aria-label="Close Odd one"]'); }
  await p.locator("#b-tabs .pick").getByText("Odd", { exact: true }).click(); await tile(1).locator('[aria-label^="0.2 to"]').click(); await tiles_say({ 3: odd.slice(2, 4).join(" + ") }, "a bar of a distribution is a range"); await tile(1).locator('[aria-label^="0.2 to"]').click();
  await tile(2).locator("[data-part]").nth(3).click(); await tiles_say({ 3: odd[3] }, "a point"); await tile(2).locator("[data-part]").nth(3).click(); await tile(4).locator('[aria-label^="9007199254740994"]').click(); await tiles_say({ 3: odd[1] }, "a number that JavaScript would round"); await tile(4).locator('[aria-label^="9007199254740994"]').click();
  await pick(5, "IT'S:"); await tiles_say({ 3: odd.map((x) => x || "none").join(" + ") }, "a value that was worked out is not looked for in the file"); await soon(async () => (await apart())[3], "not filtered by word", "and the board says so");
  // The same question in other words: a filter gets to the file, wherever it stands in it.
  const F = "'visits.csv'", ways = [`FROM ${F} SELECT count(*)`, `SELECT count(v.day) FROM ${F} v`, `SELECT count(visits.day) FROM ${F};`, `SELECT count(*) FROM read_csv(${F})`, `SELECT count(*) -- FROM 'x', "land"\nFROM/**/${F} -- the end\n;`, `WITH a AS (SELECT * FROM ${F}), b(n) AS (SELECT count(*) FROM a) SELECT n FROM b`, `SELECT (SELECT count(*) FROM ((SELECT * FROM ${F})))`,
    `SELECT count(*) FROM (${F} v JOIN (SELECT 1 AS one) ON one = 1)`, `SELECT count(*) FROM range(1), ${F}`, `SELECT count(*) FROM ${F} WHERE extract(year FROM day) = 2026 AND land IS DISTINCT FROM 'x' AND land <> E'\\' FROM \\''`, `SELECT count(*) FROM ${F} WHERE day IN (SELECT day FROM ${F})`, `SELECT sum(n) FROM (SELECT land AS where_from, count(*) AS n FROM ${F} GROUP BY 1)`];
  await open(board("Ways", ways.map((q, i) => ["Way " + i, q]), { only: [{ column: "Land", is: "de" }] })); await tiles_say(Object.fromEntries(ways.map((_, i) => [i, many((r) => r.land === "de")])), "a filter gets to the file, however the question is written");
  await p.locator("#board-only button").click(); await tiles_say(Object.fromEntries(ways.map((_, i) => [i, "5,000"])), "and all of them can be asked without");
  // One that was made before there were filters, in both orders in which its parts have been written.
  const old = JSON.stringify({ bloodkv: "board", name: "Old", every: 0, tiles: [{ title: "A", query: "SELECT land, count(*) AS n FROM 'visits.csv' GROUP BY land", look: "plot", plot: { ...bar, z: 1 }, wide: false }, { title: "B", query: "SELECT 1 AS x;", look: "rows", wide: true, then: "-1m" }, { title: "C", query: "SELECT land, count(*) AS n FROM 'visits.csv' GROUP BY land", look: "plot", wide: true, plot: bar }] }, null, 2);
  await open(old); await tiles_say({ 1: "1" }, "an old board opens"); eq(await text_now(), old, "and stays the same text");
  for (const n of ["Old", "Ways", "Odd", "Visits", "Filters"]) await p.click(`#b-tabs button[aria-label="Close ${n}"]`);
  await p.click('#b-tabs button[aria-label="New query"]');

  // Notebooks: SQL, words and charts in one plain file.
  await p.click("#b-tabs >> text=+ Notebook"); await p.locator("#b-note h1", { hasText: "A notebook" }).waitFor(); await p.click("#note-all"); await p.locator("#b-note svg.chart").waitFor(); checks.push("a new notebook has words and a chart");
  const note = "-- %% [markdown]\n-- # Sales\n-- What **sells** <b>best</b>, see [docs](https://example.com/x).\n--\n-- - one\n-- - two\n\n-- %% By land {\"chart\":\"bar\",\"x\":\"land\",\"y\":[\"n\"]}\nSELECT land, count(*) AS n FROM hashes('user:*') GROUP BY land ORDER BY land\n\n-- %% {\"fold\":true}\nSELECT 6 * 7 AS answer\n\n-- %% Oops\nSELECT nothing\n\n-- %%\nSELECT 'never'\n";
  await p.setInputFiles("#b-file", { name: "sales notes.sql", mimeType: "application/sql", buffer: Buffer.from(note) });
  await p.locator("#b-note .words strong", { hasText: "sells" }).waitFor(); eq(await p.locator("#b-note .words b").count(), 0, "words are never markup of the page");
  eq(await p.locator("#b-note .words a").getAttribute("rel"), "noopener noreferrer", "a link does not tell where it comes from");
  eq([await p.locator("#b-note article").count(), await p.locator("#b-note .got > *").count()], [5, 0], "a notebook that is opened asks nothing by itself");
  await p.click("#note-all"); await p.locator("#b-note .bad", { hasText: "nothing" }).waitFor(); await p.locator("#note-state", { hasText: "Stopped at a mistake" }).waitFor();
  eq([await p.locator("#b-note .figure").innerText(), await p.locator('#b-note .got[data-cell="1"] svg.chart').count(), await p.locator('#b-note .got[data-cell="4"] > *').count()], ["42", 1, 0], "all cells run, up to the first mistake");
  await p.fill('#b-note textarea[aria-label="SQL of cell 4"]', "SELECT 1 AS a, 'x|y' AS b"); await p.press('#b-note textarea[aria-label="SQL of cell 4"]', "Control+Enter"); await p.locator('#b-note .got[data-cell="3"] td', { hasText: "x|y" }).waitFor(); checks.push("a cell can be changed and run alone");
  await p.locator('#b-note .got[data-cell="1"] select').first().selectOption("line"); await p.locator("#b-note .words").click(); await p.fill('#b-note textarea[aria-label="Text of cell 1"]', "# Sold"); await p.press('#b-note textarea[aria-label="Text of cell 1"]', "Escape"); await p.locator("#b-note h1", { hasText: "Sold" }).waitFor();
  const saved = async (how) => { const [f] = await Promise.all([p.waitForEvent("download"), p.selectOption('#b-note select[aria-label="Save the notebook"]', how)]); await f.saveAs(dir + "/note." + how); return [f.suggestedFilename(), readFileSync(dir + "/note." + how, "utf8")]; };
  const [name, plain] = await saved("sql"); eq(name, "sales notes.sql", "it is saved under its name");
  eq(plain, note.replace(/^[^]*?(?=\n\n-- %% By)/, "-- %% [markdown]\n-- # Sold").replace('"bar"', '"line"').replace("-- %% Oops\nSELECT nothing", "-- %% Oops\nSELECT 1 AS a, 'x|y' AS b"), "and comes back as the same text");
  const [, md] = await saved("md"); eq([md.startsWith("# Sold\n"), md.includes("```sql\nSELECT 6 * 7 AS answer\n```\n\n| answer |"), md.includes("x\\|y")], [true, true, true], "as Markdown");
  const nb = JSON.parse((await saved("ipynb"))[1]); eq(nb.cells.map((c) => [c.cell_type, Object.keys(c.outputs?.[0]?.data || {})[0] || null]), [["markdown", null], ["code", "image/svg+xml"], ["code", "text/html"], ["code", "text/html"], ["code", null]], "for Jupyter");
  await saved("html"); const alone = await b.newPage(), asks = []; alone.on("request", (r) => asks.push(r.url())); alone.on("console", (m) => { if (m.type() === "error") wrong.push(m.text()); }); await alone.goto("file://" + dir + "/note.html");
  eq([await alone.locator("h1").innerText(), await alone.locator("svg").count(), await alone.locator(".figure").innerText(), await alone.locator("button, input, script, textarea, select").count(), asks.length], ["Sold", 1, "42", 0, 1], "and as a page that needs no server"); await alone.close();
  await p.click("#b-note >> text=As plain SQL"); eq(await p.inputValue("#b-text"), plain, "it can be changed as plain SQL"); await p.click("#b-cells"); await p.locator("#b-note h1").waitFor(); checks.push("and be a notebook again");
  await p.click('#b-tabs button[aria-label="New query"]');

  await cmd("HSET", "user:0", "age", "99"); await run("SELECT max(age) AS oldest FROM hashes('user:*')", "1 row"); await shows( [["99"]], "keys are always current");
  await p.reload(); await p.locator("#b-text").waitFor(); eq(await p.inputValue("#b-text"), "SELECT max(age) AS oldest FROM hashes('user:*')", "the text is there after a reload");
  await p.setViewportSize({ width: 360, height: 700 }); eq(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, "it fits a phone");
  await p.click("#leave"); await p.locator("#login").waitFor(); eq(await p.evaluate(() => Object.keys(localStorage).filter((k) => /tabs|past/.test(k))), [], "who signs out leaves no questions behind");
  eq(sent.every(([u]) => u.startsWith(at)), true, "nothing is fetched from anywhere else");
  eq(wrong, [], "the browser has nothing to complain about");
  await b.close();
  console.log(`${checks.length} checks`);
})().catch(async (e) => {
  console.error(e.message.split("\n").slice(0, 12).join("\n"), "\nafter:", checks.at(-1), "\npage:", (await page?.innerText("body").catch(() => ""))?.slice(0, 1200));
  process.exit(1);
});
