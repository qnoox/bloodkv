# Inside your program

The server is one way to use the engine. It also comes without: as a C library that any language can load, and as a WebAssembly module.

|  | Server | Library | WebAssembly |
|---|---|---|---|
| Data types, JSON, vectors, search, queues, locks, limits | ✓ | ✓ | ✓ |
| Transactions | ✓ | ✓ | ✓ |
| Durable | ✓, files | ✓, the same ones | ✓, in the browser's storage |
| `HISTORY`, `ASOF`, `REVERT` | ✓ | ✓ | ✓ |
| [SQL](#sql) | ✓ | ✓, a second file | ✓, a second file |
| Several programs at once, pub/sub, scripts, users, HTTP | ✓ | | |
| Size | 19 MB, dashboard and SQL included | 3.6 MB | 2.7 MB, 1 MB compressed |
| What SQL adds | | 8.7 MB, 4.2 MB compressed | 6.3 MB, 2.4 MB compressed |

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

[One line with `pip`](install.md#without-building) installs it on Linux, and the server comes with it. Elsewhere, `make lib` and copy [`bloodkv.py`](../examples/embed/bloodkv.py) next to `build/libbloodkv.so`. It is [one file](../examples/embed/bloodkv.py) on nothing but `ctypes`, with the library next to it:

```python
from bloodkv import BloodKV

db = BloodKV("data")
db("ZADD", "scores", 10, "ann")
db.all([["INCR", "n"], ["GET", "n"]])
db("HISTORY", "n")
```

Another language needs about 100 lines, without SQL: anything that can call C can do this.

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

## SQL

[The same SQL](sql.md) as on the server, about [keys](sql.md#keys-as-tables), [tables](sql.md#tables) and files, without a server:

```python
db.sql("SELECT name, age FROM hashes('user:*') WHERE age > ?", [30])      # [('Ana', 31)]
db.sql("SELECT land, sum(amount) AS total FROM 'sales.csv' GROUP BY land")[0]["total"]
db.sql("COPY 'users.csv' TO hashes('user:{id}')")
db.sql("SELECT * FROM hashes('user:*')", as_of="-1h")
```

```js
await db.sql("SELECT name, age FROM hashes('user:*') WHERE age > ?", [30]);   // [{ name: "Ana", age: 31 }]
```

It is in a file of its own, which the first question loads: `libbloodkv-sql.so` or `bloodkv-sql.wasm`. Both come with the packages, and `make lib` and `make wasm` build them next to the others. Whoever has no questions can delete them, and a page in the browser never fetches the second one.

### Values

| | Python | JavaScript |
|---|---|---|
| Integers | `int` | `number`, or `bigint` where that is not exact |
| `DOUBLE`, `FLOAT` | `float` | `number` |
| `DECIMAL` | `decimal.Decimal` | the digits as a string |
| `DATE`, `TIMESTAMP` | `date`, `datetime` | `Date`, in UTC |
| `TIMESTAMPTZ` | `datetime` in UTC | `Date` |
| `TIME`, `INTERVAL` | `time`, `timedelta` with months of 30 days | string |
| `BLOB` | `bytes` | `Uint8Array` |
| `JSON` | what is in it | what is in it |
| Lists, `STRUCT`, `MAP` | `list`, `dict`, `dict` | array, object, `Map` |
| `UUID` | `uuid.UUID` | string |
| `NULL` | `None` | `null` |

What the language has no value for stays a string, such as the date `infinity`. A `datetime` has only microseconds and a `Date` only milliseconds: ask for `ts::VARCHAR` when you need the rest. The answer also has `columns` and `types`.

Parameters go the same way: a list for `?` and `$1`, a `dict` or an object for `$name`. Their values never become a part of the SQL. A list in Python or JavaScript is a list there: `WHERE name IN (SELECT unnest(?))`.

A row in Python is a tuple, and `row["name"]` works, too. In JavaScript it is an object, and a second column `n` is called `n_1`.

### Options

| Python | JavaScript | |
|---|---|---|
| `as_of="-1h"` | `asOf: "-1h"` | All keys as they were: a time ago, at a time, or at [the id of a change](time-travel.md#two-changes-in-one-millisecond). `hashes('user:*', as_of = '-1h')` does it for one table. Python and C need a database with a folder for it |
| `timeout=2.5` | `timeout: 2500` | Ends the question. Python counts seconds, JavaScript milliseconds. Without it there is no limit |
| `memory=100_000_000` | `memory: 1e8` | Bytes that it may take. Without it, four fifths of the memory there is on Linux, 2 GB in WebAssembly, and no limit elsewhere |
| `readonly=True` | `readonly: true` | Writes neither keys nor files |
| `files=False` | `files: { ... }` | See below |

What is wrong with a question arrives as `Error` or `BloodError`, in the words of DuckDB and with the place:

```
Catalog Error: Table with name nope does not exist!
Did you mean "pg_tables"?

LINE 2: FROM nope
             ^^^^
```

**Files.** In Python a question can read and write every file that your program can. Pass `files=False` if the question comes from somebody else. WebAssembly has no disk, so files are handed in, and what `COPY ... TO` writes is put there, too:

```js
const files = { "sales.csv": await (await fetch("/sales.csv")).blob() };
await db.sql("COPY (SELECT * FROM 'sales.csv' WHERE amount > 10) TO 'large.parquet'", [], { files });
files["large.parquet"];                              // Uint8Array
```

`https://` and `s3://` need [a server or the command line](sql.md): the library has no network.

**Threads.** Any number of threads can ask at once. A question looks at the keys it needs in one moment and then lets go of the database, so others can go on while it thinks. In JavaScript a question holds up its thread like any other computation: put long ones into a worker. And WebAssembly has less stack: more than about 30 sub-queries or 150 brackets in each other work on a server, and are an error there.

**At the edge**, hand over both modules: `open({ module, sql })`, with `import sql from "bloodkv/bloodkv-sql.wasm"`.

### From C

```c
#include "bloodkv-sql.h"                             // needs bloodkv.h, and both libraries

const char *q = "{\"query\": \"SELECT name FROM hashes('user:*') WHERE age > ?\", \"params\": [30]}";
size_t n;
uint8_t *answer = bkv_sql(db, q, strlen(q), &n);
free(answer);
```

The question is SQL, or a JSON object with `query`, `params`, `types`, `as_of`, `timeout` in ms, `memory`, `readonly` and `files`. `types` says what a parameter is that JSON has no value for: `{"query": "SELECT ?", "params": ["2026-01-31"], "types": ["DATE"]}`. The answer is what [the command `SQL`](sql.md#four-ways-to-ask) replies in RESP3, with `columns`, `types` and `rows`. If it begins with `!`, it is an error, and its text follows in the next line.

`bkv_sql` is 25 lines in the header, on top of functions that every language can call. The library with SQL knows no database. It says what it needs of one, and `bkv_serve` of the other library brings it:

```c
uint64_t brake, rest, n = 0;
uint64_t ask = bks_ask((const uint8_t *)q, strlen(q), &brake); // bks_stop(brake) ends it, from any thread
while (bks_step(ask, brought, brought_n, &n) == 1)   // 1: there is an errand of n bytes, 2: the answer is there
    { bks_take(ask, errand, n); brought_n = bkv_serve(db, errand, n, NULL, 0, &rest); bkv_take(rest, brought, brought_n); }
bks_take(ask, answer, n);
bks_end(ask);
```

## Blood

The packages are ordinary Blood packages. `engine` is the data with every command, `store` the files, `pocket` the engine behind a single call, `home` that with files, `live` keys as tables for SQL. `engine` and `pocket` have `caps: []`: the compiler guarantees that they touch no file, no socket and no clock.

```blood
let p = pocket.Pocket.new(seed, 16)
let at: u64 = 0
while p.next(us, request, mut at) != .End {}
let replies = p.out.b
```
