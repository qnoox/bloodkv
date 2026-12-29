# BloodKV, inside your program

A key-value store with the commands of Redis, as one library: strings, hashes, lists, sets, sorted sets, streams, JSON, vectors, queues, locks, rate limits. No server, no dependencies. Its files survive a crash, and every key has a past.

```sh
pip install bloodkv
```

```python
from bloodkv import BloodKV

db = BloodKV("data")                # a folder; BloodKV() lives in memory
db("SET", "hello", "world")
db("GET", "hello")                  # b'world'
db("ZADD", "scores", 10, "ann")
db.all([["INCR", "n"], ["GET", "n"]])

db("HISTORY", "hello")              # everything it used to be
db("ASOF", "-1h", "GET", "hello")   # what it was an hour ago
```

A call takes a few microseconds, since there is no network in between. Any thread may call at any time.

The folder is that of [the server](https://github.com/qnoox/bloodkv): stop using it here and start `bloodkv --dir data` on it, for several programs at once, every Redis client, HTTP, scripts and a dashboard.

[All commands](https://github.com/qnoox/bloodkv/blob/main/docs/commands.md) · [More about embedding](https://github.com/qnoox/bloodkv/blob/main/docs/embedding.md)
