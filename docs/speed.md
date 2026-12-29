# Speed

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/speed-dark.svg">
  <img src="images/speed-light.svg" alt="Requests per second of BloodKV, Redis and Valkey in nine tests">
</picture>

Requests per second, and the median time a client waits. The median of three runs.

<!-- numbers -->
**One at a time**

| | BloodKV 0.1.0 | Redis 7.0.15 | Valkey 8.0.6 |
|---|---:|---:|---:|
| GET | 177,186/s, 0.17 ms | 159,553/s, 0.34 ms | 159,553/s, 0.32 ms |
| SET | 177,265/s, 0.17 ms | 113,992/s, 0.46 ms | 122,756/s, 0.42 ms |
| INCR | 159,553/s, 0.20 ms | 132,978/s, 0.40 ms | 133,023/s, 0.41 ms |
| HSET | 177,344/s, 0.18 ms | 113,927/s, 0.46 ms | 113,992/s, 0.45 ms |
| LPUSH | 199,004/s, 0.16 ms | 132,978/s, 0.38 ms | 132,978/s, 0.40 ms |
| ZADD | 177,699/s, 0.17 ms | 122,793/s, 0.44 ms | 132,890/s, 0.40 ms |
| MGET of 10 | 159,489/s, 0.21 ms | 133,244/s, 0.38 ms | 145,111/s, 0.34 ms |
| MSET of 10 | 132,934/s, 0.24 ms | 57,021/s, 1.05 ms | 61,401/s, 0.83 ms |
| EVAL | 159,553/s, 0.20 ms | 93,885/s, 0.59 ms | 99,750/s, 0.56 ms |

**32 at a time**

| | BloodKV 0.1.0 | Redis 7.0.15 | Valkey 8.0.6 |
|---|---:|---:|---:|
| GET | 3,397,928/s, 0.32 ms | 1,824,667/s, 0.87 ms | 1,458,858/s, 1.14 ms |
| SET | 1,962,886/s, 0.74 ms | 485,612/s, 3.07 ms | 566,585/s, 2.98 ms |
| INCR | 2,433,462/s, 0.60 ms | 578,816/s, 3.54 ms | 629,161/s, 2.66 ms |
| HSET | 2,126,950/s, 0.71 ms | 566,850/s, 2.85 ms | 637,453/s, 2.63 ms |
| LPUSH | 1,501,112/s, 1.12 ms | 383,200/s, 4.23 ms | 489,972/s, 3.68 ms |
| ZADD | 1,822,320/s, 0.85 ms | 404,461/s, 4.06 ms | 522,729/s, 3.23 ms |
| MGET of 10 | 908,767/s, 1.06 ms | 708,279/s, 2.35 ms | 636,751/s, 2.59 ms |
| MSET of 10 | 254,771/s, 7.10 ms | 132,642/s, 13.37 ms | 123,044/s, 13.55 ms |
| EVAL | 850,927/s, 2.17 ms | 357,447/s, 5.40 ms | 318,364/s, 5.99 ms |

<!-- end of numbers -->

## How this was measured

- With `redis-benchmark`, 64 clients on 2 threads, 100,000 different keys. "One at a time" means that each client waits for a reply before it sends the next command, "32 at a time" that it sends 32 and then waits for 32.
- **All servers write a log and sync it every second.**
- On one virtual machine with 4 cores, which the servers and `redis-benchmark` had to share. So the first set of numbers is mostly about the network stack and the benchmark itself. On a larger machine all of them get faster, and those that use several cores get more of it.
- Valkey can spread its network traffic over several threads (`io-threads`). With only 4 cores that made it slower here, so it ran with its default settings. On a large machine, turn it on before you compare.

Measure for yourself. The numbers are from `make tuned`, which is how the programs of a release are built, too; just `make` is 10 to 20 % slower. `make CPU=native` builds for the machine at hand, which makes no difference to the numbers above, but searching vectors gets about a third faster and `BITCOUNT` three times.

```sh
tools/compare.py build/bloodkv redis-server valkey-server
```

## Why

Redis and Valkey run commands on one thread. BloodKV runs them on all of them: each connection belongs to a thread, and each key to one of 64 parts of the data, which has a lock of its own. Writers do not wait for each other unless they want the same part, and the log is written by yet another thread.

## Where it is slower

**Scripts that calculate a lot.** The Lua interpreter here is written in Blood and walks through bytecode, while Redis and Valkey run the original in C. A script that adds up numbers in a loop three million times took 182 ms here, 35 ms in Redis and 51 ms in Valkey. One that calls `INCR` 300,000 times took twice as long as there, and one that sorts texts took a little over half as long. What people write are mostly short scripts around a few commands, like the one in the tables above. These come out ahead, because scripts that only touch the keys they were given run at the same time as other commands and as each other, see [below](#scripts-that-run-side-by-side). All others run one at a time, as in Redis. If a script only does what `LOCK`, `THROTTLE`, `QPOP`, `SET ... IFEQ` or `FETCH` do, those are much faster than any script.

**Commands with many keys** gain the least from several threads. `MSET` with ten keys changes about ten of the 64 parts, and nobody may see half of it, so it has to hold all of them at the same time, and such commands wait for each other. When a client sends several of them without waiting for replies, they are done together. `MGET` holds nothing for longer than it takes to read one key. It checks at the end that nothing it read has changed, and starts over if something has.

## Scripts that run side by side

A script has to be atomic: nobody may see half of what it does. The simple way is to stop everything else while it runs. BloodKV looks at a script when it sees it for the first time, and works out which keys its commands can touch. If those can only be the ones in `KEYS`, it takes just the parts of the data that these are in, and everything else goes on.

You need not do anything for this, except what Redis asks for anyway: **pass the names of all keys in `KEYS`**. This is such a script:

```lua
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end
return n <= tonumber(ARGV[2])
```

So are those with `for i = 1, #KEYS`, `for i, k in ipairs(KEYS)` and `redis.call('DEL', unpack(KEYS))`. A script runs alone when it

- puts the name of a key together itself, or takes it from `ARGV` or from what a command answered,
- names its command by anything but a fixed word,
- has functions of its own, `while` or `repeat`, loops inside of loops, or sets a global variable,
- uses `pcall`, `string.rep`, or string functions with patterns, which can take long,
- calls something that is about all the data, like `KEYS`, `SCAN`, `DBSIZE` or `PUBLISH`,
- is a function from `FUNCTION LOAD`, or is given more than 1000 keys and arguments.

Both ways the result is the same. `INFO stats` counts the ones that ran side by side as `concurrent_scripts`.

## Memory

What a key takes of the machine's memory, its name included, with a million of them:

| | BloodKV | Redis 7.0.15 | Valkey 8.0.6 |
|---|---:|---:|---:|
| hash with 4 short fields | 156 bytes | 149 bytes | 169 bytes |
| set of 3 short members | 144 bytes | 313 bytes | 137 bytes |
| sorted set of 5 | 157 bytes | 130 bytes | 151 bytes |
| list of 5 | 147 bytes | 225 bytes | 137 bytes |
| string of 32 bytes | 152 bytes | 149 bytes | 121 bytes |
| member of a large sorted set | 116 bytes | 117 bytes | 126 bytes |

## Durability has a price

With `--appendfsync always`, no reply is sent before the change is on the disk. How fast that is depends on the disk, and on how many clients write at the same time, since they share one sync.
