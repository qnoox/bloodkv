// A time of which nobody knows what was there, in the dashboard: node past.js PORT FOLDER SENTENCE MS (run by past.py)
const { chromium } = require("playwright"), { writeFileSync } = require("node:fs");
const [port, dir, want, since] = process.argv.slice(2), at = `http://127.0.0.1:${port}`;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); };

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 } }), wrong = [], open = async (name, text) => { writeFileSync(`${dir}/${name}`, text); await p.setInputFiles("#b-file", `${dir}/${name}`); };
  p.setDefaultTimeout(8000); p.on("pageerror", (e) => wrong.push(e.message));
  const now = "SELECT 'now' AS at, count(*) AS n FROM keys()", then = "SELECT 'an hour ago' AS at, count(*) AS n FROM keys(as_of = '-1h')", plot = { kind: "bar", x: 0, y: [1], by: -1 };
  const line = (text) => p.waitForFunction((text) => document.querySelector(".past p")?.textContent.trim() === text, text).catch(async () => { throw new Error(`the timeline says ${JSON.stringify(await p.locator(".past p").textContent())}, not ${text}`); });
  const clock = await p.evaluate((ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }), Number(since)), cmd = (...a) => p.evaluate((a) => fetch("/", { method: "POST", body: JSON.stringify(a) }).then((r) => r.json()), a);
  await p.goto(at); await cmd("SET", "b", "1"); await p.reload(); await p.click('[data-key="a"]'); await line(`No changes on record. Known from ${clock} on.`);
  await p.click('[data-key="b"]'); await line(`Pick a moment to see what the key was. Known from ${clock} on.`);
  await cmd("CONFIG", "SET", "appendonly", "no"); await line("Pick a moment to see what the key was."); await cmd("CONFIG", "SET", "appendonly", "yes"); await p.locator(".past .since", { hasText: "Known from" }).waitFor();
  await p.goto(at + "/#sql"); await p.locator("#b-text").waitFor();
  await p.fill("#b-text", now); await p.selectOption("#b-then", "-1h"); await p.press("#b-text", "Control+Enter");
  await p.locator("#b-got .bad").waitFor(); eq([await p.locator("#b-got .bad").innerText(), await p.locator("#b-got .sheet").count()], [want, 0], "a question says it");

  const tile = (title, query, more) => ({ title, query, look: "plot", plot, wide: false, ...more });
  await open("x.board.json", JSON.stringify({ bloodkv: "board", name: "Past", every: 0, tiles: [tile("Then", now, { then: "-1h" }), tile("Both", `${then} UNION ALL ${now}`), tile("Now", now), tile("A table", then, { look: "rows" })] }));
  await p.locator("#b-board .tile").nth(3).locator(".bad").waitFor();
  eq(await p.evaluate(() => [...document.querySelectorAll("#b-board .tile")].map((x) => [x.querySelector(".bad")?.textContent || "", x.querySelectorAll("svg").length])), [[want, 0], [want, 0], ["", 1], [want, 0]], "so does a board, and shows what it can");

  await open("x.sql", `-- %% [markdown]\n-- # Then and now\n\n-- %% Now {"chart":"bar","x":"at","y":["n"]}\n${now}\n\n-- %% Both {"chart":"bar","x":"at","y":["n"]}\n${then} UNION ALL ${now}\n`);
  await p.click("#note-all"); await p.locator("#b-note .bad").waitFor();
  eq([await p.locator("#b-note .bad").allInnerTexts(), await p.locator("#b-note svg.chart").count()], [[want], 1], "and a notebook");
  eq(wrong, [], "nothing went wrong in the page");
  await b.close();
})().catch((e) => { console.error(e.message); process.exit(1); });
