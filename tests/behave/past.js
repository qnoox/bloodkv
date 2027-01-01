// A time of which nobody knows what was there, in the dashboard: node past.js PORT FOLDER SENTENCE (run by past.py)
const { chromium } = require("playwright"), { writeFileSync } = require("node:fs");
const [port, dir, want] = process.argv.slice(2), at = `http://127.0.0.1:${port}`;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}\n  got  ${JSON.stringify(got)}\n  want ${JSON.stringify(want)}`); };

(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 800 } }), wrong = [], open = async (name, text) => { writeFileSync(`${dir}/${name}`, text); await p.setInputFiles("#b-file", `${dir}/${name}`); };
  p.setDefaultTimeout(8000); p.on("pageerror", (e) => wrong.push(e.message));
  const now = "SELECT 'now' AS at, count(*) AS n FROM keys()", then = "SELECT 'an hour ago' AS at, count(*) AS n FROM keys(as_of = '-1h')", plot = { kind: "bar", x: 0, y: [1], by: -1 };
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
