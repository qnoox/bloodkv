"use strict";
// The kinds of keys, found in their names alone: user:1 and user:2 are of the kind user:*, and user:2:cart is of the kind user:*:cart.
// Nothing of a browser is in here. The page runs it in its worker, the tests run it with node.

/** What divides a name, the strongest first. Only one of them does, so that a:b.c has two places and not three. */
const KIND_SPLIT = [":", "/", "|", "."];
/** What divides a place in a name, once there are too many different words in it. */
const KIND_FINER = ["/", "|", ".", "-", "_", " ", "=", "+", "#", "@", ","];
/** So many different words in one place are names of something. Where nothing but numbers follows, they may well be kinds: lock:7, cache:8. */
const KIND_MANY = 15, KIND_MANY_BARE = 40;
/** Longer names are looked at up to here, and those with more places up to there. */
const KIND_LONG = 300, KIND_DEEP = 12;
/** Names without any order would make thousands of kinds. This many are enough to look at. */
const KIND_MOST = 150;

// Inside of this file a \0 is a star. A name never has one there: whatever stands behind a control character is not looked at.
const STAR = "\0", NUMBER = "\x01", TAIL = "\x02";
const WHOLE = new RegExp(String.raw`(?<![\p{L}\p{N}])(?:${[
  String.raw`[^\s:/|{}]+@[^\s:/|{}@]+\.\p{L}{2,}`,                                                  // an e-mail address
  String.raw`\d{4}-\d\d-\d\d[T ]\d\d:?\d\d(?::?\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?`,              // a moment
  String.raw`[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}`,                                 // a UUID
  String.raw`(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}|(?:::ffff:)?\d{1,3}(?:\.\d{1,3}){3}`,               // an address
  String.raw`(?:[23][0-9a-f]{3}|f[cd][0-9a-f]{2}|fe80)(?::[0-9a-f]{1,4}){0,6}::(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?`,
  String.raw`\d{4}-\d\d(?:-\d\d)?`,                                                                 // a day, a month
].join("|")})(?![\p{L}\p{N}])`, "gu");
/** A number of a kind that JavaScript finds in all alphabets. */
const DIGITS = /\p{Nd}+/gu, WORD = /[\p{L}\p{M}\p{N}]+/gu, LETTER = /[^\0\s:/|.,_{}-]/u;

/** How often letters, capitals and digits take turns, for each character. In words that is rare. */
function turns(t) {
  let n = 0, was = 0;
  for (let i = 0; i < t.length; i++) { const c = t.charCodeAt(i), now = c < 58 ? 1 : c < 91 ? 2 : 3; if (c === 45 || c === 95) continue; if (was && now !== was) n++; was = now; }
  return n / t.length;
}
/** Does this look as if it had been made by chance? Capitals next to each other are rare in words, too: CamelCase has none. */
function by_chance(t) {
  if (!/^[\w-]+$/.test(t)) return false;
  const runs = t.match(/\d+/g)?.length || 0;
  if (/^(?:[0-9a-f]+|[0-9A-F]+)$/.test(t) && runs && (t.length >= 16 || (t.length >= 6 && t.split(/(?<=\d)(?=\D)|(?<=\D)(?=\d)/).length > 2))) return true;
  return (t.length >= 12 && runs > 1 && turns(t) >= 0.25) || (t.length >= 20 && turns(t) >= 0.3 && (runs > 0) + (t.match(/[A-Z]{2,}/g)?.length || 0) > 1);
}
/** One place of a name with a mark for every number and every id. The numbers go to `nums`: one that is always the same stays as it is. */
function masked(t, nums) {
  // Ids that may have - and _ in them, behind words that do not belong to them.
  const long = /^((?:(?:[A-Z]?[a-z]{2,}|[A-Z]{3,})[-_])*)([\w-]{16,})={0,2}$/.exec(t);
  if (long && /[a-z]/.test(long[2]) && /[A-Z]/.test(long[2]) && turns(long[2]) >= 0.35 && by_chance(long[2])) return long[1] + STAR;
  return t.replace(WORD, (w) => {
    if (!/\p{Nd}/u.test(w)) return w;
    if (/^\p{Nd}+$/u.test(w)) { nums.push(w); return NUMBER; }
    if (by_chance(w)) return STAR;
    return w.replace(DIGITS, (d) => { nums.push(d); return TAIL; });
  });
}

/** SQL shows bytes that are no text as \\xFF, and in such a name also those that are: \\x3A for a colon. This is how it reads. */
const ODD = /\\x[89A-F][0-9A-F]/;
const read_odd = (t) => (ODD.test(t) ? t.replace(/\\x([2-7][0-9A-F])/g, (_, h) => String.fromCharCode(parseInt(h, 16))) : t);

const INSIDE = "\x04\x05\x06\x07";
/** A name as places: what divides it, and the words in between. */
function places(name) {
  name = read_odd(name);
  let end = name.length > KIND_LONG ? KIND_LONG : -1;
  // What stands before bytes that are no text is part of the same id.
  const odd = /\\x[89A-F][0-9A-F]|\uFFFD/.exec(name); if (odd && (end < 0 || odd.index < end)) end = Math.max(...KIND_SPLIT.map((s) => name.lastIndexOf(s, odd.index - 1) + 1));
  const ctl = /[\0-\x1f\x7f]/.exec(name); if (ctl && (end < 0 || ctl.index < end)) end = ctl.index;
  let t = end < 0 ? name : name.slice(0, end) + STAR;
  if (t.includes("{")) t = t.replace(/\{[^{}]*\}/g, (g) => g.replace(/[:/|.]/g, (s) => INSIDE[KIND_SPLIT.indexOf(s)]));
  t = t.replace(WHOLE, STAR);
  const sep = KIND_SPLIT.find((s) => t.includes(s)) || "", v = sep ? t.split(sep, KIND_DEEP) : [t];
  if (v.length === KIND_DEEP) v[KIND_DEEP - 1] = STAR;
  return { sep, words: v.map((w) => { const nums = [], m = masked(w.replace(/[\x04-\x07]/g, (c) => KIND_SPLIT[INSIDE.indexOf(c)]), nums); return { text: m.replace(/\0{2,}/g, STAR), nums, size: w.length }; }) };
}

// ---- names that begin in the same way, as a tree ----

const branch = () => ({ n: 0, end: [], kids: new Map(), nums: [], sizes: new Set() });
function grow(root, words, what) {
  let at = root; at.n++;
  for (const { text, nums, size } of words) {
    let k = at.kids.get(text); if (!k) at.kids.set(text, k = branch());
    k.n++; if (k.sizes.size < 2) k.sizes.add(size);
    nums.forEach((x, i) => { const s = k.nums[i] ||= new Set(); if (s.size < 2) s.add(x); });
    at = k;
  }
  at.end.push(what);
}
/** Puts the second one into the first. */
function unite(a, b) {
  a.n += b.n; for (const x of b.end) a.end.push(x); for (const x of b.sizes) if (a.sizes.size < 2) a.sizes.add(x);
  for (const [t, k] of b.kids) { const was = a.kids.get(t); if (was) unite(was, k); else a.kids.set(t, k); }
}
const put = (kids, t, k) => { const was = kids.get(t); if (was) unite(was, k); else kids.set(t, k); };
/** All ways from here to an end, as texts. */
function ways(node, sep, front, out) {
  if (node.end.length) out.push([front ?? "", node.end]);
  for (const [t, k] of node.kids) ways(k, sep, front === null ? t : front + sep + t, out);
  return out;
}

function settle(node, sep, finer) {
  const kids = new Map();
  for (const [t, k] of node.kids) {
    // The 1 in :1:page and the 1 in v1 stay when there is no other.
    let i = 0;
    const name = t.replace(/[\x01\x02]/g, (c) => { const s = k.nums[i++], [x] = s || []; return s?.size === 1 && x.length <= 3 && (c === TAIL || k.n >= 10) ? x : STAR; });
    k.nums = []; put(kids, name, k);
  }
  node.kids = kids;
  for (const k of kids.values()) settle(k, sep, finer);
  // An id without a digit looks like a word. It is as long as the others.
  for (const [t, k] of kids) {
    const at = t.indexOf(STAR), [long] = k.sizes; if (at < 0 || k.sizes.size !== 1 || k.n < 4 || long - t.length < 7) continue;
    for (const [w, x] of kids) if (w !== t && x.sizes.size === 1 && x.sizes.has(long) && x.n * 4 <= k.n && w.startsWith(t.slice(0, at)) && w.endsWith(t.slice(at + 1)) && /^[\w\0-]+$/.test(w.slice(at, w.length - t.length + at + 1))) { kids.delete(w); unite(k, x); }
  }
  // Words that go on in the same way are names, when there are many of them.
  const same = new Map(), join = new Set();
  for (const [t, k] of kids) if (t !== STAR && t) for (const w of new Set(ways(k, sep, null, []).map(([x]) => x))) { const as = w + (t.includes(STAR) ? "\n" : ""), l = same.get(as); if (l) l.push(t); else same.set(as, [t]); }
  for (const [w, l] of same) if (l.length > (w.trim() && !LETTER.test(w) ? KIND_MANY_BARE : KIND_MANY)) for (const t of l) join.add(t);
  if (!join.size) return;
  const as = finer_ones([...join], finer), touched = new Set();
  for (const t of join) { const k = kids.get(t); kids.delete(t); put(kids, as.get(t), k); touched.add(as.get(t)); }
  for (const t of touched) settle(kids.get(t), sep, finer);
}

/** What many words of one place have in common: user_anna and user_bob become user_*. */
function finer_ones(words, seps) {
  if (words.every((w) => /^\{[^{}]*\}$/.test(w))) { const m = finer_ones(words.map((w) => w.slice(1, -1)), seps); return new Map(words.map((w) => [w, `{${m.get(w.slice(1, -1))}}`])); }
  for (const [i, s] of seps.entries()) {
    if (words.filter((w) => w.includes(s)).length * 2 < words.length) continue;
    const root = branch(); for (const w of words) grow(root, w.split(s, KIND_DEEP).map((x, i) => (i < KIND_DEEP - 1 ? x : STAR)).map((text) => ({ text, nums: [], size: text.length })), w);
    settle(root, s, seps.slice(i + 1));
    const main = ways(root, s, null, []).filter(([t, v]) => LETTER.test(t) && v.length * 20 >= words.length);
    if (main.length && main.length <= 5 && main.reduce((n, [, v]) => n + v.length, 0) * 5 >= words.length * 4) { const in_main = new Set(main.flatMap(([, v]) => v)), few = words.length - in_main.size <= KIND_MANY; return new Map([...words.map((w) => [w, few ? w : STAR]), ...main.flatMap(([t, v]) => v.map((w) => [w, t]))]); }
  }
  return new Map(words.map((w) => [w, STAR]));
}

// ---- kinds ----

/** The kinds in a list of names, the most frequent first. A kind has the `parts` between its stars, how many of the names are of it (`n`), what divides a name
 *  and was `seen` inside of a star, and `some` of the names. All of them are in `names`. It finds more when the names are all of one type. */
function kinds_of(names) {
  const roots = new Map(), found = new Map();
  for (const name of names) { const { sep, words } = places(name); if (!roots.has(sep)) roots.set(sep, branch()); grow(roots.get(sep), words, name); }
  for (const [sep, root] of roots) {
    settle(root, sep, KIND_FINER);
    for (const [t, v] of ways(root, sep, null, [])) { const text = LETTER.test(t) || !t.includes(STAR) ? t.replace(/\0{2,}/g, STAR) : t.replace(/[^\0:/|.]/g, "").replace(/\0{2,}/g, STAR); const was = found.get(text); if (was) was.push(...v); else found.set(text, v); }
  }
  const all = new Map();
  for (const [text, v] of found) { const as = begun_alike(text, v), was = all.get(as); if (was) was.push(...v); else all.set(as, v); }
  if (all.size > KIND_MOST) all_the_same(all, names.length);
  return [...all].map(([text, v]) => { const k = { parts: text.split(STAR), n: v.length, seen: "", some: [], names: v }; look_into(k, v); return k; }).sort((a, b) => b.n - a.n);
}
/** Draws the smallest ones together by how they begin, and what is still too small after that into one. */
function all_the_same(all, total) {
  for (const front of [(t) => { const s = KIND_SPLIT.find((x) => t.includes(x)), w = s && t.split(s, 1)[0]; return w && LETTER.test(w) && !w.includes(STAR) ? w + s + STAR : STAR; }, () => STAR]) {
    if (all.size <= KIND_MOST) return;
    const small = [...all].sort((a, b) => b[1].length - a[1].length).slice(KIND_MOST / 2).filter(([, v]) => v.length * 100 < total);
    for (const [t, v] of small) { all.delete(t); const as = front(t), was = all.get(as); if (was) for (const n of v) was.push(n); else all.set(as, v); }
  }
}
const with_stars = (parts) => new RegExp(`^${parts.map(plainly).join("([^]*?)")}$`, "u");
/** A word that stands right before every id, with nothing in between, belongs to the pattern. */
function begun_alike(text, names) {
  if (names.length < 8 || !text.includes(STAR)) return text;
  const parts = text.split(STAR), all = with_stars(parts); let common = null;
  for (const n of names) {
    const v = (all.exec(read_odd(n)) || []).slice(1); if (!v.length) return text;
    if (common) common.forEach((c, i) => { let j = 0; while (j < c.length && c[j] === v[i][j]) j++; common[i] = c.slice(0, j); }); else common = v.map((x) => /^\p{Ll}*/u.exec(x)[0]);
    if (common.every((c) => c.length < 3)) return text;
  }
  return parts.map((p, i) => p + (common[i]?.length > 2 ? common[i] : "")).join(STAR);
}
const DIVIDE = ":/|.-_";
/** Notes what stands inside of the stars, and keeps some of the names. */
function look_into(k, names) {
  const all = with_stars(k.parts), seen = new Set(k.seen);
  for (const n of names) {
    if (k.some.length < 20) k.some.push(n);
    if (ODD.test(n)) k.odd = true;
    if (seen.size < DIVIDE.length) for (const x of (all.exec(read_odd(n)) || []).slice(1)) for (const s of DIVIDE) if (x.includes(s)) seen.add(s);
  }
  k.seen = [...seen].join("");
}
const plainly = (t) => t.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");

const lift = (t) => t.replace(/\\/g, "\\\\").replace(/[*?[]/g, "[$&]");
/** The pattern as Redis writes it, which GLOB in SQL reads as well. */
const kind_glob = (k) => k.glob ?? k.parts.map(lift).join("*");
/** The pattern for eyes: a * in a name looks like a star. */
const kind_name = (k) => k.glob ?? k.parts.join("*");
/** What a star of this kind cannot hold: user:* is not meant to be user:1:cart. */
const barred_in = (k) => [...DIVIDE].filter((s) => !k.seen.includes(s) && k.parts.length > 1);
/** The names of this kind, as a regular expression that both JavaScript and SQL read. For SQL, some of the names may not be text as a whole. */
function kind_rule(k, in_sql) {
  if (k.glob !== undefined) return k.glob.replace(/\\([^])|\[(\^?)((?:\\[^]|[^\]\\])*)\]|([^])/gu, (_, off, not, set, c) => (off ? plainly(off) : set !== undefined ? `[${not}${set.replace(/\\([^])|([^\w-])/gu, (_, a, b) => plainly(a || b).replace("-", "\\-")) || "\\s\\S"}]` : c === "*" ? "[\\s\\S]*" : c === "?" ? "[\\s\\S]" : plainly(c)));
  if (in_sql && k.odd) return k.parts.map((p) => [...p].map((c) => (c > " " && c <= "~" ? `(?:${plainly(c)}|\\\\x${c.charCodeAt(0).toString(16).toUpperCase()})` : plainly(c))).join("")).join("[\\s\\S]*");
  const no = barred_in(k).join("").replace("-", "\\-"); return k.parts.map(plainly).join(no ? `[^${no}]*` : "[\\s\\S]*");
}
const fits_kind = (k, name) => (k.re ||= new RegExp(`^(?:${kind_rule(k)})$`, "u")).test(k.odd ? read_odd(name) : name);
/** The most exact ones first, and those that somebody has typed before all others: a name belongs to the first that fits. */
const by_rank = (a, b) => (b.glob !== undefined) - (a.glob !== undefined) || b.parts.join("").length - a.parts.join("").length || a.parts.length - b.parts.length || (kind_glob(a) < kind_glob(b) ? -1 : 1);

const same_kind = (k) => (k.type || "") + "\n" + kind_glob(k);
/** Adds kinds that were found later, in names that fitted none. */
function more_kinds(old, more) {
  const v = old.map((k) => ({ ...k, re: undefined })), at = new Map(v.map((k) => [same_kind(k), k]));
  for (const k of more) { const was = at.get(same_kind(k)); if (!was) { v.push(k); continue; } was.seen = [...new Set(was.seen + k.seen)].join(""); was.n += k.n; was.odd ||= k.odd; was.some = [...was.some, ...k.some].slice(0, 20); }
  return v;
}

/** What has to stand in a WHERE so that `k` keeps to its own among `others` of the same type, as conditions in SQL. None when the pattern does that already. */
function only_kind(k, others, all_known = true) {
  if (k.parts.length < 2 || k.glob !== undefined) return [];
  const glob = new RegExp(`^${k.parts.map(plainly).join("[^]*")}$`, "u"), text = k.parts.join(""), out = [], count = (t, s) => t.split(s).length - 1;
  let near = others.filter((o) => o !== k && kind_glob(o) !== kind_glob(k) && o.some.some((n) => glob.test(n) && !fits_kind(k, n) || glob.test(n) && by_rank(o, k) < 0));
  const lit = (t) => "'" + t.replaceAll("'", "''") + "'";
  for (const s of barred_in(k)) {
    const over = (n) => count(n, s) > count(text, s), hit = near.some((o) => o.some.some((n) => glob.test(n) && over(n)));
    if (!hit && (all_known || !KIND_SPLIT.some((x) => x === s && text.includes(s)))) continue;
    // With one star it can stand where the star is. Otherwise what divides is counted.
    out.push(`key NOT GLOB ${lit(k.parts.length === 2 ? k.parts.map(lift).join(`*${s}*`) : "*" + (s + "*").repeat(count(text, s) + 1))}`);
    near = near.filter((o) => o.some.some((n) => glob.test(n) && !over(n)));
  }
  const one = near.filter((o) => o.parts.length < 2).map((o) => lit(o.parts[0]));
  for (const o of near) if (o.parts.length > 1) out.push(o.odd ? `NOT regexp_full_match(key, ${lit(kind_rule(o, true))})` : `key NOT GLOB ${lit(kind_glob(o))}`);
  if (one.length) out.push(one.length === 1 ? `key <> ${one[0]}` : `key NOT IN (${one.join(", ")})`);
  return out;
}

/** A pattern that somebody has typed, as a kind. A star in it takes everything. */
const kind_from = (glob) => ({ glob, parts: glob.split("*"), n: 0, seen: DIVIDE, some: [] });

if (typeof module === "object") module.exports = { kinds_of, kind_name, kind_glob, kind_rule, fits_kind, by_rank, more_kinds, only_kind, kind_from };
