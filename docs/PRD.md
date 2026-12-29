# BloodKV: product requirements

Status: this is what 0.1.0 was built from. ✓ marks what is done. The README and the other files here describe how it turned out.

## 1. The one-line pitch

**A key-value store any program can use, that never forgets and can turn back time.** One small binary, written in [Blood](https://blood-lang.org), with no dependencies outside the Blood toolchain.

## 2. Problem

Teams reach for a key-value server for caches, sessions, queues, rate limits, locks and leaderboards. Today that means:

1. **Glue code.** Rate limiters, locks, delayed jobs and cache-stampede protection are rewritten in every codebase, usually as Lua scripts nobody wants to own.
2. **One core.** The default server executes commands on one thread. The multi-core alternatives are source-available, or need a runtime.
3. **No undo.** A bad deploy or a stray `FLUSHALL` is permanent, although the server wrote every change to a log.
4. **TCP only.** Browsers, edge functions, shell scripts and AI agents cannot speak the protocol without a proxy.
5. **Vague durability.** "Mostly durable" is not something you can test.

## 3. Who it is for

| User | Job to be done | What they get |
|---|---|---|
| App developer, any language | "Add a cache, queue, lock and rate limiter this afternoon" | Existing Redis client libraries, plus built-in primitives |
| Script or edge author | "Read a key with `curl`" | HTTP and JSON on the same port |
| Operator | "Don't lose data, don't page me" | Group commit, checksummed log, consistent snapshots, rewind |
| Embedded or desktop author | "No server, please" | The same engine as a C library or WebAssembly module |
| AI agent author | "Give my agent memory" | MCP endpoint, vector search, JSON documents |

## 4. Principles

1. **Compatible first.** If Redis has a command for it, we use its name, its arguments and its replies. New commands only where Redis has no answer.
2. **Zero dependencies.** Only the Blood standard library and Blood's own first-party packages. No C sources, no `unsafe`. One exception, for those who ask for it: with `tls-port` the system's OpenSSL is loaded.
3. **Safe by default.** Persistence on. Loopback only until a password is set. Bounded input everywhere.
4. **Measured claims only.** Every performance or durability statement in the README has a script in the repo that reproduces it.
5. **Small modules with sealed powers.** The engine package declares `caps: []`, so the compiler guarantees it cannot open a file or a socket.

## 5. Landscape

| | Threads for commands | Undo / history | Job queue, locks, limits | HTTP | Embeddable | Licence |
|---|---|---|---|---|---|---|
| Redis 8 | 1 (I/O threads) | no | scripts | no | no | RSAL / SSPL / AGPL |
| Valkey 9 | 1 (I/O threads) | no | scripts | no | no | BSD |
| Dragonfly | many | no | scripts | no | no | source-available |
| Pulse (Blood) | 1 | no | no scripts | no | no | none stated |
| **BloodKV** | **many** | **yes** | **built in** | **yes** | **yes** | **MIT** |

## 6. Requirements

Priority: **P0** must ship, **P1** should ship, **P2** later.

### 6.1 Protocols (one port)
- ✓ P0 RESP2 and RESP3, pipelining, inline commands.
- ✓ P0 HTTP/1.1: `GET /get/key`, `POST /` with a JSON command, `/pipeline`, `/multi-exec`. Same shapes as Upstash's REST API, so its SDKs work.
- ✓ P1 Server-sent events for pub/sub, a built-in dashboard at `/`, and MCP at `/mcp`.

### 6.2 Data types
- ✓ P0 strings, bitmaps, counters, lists, hashes (with per-field expiry), sets, sorted sets, streams with consumer groups, HyperLogLog, geo.
- ✓ P1 JSON documents, vector sets.
- ✓ P1 Bloom and cuckoo filters, count-min sketches, top-k lists, t-digests, compatible with RedisBloom.
- ✓ P1 Time series with labels and compaction rules, compatible with RedisTimeSeries.

### 6.3 Built-in primitives
- ✓ P0 `THROTTLE` (GCRA rate limit), `LOCK` / `UNLOCK` / `RENEW` with fencing tokens, compare-and-set as `SET ... IFEQ` and `DELIFEQ`, the names Valkey chose meanwhile.
- ✓ P0 `QPUSH` / `QPOP` / `QACK` / `QNACK`: delayed, prioritised, deduplicated jobs with a visibility timeout and dead letters.
- ✓ P1 `FETCH`: read-through cache with a single-flight lease, so one caller recomputes and the rest wait.

### 6.4 Time travel
- ✓ P0 `HISTORY key` lists past values with timestamps. `ASOF time command` answers any reading command as of then, `REVERT key time` brings a key back.
- ✓ P0 `bloodkv rewind --to TIME` restores the whole data set to a moment within the retention window.

### 6.5 Durability
- ✓ P0 A checksummed log. Transactions are all or nothing after a crash.
- ✓ P0 `always` (fsync before the reply, group commit), `everysec`, `no`.
- ✓ P0 Point-in-time snapshots with no `fork()` and no pause that grows with the data set.
- ✓ P0 A torn tail is cut; damage anywhere else refuses to start and says where.

### 6.6 Security
- ✓ P0 Refuse non-loopback binds without a password. Users with command and key rules. Only hashes of passwords are kept.
- ✓ P0 Keyed hashing against hash flooding. Limits on request size, argument count, nesting and output buffers.
- ✓ P0 HTTP needs the token when one is set, and refuses cross-origin browser requests to a local server.

### 6.7 Embedding
- ✓ P1 The engine as a C library that uses the server's files, and as a WebAssembly module.

### 6.8 Operations
- ✓ P0 `INFO`, `CONFIG`, `SLOWLOG`, `CLIENT`, `MONITOR`, keyspace events, `maxmemory` with LRU, LFU, TTL and random eviction.
- ✓ P0 Lua scripts (`EVAL`), because BullMQ, Sidekiq and friends need them.
- ✓ P2 Replication by streaming the log, takeover by command. After 0.1.0.
- ✓ P2 Takeover by itself, with the protocol of Redis Sentinel. After 0.1.0.
- ✓ P2 Clusters, with the protocol of Valkey. After 0.1.0.

## 7. Architecture

```
 redis-cli  ioredis  curl  browser  agent          C / Python / WASM
      \        |       |      |      /                    |
   ┌──────────────── one port ────────────────┐    ┌──────────────┐
   │ reactor 0 │ reactor 1 │ ... │ reactor N  │    │ embedded API │
   │ io_uring, or epoll / kqueue              │    └──────┬───────┘
   └────┬───────────┬───────────────┬─────────┘           │
        ▼           ▼               ▼                     ▼
   ┌─────────────────── engine (caps: []) ───────────────────────┐
   │ shard 0 │ shard 1 │ shard 2 │ ...                 │ shard 63 │
   └────┬────────────────────────────────────────────────────────┘
        ▼ epoch cut: all shards, one instant
   ┌───────────── store ─────────────┐
   │ log segments  │  snapshots      │  → recovery, HISTORY, rewind
   └─────────────────────────────────┘
```

- **Run to completion.** The thread that reads a request executes it. One shard lock per single-key command. Commands on several keys take their shards in order. A script that can only touch the keys it was given locks their shards; any other has the data to itself while it runs.
- **Deterministic log.** The log records commands with the time they ran at. Replaying gives the same state, because expiry, stream IDs and tokens depend only on that time.
- **Epochs.** A writer thread briefly holds every shard, swaps out their log buffers and writes them as one checksummed frame. A frame is present or absent as a whole, so a transaction across shards is atomic after a crash. Inside a frame, records are ordered by per-shard logical clocks.
- **Snapshots.** Started at an epoch cut. A walker visits entries in small steps; a write to an unvisited entry saves the old value first.

## 8. Test plan: the definition of done

| Layer | How | Gate | 0.1.0 |
|---|---|---|---|
| Data structures | Unit and property tests against simple models | all pass | ✓ |
| Crash safety | Simulated disk with power cuts at every write | recovered state equals an acknowledged prefix | ✓ |
| Behaviour | Random commands sent to BloodKV and to real Redis, replies compared byte for byte | zero differences outside the documented list | ✓ |
| Compatibility | The Valkey project's own test suite, run against BloodKV | every selected file passes; skips are listed with a reason | ✓ 43 units, 2,659 tests |
| Clients | Real client libraries in at least five languages | all pass | ✓ 18 in eight languages |
| Durability | `kill -9` under load, then compare with what was acknowledged | nothing acknowledged is lost with `always` | ✓ |
| Speed | `redis-benchmark` against Redis on the same machine | no slower on any command, at least 2x with pipelining | ✗ in part. Simple commands: never slower, 1.5 to 2.9x Redis with pipelining. Slower: scripts (0.65 to 0.72x) and pipelined `MSET` of ten keys (0.75x). [Numbers](speed.md) |

## 9. Risks

| Risk | Mitigation |
|---|---|
| Blood is pre-alpha and changes often | Pin the toolchain version. Keep the code in plain forms. Say so in the README |
| Blood's crypto and TLS are unaudited | Use only its hashing. For TLS load OpenSSL, which has been under attack for decades, and only where TLS is wanted |
| Compatibility is endless | The differential fuzzer and Valkey suite decide what is done, not opinion |
| Scripts are slower than in Redis, whose interpreter is C | Say so. The built-in primitives remove most reasons to script |

## 10. Out of scope for the first release

Clustering, replication, modules, TLS, Windows.
