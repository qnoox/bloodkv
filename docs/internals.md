# How it works

```mermaid
flowchart TB
  subgraph port["one port"]
    direction LR
    R["Redis clients"] ~~~ H["HTTP, SSE"] ~~~ M["MCP"] ~~~ D["dashboard"]
  end
  port --> T["one thread per core<br/>io_uring or epoll"]
  C["C, Python, ..."] --> E1["embed, embedsql"]
  W["browsers, edge"] --> W1["wasm, wasmsql"]
  T --> E
  E1 --> O["home"] --> P["pocket"] --> E
  W1 --> O
  E["engine: 64 shards, each behind its own lock<br/>no files, no sockets, no clock"]
  E --> S["store: log, snapshots, recovery, history"]
  O --> S
```

| Package | | May touch |
|---|---|---|
| [`engine/`](../engine) | Every data type and command | nothing (`caps: []`) |
| [`lua/`](../lua) | The Lua interpreter for scripts | nothing |
| [`pocket/`](../pocket) | The engine behind one call | nothing |
| [`store/`](../store) | The log, snapshots, recovery, the past | files, clock |
| [`home/`](../home) | `pocket` with files, for `embed` and `wasm` | files |
| [`sentinel/`](../sentinel) | When a server counts as gone, who decides, and who takes over | nothing |
| [`cluster/`](../cluster) | Who has which slot, who is gone, who takes over, and what the servers of a cluster tell each other | nothing |
| [`tables/`](../tables), [`sql/`](../sql) | Files as tables, and SQL | nothing |
| [`desk/`](../desk) | SQL over files that lie somewhere, for the server and for [`page/`](../page), the module in the browser | files |
| [`live/`](../live) | Keys as tables, for the server and the library | files, clock |
| [`server/`](../server) | Connections, protocols, users, scripts, the command line | what a server needs |
| [`embed/`](../embed), [`wasm/`](../wasm) | The engine as a library | files and clock; files, but only in memory |
| [`embedsql/`](../embedsql), [`wasmsql/`](../wasmsql) | SQL as a library next to it | the same |
| [`alone/`](../alone) | `page` with `live`: SQL for the [page that needs no server](../examples/playground), about the keys that are in it | files, but only in memory; clock |

These limits are not a convention. The compiler refuses code in `engine` that would open a file.

## A command's way

The thread that reads a request runs it and writes the reply. There is no hand-over, so nothing waits for another thread to wake up. A key's hash says which of 64 shards it lives in. A command on one key locks that shard, for well under a microsecond. A command that changes several keys, or a transaction, locks the shards it needs in ascending order, so there can be no deadlock. Several `MSET` that a client has sent in a row are taken as one: their keys are looked up together, all shards are locked once, and the log still has an entry for each. `MGET`, `EXISTS` and `TOUCH` get by without holding them all: each shard counts its changes, the command looks at one shard after another, and if no count has moved in the end, everything it read was true at one moment. Otherwise it starts over, and after three tries it does lock them all. Before a script runs for the first time, `lua/reach.blood` follows its bytecode and notes what each `redis.call` can be given. If all keys can only come from `KEYS`, and the script is sure to end soon, it is treated like a command on several keys: it locks their shards, and nothing else waits. Should it still ask for another key, it gets an error instead. Any other script has the data to itself for as long as it runs, as in Redis: the other threads let it pass first. One that runs for too long does not freeze the server: others are told `BUSY`, and `SCRIPT KILL` ends it.

What wants to wait (`BLPOP`, `LOCK ... WAIT`, `FETCH`) leaves its name with the shard. Whoever brings the thing it waits for serves it, first come, first served.

What Linux, macOS and Windows do in different ways is behind the service `System` (`server/system.blood`, `server/windows.blood`): limits, signals to the kernel about a socket, where the log goes, how to find OpenSSL. What else differs are single lines that ask `std.os.windows()`.

An encrypted connection takes the same way, with OpenSSL in between (`server/tls.blood`). It never sees a socket: what has arrived is handed to it in memory, and what it wants sent is taken from there, so `io_uring` and `epoll` do their work as always. Replies are encrypted in portions, each once the last one has gone, so a large one is not in memory twice. OpenSSL is loaded when a setting asks for TLS. Everything else in the server knows only the service `Crypt`, and the functions behind it can be called from nowhere else.

## On the disk

Each shard writes what changed into a buffer of its own, while the command still holds its lock. A writer thread collects these buffers: it locks all shards at once for a few microseconds, swaps the buffers for empty ones, and writes them as **one frame** with a checksum. A frame is there or it is not. So a transaction over many shards survives a crash whole or not at all, although no two shards share a log.

With `appendfsync always`, replies wait until their frame is synced. All clients that wrote meanwhile share the same sync, so it costs a client some latency but the server little throughput. Whoever reads waits, too, if what they read has just changed: every shard knows the frame of its newest change. So nobody ever sees something that a power cut can take back, and reads of other shards go on at full speed. Messages about a change (`PUBLISH` after a write, keyspace events) wait in the same way.

The log holds commands together with the time they ran at. Nothing in the engine depends on anything but its input and that time, so replaying the log gives the same state, down to stream ids and lock tokens. This is what makes the past readable: `ASOF` loads the keys in question from the last snapshot before the moment and replays the log up to it. The [id of a change](time-travel.md#two-changes-in-one-millisecond) is not in the files: its number is how many changes of the same millisecond come before it in the log, and is counted when somebody asks (`store/ids.blood`).

**Snapshots** need no `fork` and no spare memory for one. One begins at a frame boundary and walks through the keys in small steps. A write to a key that has not been visited yet puts the old value aside first. What comes out is exactly the state at the boundary.

**Replicas** are fed from these files, by one thread for all of them. A replica says which frame it had last, the frame's time and its checksum. If the log here has the same one, it is sent what follows. Otherwise it gets the newest snapshot first. It writes the frames to a log of its own and replays them. A transaction is one entry there, and takes effect while all the shards it touches are locked, so nobody sees half of one. Frames keep their numbers on every server, which makes it easy to say who has got further. A replica reports what it has applied and what it has synced, and that is what `WAIT` and `WAITAOF` look at. Random picks and evictions are in the log as what became of them, and time on a replica is the time in the log, so nothing depends on two clocks agreeing.

After a crash, an incomplete frame at the end of the log is cut off. Damage anywhere else, which a crash cannot cause but a bad disk can, stops the server from starting: it says which file and where, rather than going on without what follows. `bloodkv check` reads all files and verifies every checksum.

**[Backups](backup.md)** are made of the same files. The log is cut into pieces at frame boundaries, and the name of each piece holds its first and last frame, their times, and two checksums: that of its last frame, and that of the frame before its first. So a list of names is enough to know how far a backup goes, which pieces follow each other, how to get to any moment, and what no moment needs any more; nothing has to be written down in a second place that could contradict it. Data that does not go on from what is there, as after a new start with an empty folder, is noticed the same way and gets a folder of its own. The thread that copies tells the writer up to which frame it has got, and files after that are not cleaned up. A frame holds what has happened since the one before, and each change in it has a time of its own. So a moment can lie in the middle of a frame, and then the next piece is needed, too: `restore` puts a shorter frame in the place of that one, with only what happened up to then.

**[Encryption](encryption.md)** sits where a frame goes to the disk and where it comes back (`store/files.blood`), not in a layer around the file system, though Blood would let us wrap `std.sys.Fs` in one. The frame is the unit that everything here relies on: it is there or it is not, it has a number, it is found again from the middle of a file, it is what a backup is cut at and what a torn end is measured in. A layer that knows only bytes and offsets would need blocks of its own, with a tag for each. A power cut in the middle of a write to such a block would look like tampering, appending would mean writing the last one again, with a new nonce to be kept somewhere, and it could not say which frame belongs behind which, which is just what makes a missing one noticeable. So an encrypted file has frames as well, a little longer, with the sum over what is on the disk: `check`, backups and the search behind a damaged spot work on them without any key. All that is above, replay, `ASOF`, feeding replicas, gets the frame in the clear and does not know the difference. The keys are with the service `Safe` (`store/safe.blood`). It does not know where the main key is from (`server/keys.blood`), nor whose cipher it is: the service `Cipher` is OpenSSL in the server (`server/cipher.blood`), Blood's own in the tests, which has not been audited, and none in the libraries. Files in the clear are written and read by the same code as before.

When logging is switched on later, or begins because a replica has come, a snapshot has to bridge what was never logged. Until it is there, a small file named `loose-from` says from where on the log is of no use, and a start leaves that part out.

Every frame has a number, and where numbers are missing between two files, something happened that nobody wrote down. `bloodkv rewind` leaves numbers out as well, so that no frame gets one that another had, but there nothing is missing. So the head of its snapshot says which number the log would have gone on with. The head of a snapshot that is made without a log says that it was. 0.1 reads over both. It did not write them either: in its files an empty frame at the end of a log shows that somebody turned it off.

## In a cluster

As with Sentinel, the rules are a package that has neither network nor clock (`cluster/`): what a message says, who may vote for whom, when somebody counts as gone. `cluster/world_tests.blood` puts many of them into a simulated world, where messages get lost, networks fall apart, and servers crash and forget what they had not written down. At every step, no two primaries may have the same slot with the same epoch, and what clients were told is safe must be there in the end.

`server/bus.blood` is the other half: one thread, the **weaver**, that has the connections to the other servers, hands what arrives to the rules, and does what they decide in this order: first `nodes.conf` is on the disk, then the slots open or close, then answers and messages go out. So nobody hears of a decision that a crash could take back.

**A key's slot decides its shard** when the cluster is on. All keys of a slot are in one shard, commands with several keys need one lock, and each shard keeps a list of the keys of every slot (`engine/slots.blood`). Counting, listing or deleting a slot looks at nothing else. Each shard also has one byte per slot that says whether it is served here. The command reads it while it holds the lock anyway, so a slot can be closed without stopping everything: once each shard has been locked for a moment, nobody is in it any more. Without a cluster all this costs one comparison.

**`MIGRATE`** has a thread of its own (`server/ferry.blood`), so a slow target keeps nobody waiting but the one who asked. Keys are read, sent, and deleted when the other side has confirmed them, if they are still the same; otherwise it starts over. While a key is on its way, whoever wants to write to it waits. In a cluster the target's replica gets it as well before it is deleted here, and our replicas learn that it is gone before the client hears `OK`; neither is waited for longer than half a second. So whichever of the four servers dies, the key is somewhere, and not in two places.

## Memory

A key with a string takes a slot of a flat array and one block of memory that holds both. A small hash, set, sorted set or list does, too: its items follow the key in the same block, each with its length in front (`engine/pack.blood`). With more than 8 items there is an index behind them, 3 bytes for each: one that depends on the name, and two for where it begins. So a search looks at a row of bytes and then goes straight to the item. In a sorted set the items are in order, and a rank is found by halving.

Up to `hash-max-listpack-entries` fields (128) of up to `hash-max-listpack-value` bytes (64) stay in this form, likewise for sets and sorted sets, and up to 512 whole numbers in a set. A list stays in it up to 128 items and 4 KB. What is larger moves into a form of its own for good, and so does a hash whose fields expire.

There, every field, member or item is one block. Hash tables are flat and open-addressed; up to 8 entries need no table and are just looked through. A sorted set also keeps its members' numbers in order, in blocks of up to 256, so a rank is a sum over the sizes of the blocks before it. A list is a ring, so that both ends are at hand. Keys are hashed with SipHash and a random key so that nobody can choose names that collide.

`used_memory`, and so `maxmemory`, counts every block at the size the allocator gives it, header included. It is a running count, kept per key; `engine/mem_tests.blood` compares it with a fresh count after thousands of random commands, and `tests/behave/memory.py` with what the system says. When large values come and go, gaps between the blocks add up to a third on top, about as much as in Valkey. macOS has other sizes for blocks above 1 KB, which are counted as they are there, and it [keeps more of what it is given back](install.md#mac).

## Time series

Samples lie in chunks, each time as the change of its distance to the last one, and each value as the bits in which it differs from the one before, after the published paper on Gorilla (`engine/series.blood`). What an open bucket of a rule has come to is kept with the source.

Queries by label name no keys. So **every shard has an index of its own** for each database, from a label with its value to the places of the series that have it (`engine/series_tags.blood`). Whatever puts a value into a shard or takes one out goes through the same few functions, and those keep the index: `DEL`, `RENAME`, expiry, eviction, loading a file. `FLUSHDB` and `SWAPDB` deal with it as with the keys. A query holds all shards while it asks each index and copies the chunks that it needs, still compressed. Once they are free again it puts the answer together, in the order of names.

**A rule makes a write to one key change another one,** in another shard most of the time. A sample inside a bucket needs only its own shard, and that is what nearly all of them are. When one ends a bucket or changes an old one, the command notices before it has done anything, says which keys it needs, and runs again with their shards locked. Which keys these are can have changed meanwhile, so it looks once more. A transaction with such a series takes all shards, and so does a script.

The log then names all these keys: `TS._WITH settings numkeys key ... command` stands for the command itself. So a replay holds the same shards and comes after everything that either of them did before. The settings are in there because a replica may have others. `RETENTION` counts from the newest sample and not from the clock, so replay is exact there, too.

Both ends of a rule know each other by name. `RENAME` tells the other side; when a key is deleted, expires or is evicted, the other side finds out when it next looks for it, sees that nobody there knows of the rule, and drops its end.

## Search

**Every shard has an index of its own** for each `FT.CREATE`, over the documents that live in it (`engine/index.blood`). A write changes only what is behind the lock it holds anyway. A search visits one shard after the other, each for a short time, and puts the answers together (`engine/hunt.blood`).

That raises two questions. *Is what it finds still true when it is handed over?* Each document has a number that every change to it renews. Before the contents of a document go into the answer, its number must be the one it had when it matched; if not, that shard is searched once more, and this time the contents are read under the same lock. So a document that is returned matches, and one that matched all the time is never missing. What is not promised is that all shards are seen at one moment: of two documents that change together in a transaction, a search can see one before and one after. *Are scores the same as with one large index?* Yes: the shards first add up how many documents have each word and how long they are, and only then does any of them count points. `FT.HYBRID` is two such searches, one after the other, whose lists are put together before the steps of `FT.AGGREGATE` (`engine/blend.blood`).

**One place knows of every change.** Whatever happens to a value ends in the same few functions of a shard, those that keep the memory count and wake those who wait. There, and where keys come and go, one branch asks whether there is an index at all. No command knows of it, whether it comes from a client, a script, the log or another server. Without an index nothing measurable changes; `HSET` of a field that no index has costs about a tenth more with one.

**A definition is data, an index is not.** `FT.CREATE` is in the log and in snapshots, so replicas and `REVERT` have it as well. The index itself is made from the documents: after a start, and when it is new, a few documents at a time and each shard by itself, while others write (`Shard.index_some`). A document that is changed meanwhile goes in right then. All of this happens in database 0, the only one that is indexed, as in RediSearch.

**In memory,** each word has the numbers of its documents as distances, one to three bytes each, with how often and in which fields. What a query finds in a shard is a row of bits, one per document, so `AND`, `OR` and `NOT` go 64 documents at a time. A document with eight words, a tag and a sortable number takes 277 bytes in the index, about half of what RediSearch reports for the same.

**No search is endless.** Whatever takes time is paid for from an account that `TIMEOUT` fills, in steps rather than by a clock, as the engine has none. An empty account ends the search with what it has: less than there is, but nothing that does not match. No shard is held for more than about 30 ms, however long the time limit is; a common search holds one for far less than a millisecond. Where looking for the nearest vectors takes longer, it is done for some of the rows at a time, and the search rests for a moment in between, or those who wait would not get in: a lock goes to whoever asks first. A few more are kept than are wanted, as some may change before the end. Queries can be nested 200 levels deep and have 65,536 parts.

**Sums and groups** use the same way through the shards (`engine/tour.blood`). First each shard says which documents it has, which makes one list in the order in which they were indexed. Then the values are fetched a few thousand documents at a time and go through the steps, `GROUPBY` as well, with no lock held. Others may write in between: a document that is not as it was when it was found is put aside, and its shard is asked again at the end whether it is still found. Rows for `WITHCURSOR` wait in the first shard, 128 cursors at most, and count towards the memory.

**Vectors** are in a graph for each shard, the same as for vector sets, with the row number of a document as the name of its vector (`engine/nearby.blood`). A search among few documents, by a filter or because the shard is small, compares with each of them; the graph is only walked when that takes less. The nearest are found in two rounds: every shard names its best, the best of those are the answer, and a shard where one of them has changed since is asked again.

## Tests

`tests/run.sh build/bloodkv` runs all of it; name parts to run only those. What needs a program that is not there is left out, and it says so.

| Part | |
|---|---|
| `unit` | Tests inside the packages. Data structures against simple models, the store against a simulated disk that loses power at every single write, in the clear and encrypted |
| `behave` | The server as its users see it: HTTP, MCP, the dashboard in a real browser, JSON, vectors, the command line, scripts that never end, clients that never read, random arguments to every command, backups to a stand-in for S3 that checks every signature and fails as often as it can |
| `tables` | Files and SQL, compared with DuckDB and the programs that write such files. `SQLTESTS=path/to/duckdb/test/sql` also runs the tests of DuckDB |
| `embed` | The C library from C and Python, the WebAssembly module from Node |
| `crash` | `SIGKILL` while clients write; then everything acknowledged must be there. Three servers that follow each other, any of them killed at any time, with takeovers: they must end up the same, show nothing torn, and have what `WAIT` confirmed. Then both once more with encrypted files |
| `fuzz` | Random commands to BloodKV and Valkey, every reply compared, and a replica compared in the end. `REFERENCE=path/to/redis-server` compares with another one, and with what that one has and older ones lack. `SEARCH="path/to/redis-server path/to/redisearch.so path/to/rejson.so"` compares `FT.*` with Redis 8 |
| `valkey` | The test suite of Valkey 8.0.6, and `valkey-tls` the same with every connection encrypted |
| `sentinel` | The tests Valkey has for its Sentinel, with BloodKV on both sides |
| `cluster` | Clients count while slots move and servers are killed, also with real Valkeys in the same cluster; not one count may be missing. Random commands to a cluster of ours and one of theirs, every reply compared. The tests Valkey has for its cluster |
| `clients` | Client libraries in eight languages, and a shell |
| `packages` | npm, pip, `.deb`, `.rpm`, Homebrew and the install script: made, installed and tried, the services with a real systemd |
