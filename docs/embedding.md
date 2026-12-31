# Inside your program

The server is one way to use the engine. It also comes without: as a C library that any language can load, and as a WebAssembly module.

|  | Server | Library | WebAssembly |
|---|---|---|---|
| Data types, JSON, vectors, search, queues, locks, limits | ✓ | ✓ | ✓ |
| Transactions | ✓ | ✓ | ✓ |
| Durable | ✓, files | ✓, the same ones | ✓, in the browser's storage |
| `HISTORY`, `ASOF`, `REVERT` | ✓ | ✓ | ✓ |
| Several programs at once, pub/sub, scripts, users, HTTP | ✓ | | |
| Size | 19 MB, dashboard and SQL included | 3.8 MB | 2.8 MB, 1 MB compressed |

## The C library

`make lib` builds `build/libbloodkv.so` (`.dylib` on macOS) and `build/bloodkv.h`. [On Windows](install.md#windows) it is `bloodkv.dll`. Five functions:

```c
uint64_t bkv_open (const uint8_t *dir, size_t n, uint32_t flags, uint64_t *why);
int64_t  bkv_run  (uint64_t db, const uint8_t *cmds, size_t n, uint8_t *out, size_t cap, uint64_t *rest);
int64_t  bkv_take (uint64_t rest, uint8_t *out, size_t cap);
int32_t  bkv_sync (uint64_t db);
int32_t  bkv_close(uint64_t db);
```

- `bkv_open` opens a folder, or a database in memory when the name is empty. On failure it returns 0 and `why` is a number for `bkv_take`, which fetches the reason.
- `bkv_run` runs commands and returns the length of the replies. Requests are what a Redis client sends: arrays of strings, or plain lines such as `INCR n\r\n`. If the replies do not fit into `out`, nothing is written and `rest` is a number for `bkv_take`.
- `flags` 1 has every change on the disk before `bkv_run` returns. Otherwise files are synced once a second, and `bkv_sync` does it at once. Either way, a program that crashes loses nothing that `bkv_run` has answered.
- Any thread may call at any time. Calls to one database take turns.

The folder is the server's. Close it here and start `bloodkv --dir` on it, or the other way round. Only one of them can have it open at a time. The library has no cipher: [encrypted files](encryption.md) it refuses, and leaves them as they are.

[`examples/embed/hello.c`](../examples/embed/hello.c) is a whole program.

## Python

[One line with `pip`](install.md#without-building) installs it on Linux, and the server comes with it. Elsewhere, `make lib` and copy [`bloodkv.py`](../examples/embed/bloodkv.py) next to `build/libbloodkv.so`. It is [one file of 100 lines](../examples/embed/bloodkv.py) on nothing but `ctypes`, with the library next to it:

```python
from bloodkv import BloodKV

db = BloodKV("data")
db("ZADD", "scores", 10, "ann")
db.all([["INCR", "n"], ["GET", "n"]])
db("HISTORY", "n")
```

Other languages take about as much: anything that can call C can do this.

## Browsers, Node, Bun, Deno and the edge

[One line with `npm`](install.md#without-building) installs it, with types for TypeScript. Or `make wasm` builds `build/bloodkv.wasm` and puts [`bloodkv.mjs`](../wasm/bloodkv.mjs) next to it. The module imports nothing.

```js
import { open } from "bloodkv";                     // or "./bloodkv.mjs"

const db = await open();                             // in memory
db("SET", "hello", "world", "EX", 60);
db("GET", "hello");                                  // "world"
db.atomic([["INCR", "n"], ["LPUSH", "log", "hi"]]);  // [1, 1]
```

A call takes a few microseconds, since there is no network in between. The same leaderboard code, or cache, or vector search, can run in a test, in a browser tab and against the server.

### Data that survives a reload

```js
const db = await open({ name: "app" });
db("JSON.SET", "draft", "$", '{"text":"Dear"}');
```

With a name, everything stays in this browser, in IndexedDB. Calls are as fast as before, since they do not wait: what changed is stored right after them, all of it or nothing. `await db.sync()` waits until it is there, for example before you tell somebody that it is saved. Only one tab at a time can have a database open; for another one, `open` fails and says so.

Browsers may clear what a site has stored when they run out of room. [`navigator.storage.persist()`](https://developer.mozilla.org/en-US/docs/Web/API/StorageManager/persist) asks them not to.

### The past

A database with a name remembers its past, like the server. One in memory does if you want it to:

```js
const db = await open({ history: true });            // or { hours: 1, bytes: 1_000_000 }
db("SET", "price", 10);
db("SET", "price", 99);
db("HISTORY", "price");                              // [[1767225600123, ["SET", "price", "99"]], [..., ["SET", "price", "10"]]]
db("ASOF", "-5m", "GET", "price");
db("REVERT", "price", "-5m");                        // undo
```

JavaScript's clock knows only milliseconds, and a call takes less than that. So here `ASOF` with the time of a change shows what all changes of that millisecond have made, not what was there before them as on a server. [Ids](time-travel.md#two-changes-in-one-millisecond) tell them apart:

```js
db("HISTORY", "price", "WITHIDS");                   // [["1767225600123-1", ["SET", "price", "99"]], ["1767225600123-0", ["SET", "price", "10"]]]
db("ASOF", "1767225600123-0", "GET", "price");       // "10"
```

The last 24 hours are kept, and 16 MB of them at most, if you do not say otherwise.

### Somewhere else

`db.save()` gives everything as bytes, for a file, R2, or wherever you like, and `db.load(bytes)` adds that to a database. To store every change by itself where there is no IndexedDB, give `open` a `keeper`, three small functions that put pieces of files somewhere and bring them back. What they have to do is written above `browser` in [`bloodkv.mjs`](../wasm/bloodkv.mjs), which is one, too.

## Blood

The packages are ordinary Blood packages. `engine` is the data with every command, `store` the files, `pocket` the engine behind a single call, `home` that with files. `engine` and `pocket` have `caps: []`: the compiler guarantees that they touch no file, no socket and no clock.

```blood
let p = pocket.Pocket.new(seed, 16)
let at: u64 = 0
while p.next(us, request, mut at) != .End {}
let replies = p.out.b
```
