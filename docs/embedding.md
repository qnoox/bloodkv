# Inside your program

The server is one way to use the engine. It also comes without: as a C library that any language can load, and as a WebAssembly module.

|  | Server | Library | WebAssembly |
|---|---|---|---|
| Data types, JSON, vectors, queues, locks, limits | ✓ | ✓ | ✓ |
| Transactions | ✓ | ✓ | ✓ |
| Durable files | ✓ | ✓, the same ones | `save` and `load` |
| `HISTORY`, `ASOF`, `REVERT` | ✓ | ✓ | |
| Several programs at once, pub/sub, scripts, users, HTTP | ✓ | | |
| Size | 4.3 MB | 1.9 MB | 390 KB compressed |

## The C library

`make lib` builds `build/libbloodkv.so` (`.dylib` on macOS) and `build/bloodkv.h`. Five functions:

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

The folder is the server's. Close it here and start `bloodkv --dir` on it, or the other way round. Only one of them can have it open at a time.

[`examples/embed/hello.c`](../examples/embed/hello.c) is a whole program.

## Python

`pip install bloodkv`, from the first release on. It is [one file of 100 lines](../examples/embed/bloodkv.py) on nothing but `ctypes`, with the library next to it:

```python
from bloodkv import BloodKV

db = BloodKV("data")
db("ZADD", "scores", 10, "ann")
db.all([["INCR", "n"], ["GET", "n"]])
db("HISTORY", "n")
```

Other languages take about as much: anything that can call C can do this.

## Browsers, Node, Bun, Deno and the edge

`npm install bloodkv`, from the first release on, with types for TypeScript. Or `make wasm`, which builds `build/bloodkv.wasm` and puts [`bloodkv.mjs`](../wasm/bloodkv.mjs) next to it. The module imports nothing.

```js
import { open } from "bloodkv";                     // or "./bloodkv.mjs"

const db = await open();
db("SET", "hello", "world", "EX", 60);
db("GET", "hello");                                  // "world"
db.atomic([["INCR", "n"], ["LPUSH", "log", "hi"]]);  // [1, 1]
const bytes = db.save();                             // for IndexedDB, a file, R2 ...
(await open()).load(bytes);
```

A call takes a few microseconds, since there is no network in between. The same leaderboard code, or cache, or vector search, can run in a test, in a browser tab and against the server.

## Blood

The packages are ordinary Blood packages. `engine` is the data with every command, `store` the files, `pocket` the engine behind a single call. `engine` and `pocket` have `caps: []`: the compiler guarantees that they touch no file, no socket and no clock.

```blood
let p = pocket.Pocket.new(seed, 16)
let at: u64 = 0
while p.next(us, request, mut at) != .End {}
let replies = p.out.b
```
