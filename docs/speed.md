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
| GET | 177,344/s, 0.17 ms | 177,265/s, 0.27 ms | 177,265/s, 0.29 ms |
| SET | 199,401/s, 0.17 ms | 145,111/s, 0.35 ms | 145,111/s, 0.37 ms |
| INCR | 199,900/s, 0.17 ms | 145,402/s, 0.34 ms | 145,058/s, 0.35 ms |
| HSET | 199,501/s, 0.16 ms | 133,023/s, 0.39 ms | 145,058/s, 0.36 ms |
| LPUSH | 212,427/s, 0.16 ms | 133,023/s, 0.38 ms | 145,111/s, 0.36 ms |
| ZADD | 212,370/s, 0.17 ms | 132,978/s, 0.40 ms | 133,023/s, 0.38 ms |
| MGET of 10 | 176,991/s, 0.18 ms | 177,344/s, 0.21 ms | 177,344/s, 0.24 ms |
| MSET of 10 | 96,700/s, 0.46 ms | 76,024/s, 0.73 ms | 76,024/s, 0.73 ms |
| EVAL | 88,593/s, 0.49 ms | 122,756/s, 0.44 ms | 123,001/s, 0.44 ms |

**32 at a time**

| | BloodKV 0.1.0 | Redis 7.0.15 | Valkey 8.0.6 |
|---|---:|---:|---:|
| GET | 3,647,762/s, 0.29 ms | 2,433,462/s, 0.67 ms | 2,268,298/s, 0.73 ms |
| SET | 1,965,457/s, 0.78 ms | 679,134/s, 2.68 ms | 579,186/s, 3.02 ms |
| INCR | 2,127,836/s, 0.73 ms | 809,281/s, 2.17 ms | 797,013/s, 2.17 ms |
| HSET | 1,362,433/s, 1.26 ms | 617,551/s, 2.85 ms | 637,868/s, 2.73 ms |
| LPUSH | 1,200,808/s, 1.19 ms | 428,166/s, 4.33 ms | 435,800/s, 3.98 ms |
| ZADD | 1,133,846/s, 1.64 ms | 531,034/s, 3.45 ms | 599,686/s, 2.97 ms |
| MGET of 10 | 1,132,338/s, 1.15 ms | 1,120,354/s, 1.14 ms | 1,062,239/s, 1.37 ms |
| MSET of 10 | 113,748/s, 16.69 ms | 150,905/s, 12.49 ms | 135,467/s, 14.29 ms |
| EVAL | 245,254/s, 7.03 ms | 375,019/s, 5.18 ms | 354,051/s, 5.38 ms |

<!-- end of numbers -->

## How this was measured

- With `redis-benchmark`, 64 clients on 2 threads, 100,000 different keys. "One at a time" means that each client waits for a reply before it sends the next command, "32 at a time" that it sends 32 and then waits for 32.
- **All servers write a log and sync it every second.**
- On one virtual machine with 4 cores, which the servers and `redis-benchmark` had to share. So the first set of numbers is mostly about the network stack and the benchmark itself. On a larger machine all of them get faster, and those that use several cores get more of it.
- Valkey can spread its network traffic over several threads (`io-threads`). With only 4 cores that made it slower here, so it ran with its default settings. On a large machine, turn it on before you compare.

Measure for yourself. `make CPU=native` builds for the machine at hand, which makes no difference to the numbers above, but searching vectors gets about a third faster and `BITCOUNT` three times.

```sh
tools/compare.py build/bloodkv redis-server valkey-server
```

## Why

Redis and Valkey run commands on one thread. BloodKV runs them on all of them: each connection belongs to a thread, and each key to one of 64 parts of the data, which has a lock of its own. Writers do not wait for each other unless they want the same part, and the log is written by yet another thread.

## Where it is slower

**Scripts.** The Lua interpreter here is written in Blood and walks through bytecode, while Redis and Valkey run the original in C. They ran at 65 to 72 % of the speed here. Scripts that only touch the keys they were given run at the same time as other commands and as each other, see [below](#scripts-that-run-side-by-side); all others run one at a time, as in Redis. If a script only does what `LOCK`, `THROTTLE`, `QPOP`, `SET ... IFEQ` or `FETCH` do, those are much faster than any script.

**Writes to many keys at once.** `MSET` with ten keys changes about ten of the 64 parts, and nobody may see half of it, so it has to hold all of them at the same time. Such commands wait for each other, and several threads do not help them. In long rows they ran at 75 to 84 % of the speed of the others.

**Reads of many keys** are a tie. `MGET` holds nothing for longer than it takes to read one key. It checks at the end that nothing it read has changed, and starts over if something has.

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
