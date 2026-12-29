# BloodKV, inside your program

A key-value store with the commands of Redis, as one WebAssembly module: strings, hashes, lists, sets, sorted sets, streams, JSON, vectors, queues, locks, rate limits. It runs in Node, Bun, Deno, browsers and workers at the edge. No server, no dependencies.

```sh
npm install bloodkv
```

```js
import { open } from "bloodkv";

const db = await open();
db("SET", "hello", "world", "EX", 60);
db("GET", "hello");                                  // "world"

db("ZADD", "scores", 310, "ann", 280, "bob");
db("ZRANGE", "scores", 0, 9, "REV", "WITHSCORES");   // ["ann", "310", "bob", "280"]

db.atomic([["INCR", "n"], ["LPUSH", "log", "hi"]]);  // [1, 1]
```

A call takes a few microseconds, since there is no network in between.

**In a browser, it can stay.** With a name, everything is kept in IndexedDB and there again after a reload:

```js
const db = await open({ name: "app" });
```

**It remembers.** With a name, or with `open({ history: true })`, every key has a past:

```js
db("SET", "price", 10);
db("SET", "price", 99);
db("HISTORY", "price");                              // every change, with its time
db("ASOF", "-5m", "GET", "price");                   // what it was five minutes ago
db("REVERT", "price", "-5m");                        // undo
```

**Anywhere else**, `db.save()` gives everything as bytes, and `db.load(bytes)` brings it back.

For several programs at once there is [the server](https://github.com/qnoox/bloodkv), which takes the same commands from every Redis client.

**In a worker at the edge**, hand over the module: `import wasm from "bloodkv/bloodkv.wasm"; const db = await open(wasm);`

[All commands](https://github.com/qnoox/bloodkv/blob/main/docs/commands.md) · [More about embedding](https://github.com/qnoox/bloodkv/blob/main/docs/embedding.md)
