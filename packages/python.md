# BloodKV

A key-value store that speaks the protocol of Redis, and remembers: every key has a past that you can look at, query and bring back. Strings, hashes, lists, sets, sorted sets, streams, JSON, vectors, search, SQL, queues, locks, rate limits.

**Experimental, and work in progress.** Do not give it the only copy of something you need.

```sh
pip install bloodkv
```

## The server

```sh
bloodkv --dir data                  # on port 6379, with a dashboard at http://localhost:6379
bloodkv cli set hello world         # or any Redis client, in any language
```

With `pipx install bloodkv` or `uvx bloodkv` it needs no project around it.

## Inside your program, without a server

```python
from bloodkv import BloodKV

db = BloodKV("data")                # a folder; BloodKV() lives in memory
db("SET", "hello", "world")
db("GET", "hello")                  # b'world'
db("ZADD", "scores", 10, "ann")
db.all([["INCR", "n"], ["GET", "n"]])

db("HISTORY", "hello")              # everything it used to be
db("ASOF", "-1h", "GET", "hello")   # what it was an hour ago

db("HSET", "user:1", "name", "Ana", "age", 31)
db.sql("SELECT name, age FROM hashes('user:*') WHERE age > ?", [30])       # [('Ana', 31)]
db.sql("SELECT land, sum(amount) FROM 'sales.csv' GROUP BY land")          # files, too
```

A call takes a few microseconds, and a question in SQL some more, since there is no network in between. Any thread may call at any time.

Both use the same files: stop the one, and start the other on the same folder.

[Everything about it](https://github.com/qnoox/bloodkv) · [All commands](https://github.com/qnoox/bloodkv/blob/main/docs/commands.md) · [More about embedding](https://github.com/qnoox/bloodkv/blob/main/docs/embedding.md)
