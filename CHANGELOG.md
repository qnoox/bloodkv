# Changes

## 0.1.0

The first release.

- 297 commands: strings, bitmaps, hashes with expiring fields, lists, sets, sorted sets, streams with consumer groups, HyperLogLog, geo, JSON documents, vector sets, pub/sub, transactions, Lua scripts and functions, users, client-side caching.
- The past: `HISTORY`, `ASOF`, `REVERT`, `bloodkv rewind`, `bloodkv export --at`.
- Building blocks: job queues, locks with fencing tokens, rate limits, caches without stampedes.
- One port for the Redis protocol, HTTP, live events, Prometheus metrics, a dashboard, and MCP for agents.
- A checksummed log with group commit, and snapshots without `fork`.
- The engine as a C library and as a WebAssembly module.
- Linux and macOS, x86-64 and ARM.
- `bloodkv cli`, `bench`, `check`, `rewind` and `export`; `.rdb` files in and out.
