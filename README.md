<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/banner-dark.svg">
    <img src="docs/images/banner-light.svg" alt="BloodKV. The key-value store that remembers." width="620">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/qnoox/bloodkv/actions/workflows/ci.yml"><img src="https://github.com/qnoox/bloodkv/actions/workflows/ci.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-d1293d" alt="MIT licence"></a>
  <a href="https://github.com/anomalyco/blood"><img src="https://img.shields.io/badge/written_in-Blood-d1293d" alt="written in Blood"></a>
  <img src="https://img.shields.io/badge/dependencies-0-d1293d" alt="no dependencies">
  <a href="docs/compatibility.md"><img src="https://img.shields.io/badge/speaks-Redis_·_HTTP_·_MCP-d1293d" alt="speaks Redis, HTTP and MCP"></a>
  <a href="#help-wanted"><img src="https://img.shields.io/badge/help-wanted-2e7d32" alt="help wanted"></a>
</p>

<p align="center">
  <a href="#a-look-around">A look around</a> ·
  <a href="#start">Start</a> ·
  <a href="#any-language">Any language</a> ·
  <a href="#what-is-in-it">What is in it</a> ·
  <a href="#examples">Examples</a> ·
  <a href="#speed">Speed</a> ·
  <a href="#can-i-trust-it">Can I trust it?</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#help-wanted"><b>Help wanted</b></a>
</p>

<p align="center">
  <a href="#what-is-in-it"><picture>
    <source media="(max-width: 640px)" srcset="docs/images/features-narrow.svg">
    <img src="docs/images/features.svg" alt="What BloodKV can do: 4 times the writes of Redis, more than 420 commands, no dependencies. Every key has a past that you can bring back. SQL on files and live keys. Search, vectors, queues, locks, memory for AI agents, failover, backups, a dashboard, and it runs anywhere.">
  </picture></a>
  <br>
  <a href="docs/time-travel.md">Time travel</a> ·
  <a href="docs/sql.md">SQL</a> ·
  <a href="docs/search.md">Search</a> ·
  <a href="docs/building-blocks.md">Queues, locks, limits</a> ·
  <a href="docs/http.md">HTTP and AI agents</a> ·
  <a href="docs/failover.md">Failover</a> ·
  <a href="docs/backup.md">Backups</a> ·
  <a href="docs/embedding.md">Embedding</a> ·
  <a href="docs/speed.md">All the numbers</a>
</p>

BloodKV is a database in one file. Every Redis client can talk to it, and so can `curl`, your browser, and your AI agent. And it has a memory: **every key has a past that you can look at, query, and bring back.**

![A key is deleted by mistake, read as it was a minute ago, and put back.](docs/images/demo.svg)

> [!IMPORTANT]
> **Help is wanted!** BloodKV is young, and there is more to do than one pair of hands can. Ten minutes are enough to be of use, and much of it needs no code: [here is what you could do](#help-wanted).

## A look around

The dashboard is part of the binary: start the server, and open <http://localhost:6379> in a browser. Or `bloodkv open sales.csv`, and look at a file without any server.

**Ask files and live keys in SQL, and see the answer as a chart:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/sql-dark.png">
  <img src="docs/images/sql-light.png" alt="The workbench: files and keys on the left, a question in SQL, and its answer as a chart">
</picture>

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/files-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/files-dark.png">
  <img src="docs/images/files-light.png" alt="A question in SQL that joins a CSV file with an Excel sheet, and its answer: 60,000 rows">
</picture></a><br><b>Files are tables</b><br>Drop CSV, Parquet, JSON, Excel, OpenDocument or DuckDB files on the page, and join one with another, or with your keys. They stay on your computer: an engine within the page reads them.</td>
<td width="50%" valign="top"><a href="docs/images/overview-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/overview-dark.png">
  <img src="docs/images/overview-light.png" alt="For every column its type, how many different values and gaps it has, and how they are spread">
</picture></a><br><b>What is in it?</b><br>One click, and every column shows its range, its gaps, and how its values are spread, over all rows.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/notebook-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/notebook-dark.png">
  <img src="docs/images/notebook-light.png" alt="A notebook: a text, a number, and a question in SQL with a chart of what sells month by month">
</picture></a><br><b>Notebooks</b><br>Text, questions and charts on one page. A notebook is a plain <code>.sql</code> file, and also runs on the command line.</td>
<td width="50%" valign="top"><a href="docs/images/figures-light.png"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/figures-dark.png">
  <img src="docs/images/figures-light.png" alt="A board with two numbers, a chart over months, one by city, and a table of the best guests that comes from live keys">
</picture></a><br><b>Boards</b><br>The figures that you look at every morning, from files and from live keys, fresh every few seconds.</td>
</tr>
</table>

**Or without opening anything:** the same questions on the command line, and any answer into a file of any of these kinds.

![Three questions on the command line: a CSV file joined with an Excel sheet, a folder of JSON files turned into Parquet, and the keys of a running server.](docs/images/ask.svg)

There is more to see: [the past of a key, the console, and what the server is up to](#what-is-in-it).

## Start

On Linux or macOS, on any 64-bit ARM or x86 processor ([Windows](docs/install.md#windows) is new, and so far only tried with Wine; on a Mac, [not all tests pass yet](https://github.com/qnoox/bloodkv/issues/81)), with the [Blood toolchain](https://github.com/anomalyco/blood#get-started), Clang, `lld`, Python 3 and `git` ([on a Mac](docs/install.md#mac) two of them come from Homebrew):

```sh
git clone https://github.com/qnoox/bloodkv && cd bloodkv
make CPU=native         # just `make` for one that runs on other machines, too
build/bloodkv
```

That is a server on port 6379 with its data in `./bloodkv-data`. Open <http://localhost:6379> for the dashboard, or talk to it:

```sh
build/bloodkv cli                               # a console with hints and completion
redis-cli                                       # works just as well
curl localhost:6379/set/hello/world             # and so does this
```

<details><summary>Without building it yourself, from the first release on</summary>

```sh
curl -fsSL https://raw.githubusercontent.com/qnoox/bloodkv/main/install.sh | sh
brew tap qnoox/bloodkv https://github.com/qnoox/bloodkv && brew install bloodkv
sudo apt install ./bloodkv_0.1.0_amd64.deb      # or the .rpm: a service, with systemd
npm install bloodkv                             # inside your program, no server
pip install bloodkv
```

[More about installing](docs/install.md)

</details>

<details><summary>With Docker</summary>

```sh
docker build -t bloodkv .
docker run -p 127.0.0.1:6379:6379 -v bloodkv:/data bloodkv --requirepass secret
```

The image is 31 MB, 15 to download, for x86 and ARM. `make portable` and `make static` build programs that run on [old Linux systems, on Alpine, or anywhere](docs/install.md).

</details>

<details><summary>With the data of your Redis or Valkey</summary>

```sh
bloodkv --replicaof "old-server 6379"   # move in while it runs
bloodkv --import dump.rdb               # or with its file
bloodkv export dump.rdb                 # and out again, whenever you like
```

[How to switch without stopping anything](docs/moving.md)

</details>

## Any language

If there is a Redis client for it, you are done. No client? HTTP. No server? [Embed it](docs/embedding.md).

```js
// JavaScript: npm install redis
import { createClient } from "redis";
const db = await createClient().connect();
await db.set("hello", "world", { EX: 60 });
await db.sendCommand(["ASOF", "-5m", "GET", "hello"]);   // as it was five minutes ago: null if it was not there yet
```

```python
# Python: pip install redis
import redis
db = redis.Redis(decode_responses=True)
db.zincrby("scores", 10, "ann")
db.execute_command("HISTORY", "scores")
```

<details><summary>Go, Rust, Java, Ruby, PHP, C, a shell</summary>

```go
db := redis.NewClient(&redis.Options{Addr: "localhost:6379"})
db.Set(ctx, "hello", "world", time.Minute)
db.Do(ctx, "LOCK", "deploy", "ann", 30000).Int64()
```

```rust
let mut db = redis::Client::open("redis://localhost")?.get_connection()?;
db.set_ex::<_, _, ()>("hello", "world", 60)?;
let past: Option<String> = redis::cmd("ASOF").arg("-5m").arg("GET").arg("hello").query(&mut db)?;
```

```java
var db = new Jedis("localhost", 6379);
db.setex("hello", 60, "world");
```

```ruby
db = Redis.new
db.set("hello", "world", ex: 60)
db.call("REVERT", "hello", "-5m")
```

```php
$db = new Redis(); $db->connect('localhost');
$db->setex('hello', 60, 'world');
$db->rawCommand('THROTTLE', 'api:ann', 100, 60000);
```

```c
redisContext *db = redisConnect("localhost", 6379);
redisReply *r = redisCommand(db, "HISTORY %s", "hello");
```

```sh
curl localhost:6379 -d '["JSON.SET","user:1","$","{\"name\":\"Ada\"}"]'
curl localhost:6379/json.get/user:1/name
```

</details>

## What is in it

**Everything you know from Redis.** Strings, hashes, lists, sets, sorted sets, streams with consumer groups, bitmaps, geo, HyperLogLog, pub/sub, transactions, Lua scripts, users and rights, client-side caching. [More than 420 commands](docs/commands.md), no modules to install for JSON, search, vectors, Bloom filters or time series.

**[Time travel.](docs/time-travel.md)** `HISTORY key` lists what a key used to be. `ASOF -5m` in front of any reading command answers it as it would have been answered five minutes ago. `REVERT` brings one key back, and `bloodkv rewind` everything, down to the moment before somebody typed `FLUSHALL`.

**[The things you would otherwise write yourself.](docs/building-blocks.md)**

| | |
|---|---|
| `QPUSH` `QPOP` `QACK` … | Job queues with delays, priorities, retries, once-per-id, and a place for jobs that keep failing |
| `LOCK` `RENEW` `UNLOCK` `LOCKINFO` | Locks with fencing tokens, which stay safe when their holder is paused |
| `THROTTLE` | Rate limits without bursts at the full minute |
| `FETCH` `FILL` | A cache in which one caller computes and the rest wait, instead of a stampede |
| `JSON.SET` `JSON.GET` … | Documents, with JSONPath |
| `FT.CREATE` `FT.SEARCH` … | [Search](docs/search.md) over hashes and documents: words, tags, numbers, places, vectors; sums and groups of what is found |
| `VADD` `VSIM` … | Vector search, with filters on attributes |
| `BF.ADD` `TOPK.ADD` `TDIGEST.ADD` … | "Have I seen this before?", the most frequent, the slowest 1%: of millions, in very little memory |

**[One port for everything.](docs/http.md)** The Redis protocol, commands over HTTP in the shape of Upstash's API, live events for browsers, `/metrics` for Prometheus, and `/mcp` for AI agents, who get a memory with an undo button:

```json
{ "mcpServers": { "bloodkv": { "type": "http", "url": "http://localhost:6379/mcp" } } }
```

**[SQL, over files and live keys.](docs/sql.md)** CSV, Parquet, JSON, Excel, DuckDB files, whole folders and buckets are tables, and so are your keys, now or an hour ago. In the dialect of DuckDB, on the command line, from every client, and in the browser:

```sql
SELECT u.plan, sum(s.amount) AS sold
FROM 's3://shop/sales/2026-*.parquet' s
JOIN hashes('user:*') u ON u.key = 'user:' || s.customer
GROUP BY ALL ORDER BY sold DESC;
```

**Notebooks** are plain `.sql` files: text, questions and charts on one page, which also run as a whole on the command line. Try `bloodkv open examples/coffee.sql`. [This is what it looks like.](#a-look-around)

**A dashboard,** part of the binary, with a timeline next to every key:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/keys-dark.png">
  <img src="docs/images/keys-light.png" alt="The dashboard shows a JSON document as it was four changes ago, next to its timeline">
</picture>

<details><summary>The console, and what the server is up to</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/console-dark.png">
  <img src="docs/images/console-light.png" alt="The console in the dashboard, with replies and suggestions">
</picture>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/activity-dark.png">
  <img src="docs/images/activity-light.png" alt="Commands per second, memory, traffic and clients over the last minute">
</picture>

</details>

**[Replicas.](docs/replication.md)** `--replicaof "other-host 6379"`, and a second server holds the same data. One that was away gets what it missed, up to a day later, and not everything again. Each of them remembers the past, so questions about it need not burden the first.

**[Takeover by itself.](docs/failover.md)** Three `bloodkv sentinel` watch over them. When the first server dies, hangs or runs out of disk, a replica takes over within seconds, and clients find it. It is the protocol of Redis Sentinel, so your client library already knows it.

![The first server is killed while somebody writes. After three seconds writing goes on with another one, and nothing that was confirmed is lost.](docs/images/failover.svg)

**[Data on several servers.](docs/cluster.md)** `--cluster-enabled yes`, and up to a thousand of them share the data. Parts of it move from one to another while you use it, and when one dies, a replica takes over. It is the cluster protocol of Redis and Valkey, for your client library, for `valkey-cli --cluster`, and for a real Valkey in the same cluster.

**[Moving in without a standstill.](docs/moving.md)** BloodKV follows your running Redis or Valkey like one of its replicas, for as long as you want to look at it. Then you switch, and writing pauses for a few milliseconds.

![Somebody writes to Redis all the time. BloodKV follows, takes over, and writing goes on with it after a few milliseconds.](docs/images/moving.svg)

**[Backups that make themselves.](docs/backup.md)** `--backup s3://bucket/path`, or a folder on another disk, and everything is there a minute later, history included. `bloodkv restore` brings back any moment of it.

**[Encrypted files.](docs/encryption.md)** `--encryption-key-file main.key`, and whoever gets hold of the disk or a backup can read nothing in there, and change nothing unnoticed. The key can come from any vault, and be changed while the server runs.

**[Without a server, too.](docs/embedding.md)** The same engine is a C library that writes the same files, and a WebAssembly module (2.8 MB, 980 KB compressed) for browsers, Node and the edge. `make playground` puts the whole dashboard into a single static page.

```js
import { open } from "./bloodkv.mjs";
const db = await open({ name: "app" });   // in a browser: still there after a reload
db("ZADD", "scores", 10, "ann");
```

## Examples

A board that several people move cards on at once, with a slider that shows it as it was. It is [one HTML file](examples/board.html) without a backend:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/board-dark.gif">
  <img src="docs/images/board-light.gif" alt="Cards move in both of two windows. Then the slider in one goes back in time, and the board as it was is brought back.">
</picture>

<table>
<tr>
<td width="50%" valign="top"><a href="examples/seats.php"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/seats-dark.png">
  <img src="docs/images/seats-light.png" alt="A plan of the seats in a cinema">
</picture></a><br><b><a href="examples/seats.php">Seats</a></b> that nobody gets twice. PHP</td>
<td width="50%" valign="top"><a href="examples/chat.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png">
  <img src="docs/images/chat-light.png" alt="Two people chat">
</picture></a><br><b><a href="examples/chat.html">A chat</a></b> without a backend. HTML</td>
</tr>
<tr>
<td valign="top"><a href="examples/leaderboard.go"><img src="docs/images/leaderboard.svg" alt="Eight players with their scores, and how many places each has gone up or down"></a><br><b><a href="examples/leaderboard.go">A leaderboard</a></b> that knows who is climbing. Go</td>
<td valign="top"><a href="examples/orders.rs"><img src="docs/images/orders.svg" alt="Three workers make nine orders. Bob drops one and is gone, and somebody else makes it."></a><br><b><a href="examples/orders.rs">Orders</a></b> that survive the worker who drops them. Rust</td>
</tr>
</table>

[All of them](examples), with a search that forgives typing errors, an agent's memory, a job queue, a rate-limited API, switches for features, a visitor counter, a deployment lock and the engine inside your own program.

## Speed

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/speed-dark.svg">
  <img src="docs/images/speed-light.svg" alt="Requests per second of BloodKV, Redis and Valkey in nine tests. The numbers are in docs/speed.md">
</picture>

With 32 commands at a time, simple writes run at about 3 to 4.5 times the speed of Redis and Valkey, `GET` and short scripts at 1.9 to 2.7 times, and `MGET` and `MSET` with ten keys at 1.3 to 2.1 times. One at a time, it is 1.1 to 2.3 times. It loses where a script calculates a lot: up to five times slower. All of this on one small machine with 4 cores, with a log on disk.

SQL over tables takes about as long as in DuckDB: of 56 questions, 25 are answered at least as fast, 54 within three times as long, and the one in the middle takes 1.1 times as long. [The numbers, and how to get your own.](docs/speed.md)

## Can I trust it?

It is new, and so is the language it is written in. So do not take my word for it. `tests/run.sh build/bloodkv` runs all of this:

| | |
|---|---|
| **Valkey's own test suite** | 55 units, about 2,900 tests, and those for its Sentinel and its cluster. Then once more with every connection encrypted |
| **Side by side with the others** | Random commands to BloodKV and to Valkey, or to Redis with its modules for search, JSON, Bloom filters and time series; every reply has to be the same |
| **DuckDB's own tests** | 1,647 files of them for SQL, and random questions to both |
| **Pulling the plug** | A simulated disk loses power at every single write, and a real server is killed again and again under load. What was acknowledged is there afterwards, and transactions are there whole or not at all. The same with three servers that follow each other and take over, and with a cluster whose slots move while servers are killed |
| **18 client libraries** | [In eight languages](docs/compatibility.md), BullMQ, Sidekiq and Celery included |
| **Nonsense** | Random arguments to every command, clients that send half a request, clients that never read |

By default it listens on your machine only, and it refuses to start on a network without a password. The engine is compiled without access to files, network or clock, and none of the code is `unsafe`. [Encrypted connections](docs/tls.md) and [encrypted files](docs/encryption.md) are one setting away each and use OpenSSL, which is only loaded then. More in [SECURITY.md](SECURITY.md).

**What is missing,** and what is different from Redis and Valkey, [is written down](docs/compatibility.md#what-is-different).

## Help wanted

I would love to have company here. Pick whatever fits, and if you get stuck, [ask](https://github.com/qnoox/bloodkv/issues).

| You have | You could |
|---|---|
| **Ten minutes** | Run it with a program of yours, and [say how it went](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml). Give the [issues](https://github.com/qnoox/bloodkv/issues) you care about a thumbs-up |
| **A machine I do not have** | [Windows](docs/install.md#windows), [many cores](https://github.com/qnoox/bloodkv/issues/14), a Raspberry Pi, a NAS, a BSD: [how did it go](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml)? |
| **A favourite language** | An [example](examples), a [client library to test](tests/clients), a binding on top of the [C library](docs/embedding.md): five functions |
| **An evening** | [Good first issues](https://github.com/qnoox/bloodkv/issues?q=is%3Aopen+label%3A%22good+first+issue%22). [Your first command takes ten minutes](CONTRIBUTING.md#your-first-change-in-ten-minutes) |
| **A weekend** | Scripts that [calculate faster](docs/speed.md#where-it-is-slower), what [search](docs/compatibility.md) does not have yet, or charts that filter each other in the [workbench](docs/PRD-analytics.md) |
| **A suspicious mind** | Try to make it lose data |

You need not know Blood: whoever has written Rust, Go or Swift can read it, and the tests tell you when something is wrong. [How to begin](CONTRIBUTING.md).

## Documentation

- [Commands](docs/commands.md)
- [Examples](examples) in nine languages
- [Time travel](docs/time-travel.md)
- [Backups](docs/backup.md)
- [Queues, locks, limits, caches](docs/building-blocks.md)
- [Search](docs/search.md)
- [Time series](docs/time-series.md)
- [SQL and the workbench](docs/sql.md), [files as tables](docs/formats.md)
- [HTTP, live events, metrics, agents](docs/http.md)
- [Inside your program: C, Python, WebAssembly](docs/embedding.md)
- [Moving from Redis or Valkey](docs/moving.md) without a standstill
- [Replicas](docs/replication.md), and [what happens when a server fails](docs/failover.md)
- [Data on several servers](docs/cluster.md)
- [Encrypted connections](docs/tls.md), [encrypted files](docs/encryption.md)
- [Which build runs where](docs/install.md), containers and health checks
- [Settings](docs/configuration.md)
- [Compatibility](docs/compatibility.md)
- [Speed](docs/speed.md)
- [How it works](docs/internals.md)
- [The plan it was built from](docs/PRD.md), and the one for [files, SQL and a workbench](docs/PRD-analytics.md)

## Licence

MIT. [NOTICE](NOTICE) names those whose work is in here. BloodKV is not affiliated with Redis, Valkey or DuckDB. These names belong to their owners, and are here only to say what BloodKV works with.
