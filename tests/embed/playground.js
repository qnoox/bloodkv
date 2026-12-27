// The playground in a real browser: the dashboard with the engine inside, as WebAssembly.
//   node tests/embed/playground.js build/playground
const { chromium } = require("playwright");
const { createServer } = require("node:http"), { readFileSync } = require("node:fs"), { strictEqual: eq, match } = require("node:assert");
const TYPES = { html: "text/html", js: "text/javascript", mjs: "text/javascript", css: "text/css", svg: "image/svg+xml", wasm: "application/wasm" };

(async () => {
  const wrong = [];
  const files = createServer((q, a) => {
    const f = q.url === "/kv/" ? "index.html" : q.url.replace(/^\/kv\//, "");
    try { const d = readFileSync(`${process.argv[2]}/${f}`); a.setHeader("Content-Type", TYPES[f.split(".").pop()]); a.end(d); } catch { wrong.push(q.url); a.writeHead(404).end(); }
  });
  await new Promise((f) => files.listen(0, "127.0.0.1", f));
  const browser = await chromium.launch(), page = await browser.newPage();
  page.on("pageerror", (e) => wrong.push(e.message)); page.on("console", (m) => m.type() === "error" && wrong.push(m.text()));
  try {
    await page.goto(`http://127.0.0.1:${files.address().port}/kv/`); // not at the root, as on GitHub Pages
    await page.click('button[data-key="user:1001"]');
    await page.click(".past li:nth-child(3) button");
    match(await page.locator("#view").innerText(), /"visits": 4/);
    await page.getByRole("button", { name: "Bring this back" }).click();
    await page.locator(".past li", { hasText: "REVERT" }).waitFor();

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
    await ask("NONSENSE", /unknown command/);

    await page.click('a[href="#activity"]');
    await page.locator("#commands td", { hasText: "PTTL" }).waitFor();
    eq(await page.locator("#trouble").isVisible(), false);
    eq(wrong.join("\n"), "");
  } finally { await browser.close(); files.close(); }
  console.log("playground.js: ok");
})().catch((e) => { console.error(e); process.exit(1); });
