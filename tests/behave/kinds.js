// The kinds of keys that web/kinds.js finds in names: node kinds.js [PORT] (run by kinds.py). The formats are those of the libraries as they are published.
// With a server, its SQL has to find the same keys for each kind.
const { kinds_of, kind_name, kind_glob, kind_rule, fits_kind, by_rank, more_kinds, only_kind, kind_from } = require("../../web/kinds.js");

// ---- dice that always fall the same way ----
let seed = 7;
const dice = (n) => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return Math.floor((seed / 2 ** 32) * n); };
const from = (abc, n) => Array.from({ length: n }, () => abc[dice(abc.length)]).join("");
const HEX = "0123456789abcdef", LOW = "abcdefghijklmnopqrstuvwxyz", ALL = LOW + LOW.toUpperCase() + "0123456789";
const two = (n) => String(n).padStart(2, "0");
const WORDS = "anna bob carla dimitri elena farid gosia henrik ines jonas kofi lena marek nadia oskar petra quentin rosa sami tove ulla viktor wanda xenia yusuf zoe".split(" ");
const make = {
  int: () => String(1 + dice(900000)), few: () => String(1 + dice(9)), hex: (n) => from(HEX, n), any: (n) => from(ALL, n), url: (n) => from(ALL + "-_", n), caps: (n) => from("0123456789ABCDEFGHJKMNPQRSTVWXYZ", n), alnum: (n) => from(LOW + "0123456789", n),
  uuid: () => [8, 4, 4, 4, 12].map((n) => from(HEX, n)).join("-"), date: () => `2026-${two(1 + dice(12))}-${two(1 + dice(28))}`, day: () => `26${two(1 + dice(12))}${two(1 + dice(28))}`, ms: () => String(1798000000000 + dice(900000000)),
  at: () => `${make.date()}T${two(dice(24))}:${two(dice(60))}:${two(dice(60))}Z`, ip: () => [10, dice(256), dice(256), dice(256)].join("."), ip6: () => `2001:db8:${from(HEX, 3)}::${1 + dice(999)}`, mail: () => `${make.name()}@example.com`,
  name: () => WORDS[dice(26)] + WORDS[dice(26)], word: () => from(LOW, 4 + dice(6)), clock: () => `${dice(24)}:${dice(60)}`, 日: () => from("東京大阪名古屋福岡札幌仙台広島", 4), я: () => from("абвгдежзиклмнопрст", 7),
};
const fill = (t) => t.replace(/<([^<>\d]+)(\d*)>/gu, (_, w, n) => make[w](Number(n)));

// ---- the table: how many, what they look like, what they should be called ----
const same = (...v) => v.map((x) => [1, x, x]);
const TABLE = {
  "Celery 5.7": [[400, "celery-task-meta-<uuid>", "celery-task-meta-*"], [9, "celery-taskset-meta-<uuid>", "celery-taskset-meta-*"], ...same("_kombu.binding.celery", "_kombu.binding.celeryev", "_kombu.binding.celery.pidbox", "unacked", "unacked_index", "celery"), [3, "celery\x06\x16<few>", "celery*"]],
  "BullMQ 6.9": [[300, "bull:mail:<int>", "bull:mail:*"], [40, "bull:mail:<int>:logs", "bull:mail:*:logs"], [20, "bull:mail:<int>:lock", "bull:mail:*:lock"], [30, "bull:mail:repeat:<hex32>:<ms>", "bull:mail:repeat:*:*"], ...same(..."wait active completed failed delayed prioritized id meta events stalled-check marker pc repeat".split(" ").map((x) => "bull:mail:" + x))],
  "Bull 4.16, many queues": [[600, "bull:<word>:<int>", "bull:*:*"], [200, "bull:<word>:completed", "bull:*:completed"], [200, "bull:<word>:wait", "bull:*:wait"]],
  "Sidekiq 8.1": [...same("queue:default", "queue:mailers", "queue:low", "queues", "processes", "schedule", "retry", "dead", "stat:processed", "stat:failed"), [60, "stat:processed:<date>", "stat:processed:*"], [60, "stat:failed:<date>", "stat:failed:*"], [80, "j|<day>|<clock>", "j|*|*:*"], [12, "it-<hex24>", "it-*"], [5, "worker-7f:<int>:<hex12>", "worker-7f:*:*"], [5, "worker-7f:<int>:<hex12>:work", "worker-7f:*:*:work"]],
  "Resque 3.3": [...same("resque:queues", "resque:workers", "resque:queue:default", "resque:stat:processed", "resque:stat:failed", "resque:failed"), [8, "resque:worker:app.example:<int>:default", "resque:worker:app.example:*:default"]],
  "Spring Session": [[250, "spring:session:sessions:<uuid>", "spring:session:sessions:*"], [250, "spring:session:sessions:expires:<uuid>", "spring:session:sessions:expires:*"], [40, "spring:session:expirations:<ms>", "spring:session:expirations:*"],
    [90, "spring:session:index:org.springframework.session.FindByIndexNameSessionRepository.PRINCIPAL_NAME_INDEX_NAME:<name>", "spring:session:index:org.springframework.session.FindByIndexNameSessionRepository.PRINCIPAL_NAME_INDEX_NAME:*"]],
  "Spring Data": [[200, "books::<int>", "books::*"], [30, "prices::<word>", "prices::*"], [200, "people:<uuid>", "people:*"], [200, "people:<uuid>:idx", "people:*:idx"], [50, "people:<uuid>:phantom", "people:*:phantom"], [60, "people:firstname:<name>", "people:firstname:*"], ...same("people")],
  "Django 6.1": [[300, ":1:django.contrib.sessions.cache<alnum32>", ":1:django.contrib.sessions.cache*"], [80, ":1:views.decorators.cache.cache_page..GET.<hex32>.<hex32>.en-us.UTC", ":1:views.decorators.cache.cache_page..GET.*.*.en-us.UTC"], [80, ":1:views.decorators.cache.cache_header..<hex32>.en-us.UTC", ":1:views.decorators.cache.cache_header..*.en-us.UTC"], [30, ":1:template.cache.sidebar.<hex32>", ":1:template.cache.sidebar.*"], ...same(":1:settings")],
  "Laravel 11": [...same("laravel_database_queues:default", "laravel_database_queues:default:reserved", "laravel_database_queues:default:delayed", "laravel_database_queues:default:notify"), [200, "laravel_cache_<any40>", "laravel_cache_*"], [70, "laravel_cache_<hex40>:timer", "laravel_cache_*:timer"]],
  "Laravel 12, Horizon": [[200, "laravel-cache-<any40>", "laravel-cache-*"], [90, "laravel_horizon:<uuid>", "laravel_horizon:*"], ...same("laravel_horizon:recent_jobs", "laravel_horizon:failed_jobs", "laravel_horizon:completed_jobs", "laravel_horizon:pending_jobs", "laravel_horizon:masters", "laravel_horizon:supervisors")],
  "Rails 8.1": [[120, "views/products/index:<hex32>/products/<int>", "views/products/index:*/products/*"], [200, "2::<hex64>", "2::*"], [50, "app:users/<int>-<ms>", "app:users/*-*"]],
  "Auth.js 2.11": [[200, "user:<uuid>", "user:*"], [200, "user:session:<uuid>", "user:session:*"], [200, "user:session:by-user-id:<uuid>", "user:session:by-user-id:*"], [90, "user:email:<mail>", "user:email:*"], [60, "user:account:google:<int>", "user:account:google:*"], [90, "user:account:by-user-id:<uuid>", "user:account:by-user-id:*"], [40, "user:token:<mail>:<hex64>", "user:token:*:*"]],
  "rate limiters": [[150, "rl:<ip>", "rl:*"], [150, "rlflx:<ip>", "rlflx:*"], [40, "rlflx:<ip6>", "rlflx:*"], [90, "@upstash/ratelimit:<ip>:<int>", "@upstash/ratelimit:*:*"], [90, "LIMITS:LIMITER/<ip>/index/10/1/minute", "LIMITS:LIMITER/*/index/10/1/minute"], [90, "rack::attack:<int>:req/ip:<ip>", "rack::attack:*:req/ip:*"], [50, "rack::attack:<int>:logins/email:<mail>", "rack::attack:*:logins/email:*"]],
  "sessions": [[300, "sess:<url32>", "sess:*"], [90, "session:<url43>", "session:*"], [90, "arq:result:<hex32>", "arq:result:*"], [90, "rq:job:<uuid>", "rq:job:*"]],
  "dramatiq, huey": [...same("dramatiq:default", "dramatiq:default.msgs", "dramatiq:default.XQ", "dramatiq:default.XQ.msgs", "dramatiq:default.DQ", "dramatiq:__heartbeats__", "huey.schedule.app", "huey.results.app"), [12, "dramatiq:__acks__.<uuid>.default", "dramatiq:__acks__.*.default"]],
  "hash tags": [[200, "asynq:{default}:t:<uuid>", "asynq:{default}:t:*"], ...same("asynq:{default}:pending", "asynq:{default}:scheduled", "asynq:queues"), [4, "asynq:servers:{web:<int>:<uuid>}", "asynq:servers:{web:*:*}"], [300, "{tenant<int>}:order:<int>", "{tenant*}:order:*"], [300, "{user:<int>}:cart", "{user:*}:cart"], [200, "{<word>}:invoice:<int>", "{*}:invoice:*"]],
  "dots, slashes, bars": [[200, "stats.views.<date>", "stats.views.*"], [200, "stats.clicks.<date>.<int>", "stats.clicks.*.*"], [200, "/api/v1/items/<int>", "/api/v1/items/*"], [200, "/api/v1/items/<int>/reviews", "/api/v1/items/*/reviews"], [90, "cache|en|<int>", "cache|en|*"], [90, "log/<at>", "log/*"]],
  "nothing but - and _": [[200, "cart_<int>", "cart_*"], [200, "cart_<int>_items", "cart_*_items"], [90, "user-<int>-profile", "user-*-profile"], [200, "member_<name>_seen", "member_*_seen"], [90, "tmp-<caps26>", "tmp-*"], ...same("maintenance_mode", "online_users", "config")],
  "people by name": [[300, "user:<name>", "user:*"], [300, "user:<name>:cart", "user:*:cart"], [300, "user:<name>:settings", "user:*:settings"]],
  "tenants in front": [[400, "<word>:order:<int>", "*:order:*"], [400, "<word>:user:<int>:cart", "*:user:*:cart"]],
  "kinds in front, not names": Array.from({ length: 22 }, (_, i) => [20, `${"lock cache queue cart order invoice price stock photo label badge event group match level score offer visit token quota media draft".split(" ")[i]}:<int>`, `${"lock cache queue cart order invoice price stock photo label badge event group match level score offer visit token quota media draft".split(" ")[i]}:*`]),
  "pages in a cache": [[300, "page:/en/shop/<word>", "page:/en/shop/*"], [300, "page:/de/shop/<word>", "page:/de/shop/*"]],
  "requests in a cache": [[300, "cache:GET:/api/v1/items/<int>?page=<few>", "cache:GET:/api/v1/items/*?page=*"], [300, "cache:GET:/api/v1/items/<int>", "cache:GET:/api/v1/items/*"]],
  "no pattern": [[300, "<uuid>", "*"], [300, "<hex32>", "*"], [90, "<int>", "*"], [90, "<word>", "*"]],
  "other alphabets": [[200, "用户:<int>", "用户:*"], [200, "用户:<int>:购物车", "用户:*:购物车"], [200, "город:<я>", "город:*"], [200, "店舗:<日>", "店舗:*"], [60, "مستخدم:<int>", "مستخدم:*"], [30, "Straße_<int>", "Straße_*"], [30, "🛒:<int>", "🛒:*"], ...["٤٢", "١٧", "٩٩"].map((x) => [1, "صفحة:" + x, "صفحة:*"])],
  // As SQL shows bytes that are no text.
  "binary names": [[90, "s\\x65\\x73\\x73\\x3A\\xFF\\x3A<any6>", "sess:*"], [90, "sess:<any2>\\xFE\\x31", "sess:*"], [20, "bits:\0\x01<any3>", "bits:*"], [30, "\\xAC\\xED\\x00\\x05t\\x00", "*"]],
  "what a pattern means": [[30, "odd*<int>", "odd**"], [30, "odd?<int>", "odd?*"], [30, "odd[1]<int>", "odd[1]*"], [30, "it's:<int>", "it's:*"], [30, "back\\slash:<int>", "back\\slash:*"], [30, "<img src=x onerror=alert(<int>)>", "<img src=x onerror=alert(*)>"], ...same("%_%", "'; DROP TABLE keys; --", "new\nline")],
  "very long ones": [[30, "blob:" + "x".repeat(400) + "<int>", "blob:" + "x".repeat(400) + "*"], [30, "z".repeat(320) + "<word>", "z".repeat(320) + "*"]],
};

const wrong = []; let checks = 0;
const eq = (got, want, what) => { checks++; const a = JSON.stringify(got), b = JSON.stringify(want); if (a !== b) wrong.push(`${what}\n  got  ${a.slice(0, 1500)}\n  want ${b.slice(0, 1500)}`); };
const rows = Object.entries(TABLE).map(([lib, l]) => [lib, l.map(([n, t, want]) => [Array.from({ length: n }, () => fill(t)), want.replace(/[\x00-\x1f].*/s, "*")])]);
/** Every name belongs to the kind that it was made for, and to no other. */
function look(lib, l, extra = "") {
  const names = [...new Set(l.flatMap(([v]) => v))]; for (let i = names.length; i > 1;) { const j = dice(i--);[names[i], names[j]] = [names[j], names[i]]; }
  const found = kinds_of(names), rank = [...found].sort(by_rank), of = (n) => { const k = rank.find((k) => fits_kind(k, n)); return k ? kind_name(k) : null; };
  eq(found.map(kind_name).sort(), [...new Set(l.map(([, w]) => w))].sort(), `${lib}: the kinds${extra}`);
  eq([...new Set(l.flatMap(([v, w]) => v.filter((n) => of(n) !== w).map((n) => [n.slice(0, 80), of(n), w])))].slice(0, 3), [], `${lib}: every name to its own${extra}`);
  eq(found.reduce((n, k) => n + k.n, 0), names.length, `${lib}: none is counted twice${extra}`);
  return found;
}
for (const [lib, l] of rows) look(lib, l);

// All of them in one place, as in a real one, where the same words mean different things. Some may be drawn together then, but none is lost, and it is quick.
const app = rows.filter(([lib]) => !/tenants|not names|alphabets|binary|means|long|no pattern|nothing but|many queues/.test(lib)).flatMap(([, l]) => l);
look("all at once", app);

// ---- quick, whatever the names are ----
const quick = (what, make, most = 150, limit = 5000) => { const v = Array.from({ length: 10000 }, make), t = performance.now(), k = kinds_of(v), ms = performance.now() - t; checks++; if (k.length > most || ms > limit) wrong.push(`${what}: ${k.length} kinds in ${ms.toFixed(0)} ms`); if (process.env.SHOW) console.log(what.padEnd(50), String(k.length).padStart(4), "kinds", ms.toFixed(0).padStart(6), "ms ", k.slice(0, 4).map((x) => kind_name(x) + " " + x.n).join(", ").slice(0, 120)); return k; };
quick("a usual one", () => fill(["user:<int>", "user:<int>:cart", "session:<hex24>", "{tenant<int>}:order:<int>", "stats.views.<date>", "cache:GET:/api/v1/items/<int>?page=<few>", "<uuid>"][dice(7)]), 7);
eq(quick("a million different ones", () => from(ALL + ":-_.", 5 + dice(30))).length <= 150, true, "names without any order do not become thousands of kinds");
quick("one with 200 places", (_, i) => Array.from({ length: 200 }, () => from(LOW, 1)).join(":"));
quick("long and full of what divides", () => from(":/|.-_{}@ a1", 300));
quick("as many as possible that look like an address", () => "a-".repeat(140) + "@" + from(LOW, 8), 150, 4000);
quick("hex and colons", () => from("0123456789abcdef::", 250), 150, 4000);
quick("the same beginning, 300 long", () => "x".repeat(280) + from(LOW, 9));
quick("control characters", () => from("\0\x01\x02\x03\x04\x05:a1", 12));

// ---- the question for each kind shows its own keys, and only those ----
async function on(port) {
  const s = require("node:net").connect(port, "127.0.0.1"), at = `http://127.0.0.1:${port}/sql`;
  let got = "", want = 0, done; s.on("data", (d) => { got += d.toString("latin1"); while (want && got.includes("\r\n")) { got = got.slice(got.indexOf("\r\n") + 2); if (!--want) done(); } });
  const send = (cmds) => new Promise((yes) => { done = yes; want = cmds.length; s.write(Buffer.concat(cmds.flatMap((c) => [Buffer.from(`*${c.length}\r\n`), ...c.flatMap((x) => { const b = Buffer.isBuffer(x) ? x : Buffer.from(x); return [Buffer.from(`$${b.length}\r\n`), b, Buffer.from("\r\n")]; })]))); });
  const raw = (n) => (/\\x[89A-F][0-9A-F]/.test(n) ? Buffer.concat(n.split(/(\\x[0-9A-F]{2})/).map((x) => (/^\\x[0-9A-F]{2}$/.test(x) ? Buffer.from(x.slice(2), "hex") : Buffer.from(x)))) : n);
  const ask = async (query) => { const x = await (await fetch(at, { method: "POST", body: JSON.stringify({ query }) })).json(); if (x.error) throw new Error(`${x.error}\n${query}`); return x.result.rows.map((r) => r[0]); };
  const lit = (t) => "'" + t.replaceAll("'", "''") + "'";
  for (const [lib, l] of [...rows, ["all at once", app]]) {
    const names = [...new Set(l.flatMap(([v]) => v))]; await send([["FLUSHALL"], ...names.map((n) => ["SET", raw(n), "1"])]);
    const all = await ask("SELECT key FROM keys()"), found = kinds_of(all), rank = [...found].sort(by_rank); eq(all.length, names.length, `${lib}: all of them are on the server`);
    for (const k of found) {
      const mine = all.filter((n) => rank.find((x) => fits_kind(x, n)) === k).sort(), w = only_kind(k, found);
      eq((await ask(`SELECT key FROM strings(${lit(kind_glob(k))})${w.length ? ` WHERE ${w.join(" AND ")}` : ""}`)).sort(), mine, `${lib}: the question for ${kind_name(k)} ${w.join(" AND ")}`);
      eq((await ask(`SELECT key FROM keys() WHERE regexp_full_match(key, ${lit(kind_rule(k, true))})`)).filter((n) => !mine.includes(n)).filter((n) => rank.find((x) => fits_kind(x, n)) === k), [], `${lib}: the rule of ${kind_name(k)}`);
      eq((await ask(`SELECT key FROM keys() WHERE NOT regexp_full_match(key, ${lit(kind_rule(k, true))})`)).filter((n) => mine.includes(n)), [], `${lib}: the rule of ${kind_name(k)} leaves nothing out`);
    }
  }
  s.end();
}

// ---- patterns that somebody types ----
const typed = (glob, name, want) => eq(fits_kind(kind_from(glob), name), want, `${glob} and ${name}`);
typed("user:*", "user:1:cart", true); typed("user:?", "user:12", false); typed("user:[12]", "user:2", true); typed("user:[^12]", "user:2", false); typed("a\\*b", "a*b", true); typed("a\\*b", "axb", false); typed("a.b", "axb", false); typed("(a|b)*", "a", false); typed("[a-c]x", "bx", true);

const finish = () => { if (wrong.length) { console.error(wrong.slice(0, 20).join("\n")); process.exit(1); } console.log(`kinds.js: ok, ${checks} checks`); };
if (process.argv[2]) on(process.argv[2]).then(finish, (e) => { console.error(e); process.exit(1); }); else finish();
