# Changes

## Next

- **Builds for every Linux.** `make portable` makes one for everything since Ubuntu 18.04, Debian 10 and RHEL 8, and `make static` a single file that needs nothing at all, for Alpine and empty containers. Before, glibc 2.34 was needed. [Which one to take](docs/install.md)
- **Packages.** Every release comes with a `.deb`, an `.rpm`, a Homebrew formula and [an install script](docs/install.md#without-building), and with packages for Python and JavaScript that have the engine inside.
- `examples/embed/bloodkv.py` takes the library that is next to it, not one from the folder where somebody happens to be.
- The container image is 25 MB instead of 83, and there is one for ARM.
- `bloodkv cli --alive` for health checks: 0 as soon as the server answers, whatever it says.
- Built with Blood 0.0.26.
- **Scripts run side by side.** A script that only touches the keys in `KEYS` no longer stops everything else while it runs. Nothing has to be changed for this. [Which scripts](docs/speed.md#scripts-that-run-side-by-side)
- `SMOVE` from a set that does not exist answers 0 even when the destination is not a set, and `SORT` reads a number up to a zero byte in it, as in Redis.
- `master_link_status` could say `up` a moment before the last change from before the break was there, if the machine was very busy when the server started.
- A replica that is still loading refuses changes with `READONLY`, not `LOADING`, as Redis does.
- Who logged in with a new account at the very moment another one was changed with `ACL SETUSER` or `ACL LOAD` could be disconnected, and who deleted their own account then could miss the reply.
- **Replicas.** `REPLICAOF host port`, or `--replicaof`, and a server holds the same data as another one. After an interruption it gets what it missed instead of everything, for as long as the log goes back. `REPLICAOF NO ONE` lets it take over, and the others go on from there without a new copy. `ROLE`, `INFO replication`, `WAIT`, `WAITAOF`, `min-replicas-to-write` and the settings around them work as in Redis. [How to use it, and what is different](docs/replication.md).
- **Move over from a running Redis or Valkey.** `REPLICAOF` follows them, too: BloodKV takes over all the data, then every change, and when you switch, writing pauses for a few milliseconds. What does not exist here is counted and named. The Sentinels of the old server cannot make BloodKV a replica again after the switch, which would cost everything written since. Tested with Redis 7.0 and 8.12, Valkey 8.0 and 9.1. [How to do it](docs/moving.md)
- **Bloom filters and other small estimates.** `BF.*` and `CF.*` answer "have I seen this before?", `CMS.*` counts, `TOPK.*` knows what comes up most, `TDIGEST.*` what the slowest 1% are, all in very little memory. Commands, replies and errors are those of the RedisBloom module of Redis 8.12, false positives included. `--import`, `bloodkv export`, `DUMP`, `RESTORE` and following a running Redis take such values along. [How to use them](docs/building-blocks.md#have-i-seen-this-before)
- `SCAN ... TYPE ReJSON-RL` finds JSON documents. Before, it found nothing.
- `RESTORE ... REPLACE` with a payload that turns out to be broken leaves the old value alone. Before, it was gone from memory, though it came back after a restart.
- `bloodkv --import` reads the files of Redis 8.12 and Valkey 9, bitmaps and sets with times included, and says what it had to leave out. It reads them bit by bit instead of all at once, so it needs less memory. A file that ends just before its checksum is refused; before, it was taken for a whole one.
- `bloodkv export` writes a hash whose fields with a time have all run out. Before, it could leave out what remained of it.
- **`FAILOVER`** swaps the roles of a server and its replica while clients write, and nothing gets lost. Published messages reach the clients of replicas, too, and `CLIENT CAPA REDIRECT` has clients told where to go. [More](docs/replication.md#swapping-roles)
- **`bloodkv sentinel`** watches over a primary and its replicas, and has one of them take over when it is gone. Config file, commands, events and protocol are those of Redis Sentinel and Valkey Sentinel, and they work together in one group. [How to set it up](docs/failover.md)
- When the primary's disk is full, its replicas still get everything it has acknowledged. Before, the changes of the last few milliseconds were missing there, and a replica that took over then did not have them.
- With a full disk, scripts, `FUNCTION LOAD` and a transaction that was begun earlier are refused like all other changes. Before, they got their `OK`, though nothing could be written down. `PING` is refused, too, as with Redis, so that monitoring notices.
- `stop-writes-on-bgsave-error` works: without a log, changes are refused after a snapshot failed. The next one is tried after 5 seconds instead of 60.
- `logfile` and `pidfile` work. Before, they were accepted and ignored.
- `replica-announced no` keeps a replica out of what Sentinels show.
- With `appendonly no` and `save` points, `CONFIG SET appendonly yes` keeps what was there before. Before, only what changed from then on was logged, and **a restart lost everything older than that, back to the last snapshot**.
- Switching `appendonly` off and on again while a snapshot is being made no longer ruins that snapshot. A server that is killed right after switching it on starts again.
- After 256 failed snapshots in a row, as on a disk that stays full, the next one could leave out keys without a word.
- `SPOP`, `LOCK`, `FILL`, `XADD` and `XTRIM` with `~`: what they did while there was no log could turn up in the log later, as part of the next such command. Until then they also used up memory.
- `CLIENT PAUSE` holds back `FUNCTION LOAD`, `DELETE`, `FLUSH` and `RESTORE`, and nothing expires or is evicted meanwhile.
- **Encrypted connections.** `tls-port` and the other settings of Redis and Valkey: certificates for clients, HTTPS for the dashboard and the HTTP interface, encrypted links to replicas, and `rediss://` for `bloodkv cli` and `bloodkv bench`. Renewed certificates are taken without a restart. It uses the system's OpenSSL, which is only loaded when TLS is on. [More](docs/tls.md)
- `CONFIG SET` changes `port`, `bind` and `tls-port` while the server runs. Whoever is connected stays connected, and when an address is not to be had everything stays as it was. [More](docs/configuration.md#other-ports-and-addresses-while-it-runs)
- `bind * -::*`, as in the config files of Redis and Valkey, is understood. Before, the server did not start with it.
- `CONFIG SET protected-mode yes` is refused while other machines can reach a server without a password. Before, it said `OK` and nothing changed.
- Stopping a server waits until its replicas have everything, `shutdown-timeout` seconds at most. `SHUTDOWN NOW` does not wait, and `SHUTDOWN ABORT` calls it off.
- With `appendfsync always`, nobody sees a change before it is on the disk. Before, only the client that made it waited, and others could read a value that a power cut then took back. Messages about the change and `REVERT` wait as well.
- With `appendfsync always`, a client that waits in `BLPOP`, `XREAD BLOCK`, `LOCK ... WAIT` and the like gets its answer once the change is on the disk. Before, it could get it a moment earlier, and a crash in that moment took the change back.
- A script frees what it no longer uses while it runs. Before, a loop that made more than about two million tables, or read that many replies with several values, ended with "exceeded maximum memory limit", however little it held at a time.
- `INFO` says that a rewrite is going on after `BGREWRITEAOF` with `appendonly no`, too, and from the first moment. Right after `SAVE` another one is no longer refused, and `SAVE` never takes a snapshot that began before it for its own.
- A script that arrives together with the end of a connection, as from `nc -N`, runs and is answered. Before, it was dropped.
- `math.random()` in scripts gives different numbers on every thread and after every start. Before, each began with the same ones. **If you make tokens or ids that way, they may have repeated.**
- `WAITAOF` no longer claims that a change is on the disk while the disk is full or broken.
- `min-replicas-to-write` was accepted without doing anything. It works now.
- After a crash and a restart, a power cut within the next moments could leave a gap in the log. The end of the old log is now synced first.
- Nothing is sent to a client any more once it has the answer to `QUIT`. Before, `PUBLISH` could still count it for a moment, and a note for `CLIENT TRACKING ... REDIRECT` got lost if the client it went to had just quit.
- `EXISTS`, `TYPE` and others no longer show a hash whose fields have all expired.
- How often a stream entry was delivered survives a restart exactly.
- A forged payload for `RESTORE` can no longer bring the server down.
- `LMOVE`, `RPOPLPUSH` and `SMOVE` no longer bring the server down when the key they move to has just expired.
- A full disk: the server no longer stops while acknowledged writes are in memory only, and says so. `SHUTDOWN FORCE` and `shutdown-on-sigterm force` stop it anyway, with exit code 1. Once there is room, the log goes on where it stopped; before, that took a whole new snapshot, and every try in vain left an empty file behind.
- A snapshot that does not fit on the disk no longer stops writes while the log is fine.
- BloodKV runs on every 64-bit x86 and ARM processor. Before, it needed AVX2 on x86, and on ARM it crashed on a Raspberry Pi 4. `make CPU=native` builds for the machine at hand; that makes searching vectors about a third faster and `BITCOUNT` three times.
- Trouble with the disk shows in the server's output.
- With `appendonly no` and `save` points, stopping makes a last snapshot. Before, changes since the last one were lost. `save` points set with `CONFIG SET` count, too.
- What `SAVE` wrote is there after a restart also with `appendonly no` and no `save` points. Before, the server started empty and left the file unread.
- Stopping no longer cuts a short script off in the middle.
- `CLIENT PAUSE` holds writes that come over HTTP.
- `maxmemory` holds for every kind of data. Before, `used_memory` left out what the allocator adds, and a server full of small hashes took more than twice its limit. `used_memory` and `MEMORY USAGE` now show larger numbers for the same data.
- Small hashes take a third of the memory: 156 instead of 515 bytes with 4 short fields, about as much as in Redis and Valkey. They are written about 30% faster, and snapshots and starts with many of them take about a third less time. The files stay the same.
- Small sets, sorted sets and lists take much less memory, too: a set of 3 went from 378 to 144 bytes, a sorted set of 5 from 791 to 157, a list of 5 from 531 to 147. That is about as much as in Valkey. Looking up a member of a set or a sorted set of up to 128 is up to twice as fast. Adding to and taking from a list or a set of nearly that size takes 10 to 25% longer.
- Whole-number scores have all their digits up to 2^62, as in Redis: `1766890000000000`, not `1.76689e+15`.
- `INCRBYFLOAT` and `HINCRBYFLOAT` give the right number from 1.8e19 on. Before, they stored 18446744073709551615 without a word.
- Access rules know subcommands. Before, a user with `+@all -@dangerous` could still run `CLIENT KILL`, `CLIENT LIST` and `CLIENT PAUSE`. `ROLE`, `LASTSAVE`, `PFDEBUG`, `SORT` and `WAIT` are in the categories Valkey has them in, too. **If you have users with rules by category, check what they may do now.**
- `COMMAND INFO` describes subcommands, `client|kill` as well as those of `client`.
- `CLIENT CAPA` is accepted.
- `bloodkv check`, `rewind` and `export` take `--dir`, like the server. Before, it was swallowed, and they looked elsewhere.
- A password that looks like `USER:PASSWORD` works as a bearer token.
- The dashboard shows job queues and locks. Before, it said `null`.
- The dashboard says when a key has more entries than it shows, and a button shows more. Before, it stopped at 500 without a word.
- `LOCKINFO key` tells who holds a lock, its token, and how much longer.
- `PFCOUNT` is no longer off by one now and then.
- `SORT` takes an empty text for 0, as Redis does, and skips blanks in front of a number.
- `CLIENT UNBLOCK` right after `CLIENT UNPAUSE` finds the client every time.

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
