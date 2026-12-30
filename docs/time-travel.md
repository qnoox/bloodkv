# Time travel

Every database that keeps a log knows what it was. BloodKV lets you ask.

```
> SET price 10
OK
> SET price 12
OK
> HISTORY price
1) 1) (integer) 1798337152784
   2) 1) "SET"
      2) "price"
      3) "12"
2) 1) (integer) 1798337151580
   2) 1) "SET"
      2) "price"
      3) "10"
> ASOF 1798337152784 GET price
"10"
> REVERT price 1798337152784
OK
```

The number is the time of the change to 12, as `HISTORY` shows it: use the one you get. `ASOF -5m GET price` asks about five minutes ago.

| | |
|---|---|
| `HISTORY key [COUNT n] [SINCE time]` | The changes made to a key, newest first, each with its time in milliseconds. |
| `ASOF time command key ...` | Any reading command, answered as it would have been back then: `ASOF -2h ZRANGE scores 0 9 REV`. Also a [question in SQL](sql.md): `ASOF -1d SQL "SELECT count(*) FROM hashes('user:*')"`. |
| `REVERT key time` | Puts one key back. That is an ordinary change, so it can be reverted too. |
| `bloodkv rewind --to TIME` | Puts everything back, with the server stopped. What came after stays in the history: rewind forward again if you went too far. |
| `bloodkv export --at TIME file.rdb` | Writes the data as it was, as a file that Redis and Valkey can load from 7.2 on. [What it leaves out](moving.md#going-back). |

With the time of a change from `HISTORY`, you get what was there right before it. One millisecond more, and you get what it made of that. So `REVERT price 1798337152784` takes back exactly that change and all after it.

A time is how long ago (`-90s`, `-5m`, `-2h`, `-1d`), a date (`2026-01-31T12:00:00Z`, or more exactly `2026-01-31T12:00:00.25Z`), or seconds or milliseconds since 1970.

The dashboard shows the same as a timeline next to each key, and agents get it through MCP as the tools `key_history` and `undo`.

## Somebody ran FLUSHALL

```sh
bloodkv cli shutdown
bloodkv rewind --to 2026-12-27T09:41:00Z
bloodkv
```

## What it costs

Nothing while you write: the log is written anyway, for durability. Questions about the past are answered from the files, by a thread of their own. They read the last snapshot before the moment you ask about and the log from there on, only for the keys in question. That takes milliseconds in a small database and seconds in one of many gigabytes, so it is for people and repairs rather than for the hot path.

How far back it goes is up to you:

| Setting | Default | |
|---|---|---|
| `history-hours` | `24` | Files older than this are deleted, once they are not needed to start either |
| `history-bytes` | `1gb` | Whatever its age, no more than this is kept |

With `appendonly no` there is no log, and so no past.

## What it is not

A backup. The history lives on the same disk as the data. [`--backup s3://bucket/path`](backup.md), or a folder on another disk, keeps a copy of both somewhere else, all the time.
