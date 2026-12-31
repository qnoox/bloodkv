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
  await p.locator("#b-tree button", { hasText: "user:*" }).waitFor();
  checks.push("the keys of the server are there");

  await p.uncheck("#b-live");
  await wipe(); await p.setInputFiles("#b-file", dir + "/sales.csv"); await state("1,000 rows");
  await shows(["2026-01-01", "de", "0.5"], "a file that is opened shows its rows", (x) => x[0]);
  await run("SELECT land, count(*) AS n, sum(amount) AS sold FROM 'sales.csv' GROUP BY land ORDER BY land", "3 rows");
  await shows([["de", "1667"], ["fr", "1667"], ["se", "1666"]], "a question about a file", (x) => x.map((r) => r.slice(0, 2)));
  eq(sent.some(([, d]) => d.includes("sales.csv")), false, "nothing about it goes to the server");

  await run("SELECT s.land, count(*) AS n FROM 'sales.csv' s JOIN hashes('user:*') u ON u.land = s.land GROUP BY ALL ORDER BY 1", "3 rows");
  await shows(["16670", "16670", "16660"], "a file and live keys in one question", (x) => x.map((r) => r[1]));
  await run("SELECT max(age) AS oldest FROM hashes('user:*')", "1 row"); await shows( [["49"]], "keys alone");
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
