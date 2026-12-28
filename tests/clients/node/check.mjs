// What every file here shares: counting checks, and saying how it went.
import assert from "node:assert";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
export const port = Number(process.env.PORT);
export const tls = Number(process.env.TLS_PORT || 0); // the encrypted port, if there is one
export const authority = () => readFileSync(process.env.CA);
let n = 0;
export const eq = (got, want) => { n++; assert.deepEqual(got, want); };
export const ok = (x, why) => { n++; assert.ok(x, why); };
export const fails = async (p, text) => { n++; await assert.rejects(p, (e) => String(e.message).includes(text)); };
export const done = (lib) => {
  const v = JSON.parse(readFileSync(new URL(`./node_modules/${lib}/package.json`, import.meta.url))).version;
  console.log(`${lib} ${v}: ${n} checks`);
  process.exit(0);
};
