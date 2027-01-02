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
| `HISTORY key [COUNT n] [SINCE time] [WITHIDS] [PREVIEW bytes]` | The changes made to a key, newest first, each with its time in milliseconds or, `WITHIDS`, with its [id](#two-changes-in-one-millisecond). `PREVIEW` [shortens long values](#long-values). |
| `ASOF time command key ...` | Any reading command, answered as it would have been back then: `ASOF -2h ZRANGE scores 0 9 REV`. Also a [question in SQL](sql.md): `ASOF -1d SQL "SELECT count(*) FROM hashes('user:*')"`. |
| `REVERT key time` | Puts one key back. That is an ordinary change, so it can be reverted too. |
| `bloodkv rewind --to TIME` | Puts everything back, with the server stopped. What came after stays in the history: rewind forward again if you went too far. |
| `bloodkv export --at TIME file.rdb` | Writes the data as it was, as a file that Redis and Valkey can load from 7.2 on. [What it leaves out](moving.md#going-back). |

With the time of a change from `HISTORY`, you get what was there right before it. One millisecond more, and you get what it made of that. So `REVERT price 1798337152784` takes back exactly that change and all after it.

A time is how long ago (`-90s`, `-5m`, `-2h`, `-1d`), a date (`2026-01-31T12:00:00Z`, or more exactly `2026-01-31T12:00:00.25Z`), seconds or milliseconds since 1970, or the id of a change.

The dashboard shows the same as a timeline next to each key, and agents get it through MCP as the tools `key_history` and `undo`.

## When somebody sets the clock

When the clock of the computer is set forward, a server goes along within moments: keys whose end has passed run out, and changes get the new time.

When it is set back, time in the server does not go back with it, so the history stays in order. It goes on at half speed until both say the same: ten hours are made up in twenty, a tenth of a second in two tenths. The same happens when a server starts or a replica takes over, and the last change in the log is ahead of the clock. Until both agree

- `TIME`, `HISTORY` and `now()` in SQL are ahead of the clock,
- keys live up to twice as long as they were told to: one with `EX 60` up to two minutes,
- an end that is given as a date, as with `EXPIREAT`, comes early, by as much as the server is ahead. If the date is over by then, the key is gone at once.

If it is about more than a second, the log file says by how much the clock was set, and when both say the same again. Timeouts, pauses and failovers go by how much time has really passed, and do not notice.

If the server is ahead by more than a day, half speed takes long. Then stop it, and `bloodkv rewind --to TIME` with a time right before the clock was wrong goes back to that moment: keys that have run out because of it are there again, and what was changed after it is gone from the data, but still in `HISTORY`. Do not wait long: at half speed, the 24 hours of `history-hours` are over after two days, and sooner if `history-bytes` is full.

## A key that has run out

`REVERT` brings it back with its value. Its old end has passed, so with that it would be gone again at once. It comes back without one, and the answer says so:

```
> SET code 4711 PX 300
OK
> GET code
(nil)
> HISTORY code WITHIDS
1) 1) "1798834481848-0"
   2) 1) "SET"
      2) "code"
      3) "4711"
      4) "PX"
      5) "300"
> REVERT code 1798834481848-0
OK, without an expiry: the old one has passed
> GET code
"4711"
> TTL code
(integer) -1
```

From then on the key stays until you delete it or give it a new end, with `EXPIRE code 60`. When the old end is still to come, the key gets it back, and the answer is `OK`.

**Fields of a hash** can have an end of their own. They come back in the same way, and the answer says how many:

```
> HSET session user ann code 4711 token x9
(integer) 3
> HPEXPIRE session 300 FIELDS 2 code token
1) (integer) 1
2) (integer) 1
> HGETALL session
"user" => "ann"
> REVERT session 1798839432273-0
OK, 2 fields without an expiry: the old ones have passed
> HGETALL session
"user" => "ann"
"code" => "4711"
"token" => "x9"
```

A field whose end is still to come keeps it. When the key had an end that has passed, too, the answer is `OK, the key and 2 fields without an expiry: the old ones have passed`.

**A [lock](building-blocks.md#locks-that-are-safe-to-use) does not come back** when its time is over. Without an end nobody else would ever get it. Nothing changes then, and whoever holds it now keeps it:

```
> LOCK deploy bob 30000
(integer) 1798839433328000
> REVERT deploy 1798839432276-0
OK, but the lock is not back: its time has passed
> LOCKINFO deploy
"owner" => "bob"
"token" => (integer) 1798839433328000
"ttl" => (integer) 29985
```

**`REVERT` does not take a lock from whoever holds it now.** Otherwise two would work on the same thing, and only one of them would know. To go back to when somebody else had it, or nobody, or the key was something else, is an error, and nothing changes:

```
> LOCK backup ann 600000
(integer) 1798847052135000
> UNLOCK backup ann
(integer) 1
> LOCK backup bob 600000
(integer) 1798847054351000
> REVERT backup 1798847052135-0
(error) ERR somebody holds this lock now, and REVERT does not take it from them: wait until they release it or its time is over
> LOCKINFO backup
"owner" => "bob"
"token" => (integer) 1798847054351000
"ttl" => (integer) 599277
```

Wait until the lock is released or its time is over, then `REVERT` works. `LOCKINFO` tells who has it and for how long. The same name is not enough either: whoever released a lock and took it again has a new token, and the old one does not come back over it. Only when it has been the same lock all the time does `REVERT` go through, and gives it the end that it had then.

All of that is so for `LOCK`. A lock that a program makes with `SET lock me NX PX 300` is a text like any other. It comes back whoever holds it now, and without an expiry when that has passed: delete it then.

The dashboard says the same above the value, errors at the top of the page, and agents get these answers from `undo`. A program that looks at the answer should expect more than `OK`: what begins with `OK, but` has changed nothing, and everything else that begins with `OK` has worked. An error has changed nothing, either.

## Two changes in one millisecond

A program that changes a key twice in a row does both in the same millisecond, so the time does not tell them apart. `WITHIDS` gives each change a name of its own, like the id of a stream entry: the time, and a number.

```
> QPUSH mail hello ID j1
"j1"
> QPOP mail
1) 1) "j1"
   2) "hello"
   3) (integer) 1
> HISTORY mail WITHIDS
1) 1) "1798700744758-1"
   2) 1) "QPOP"
      2) "mail"
2) 1) "1798700744758-0"
   2) 1) "QPUSH"
      2) "mail"
      3) "hello"
      4) "ID"
      5) "j1"
> ASOF 1798700744758-0 QLIST mail ready
1)  1) "id"
    2) "j1"
    3) "body"
    4) "hello"
    5) "state"
    6) "ready"
    7) "tries"
    8) (integer) 0
    9) "priority"
   10) (integer) 0
   11) "due-in"
   12) (integer) 0
> REVERT mail 1798700744758-0
OK
```

**An id means right after that change.** That differs from a time, which is a moment before it: `REVERT mail 1798700744758-0` keeps the `QPUSH` and takes back what came later, `REVERT mail 1798700744758` takes back both.

Ids go wherever `HISTORY`, `ASOF` and `REVERT` take a time, also with `SINCE`, `ASOF id SQL "..."`, `as_of := 'id'`, and in `bloodkv rewind --to` and `bloodkv export --at`.

The number counts the changes to **all keys** in that millisecond, in the order of the log. So an id is a moment for the whole database, and `ASOF id MGET a b` shows both keys at that moment, whichever of them was changed. It also means that the ids of one key can have holes: `-3`, `-8`, `-9`.

- A transaction or a script is one change, whatever it does to how many keys. Nobody could see anything in between, and all its lines in `HISTORY` have the same id.
- The number is not written down but counted from the log. So ids work in a log from before there were any, and a change has the same id after a restart, after a crash, after `BGREWRITEAOF`, and on every replica that has it in its log.
- Where the log begins, counting is not possible: once older files are deleted, and on a replica that got a copy of the data, nobody knows how many changes there were before in that one millisecond. `HISTORY` then gives the time without a number. An id from before gets the answer `history does not go back that far`, and [from when on it does](#since-when).
- In a cluster every server counts for itself, as the past of a key [stays where it was made](cluster.md).
- [Setting the clock](#when-somebody-sets-the-clock) does not disturb the ids of a server. In the log of a server before 0.2.0 or of the [library](embedding.md), some milliseconds can be there twice because the clock was set back. Their ids can then mean another change, or have no number.

## Long values

`HISTORY` answers every change with all that was written, so 50 versions of a page of 1 MB are 50 MB. With `PREVIEW 10` each word is cut after 10 bytes, and next to the command stands how long its words were:

```
> SET page "<!doctype html><title>Hello</title>"
OK
> HISTORY page PREVIEW 10
1) 1) (integer) 1798781497917
   2) 1) "SET"
      2) "page"
      3) "<!doctype "
   3) 1) (integer) 3
      2) (integer) 4
      3) (integer) 35
```

A word is whole when it is as long as its number says. The name of the command is never cut. `PREVIEW 0` tells only what was done and how large it was. The cut is made between bytes, so it can go through a letter that takes more than one.

To see one of them whole, ask for that moment: `ASOF id GET page`, with the id of the change from `HISTORY page PREVIEW 10 WITHIDS`.

Agents that ask through MCP get at most 1000 bytes of each value from `key_history`, and are told so, with the full length. With `"full": true` they get everything.

## Since when

`INFO persistence` says from when on everything is known, in milliseconds like the times in `HISTORY`:

```
history_since:1798821914471
```

The dashboard says it next to the timeline of a key.

- As long as nothing was deleted, that is the time of the first change of all. Before that there was nothing, and nothing is the answer: `ASOF` finds no keys then, and `bloodkv rewind` makes an empty database.
- Once older files were deleted, and on a replica that got [a copy of the data](replication.md#a-short-interruption-and-a-long-one), it is the time of the snapshot that the log goes on from. So `HISTORY` of a key can be empty although the key is there: it has not been changed since then.
- After a time without a log it is the moment when there was one again. Some times before it may be known as well, but not all.
- There is no such line while there is no log, and before the first change.

A question about a time that nobody knows is an error. It names the first moment after it that there is an answer for:

```
> ASOF -3d GET price
ERR history does not go back that far: what was there is known from 2027-01-01T16:45:14.471Z on
```

It begins with `history does not go back that far`, or with `the log has a gap before that time` when there was no log for a while. After several such times it names the end of the one you asked about, and `INFO` the end of the last. `bloodkv rewind` and `bloodkv export` say the same as `ASOF`, and change and write nothing then. A time after everything in the files is now: they take what a server would start with.

Going back with `bloodkv rewind` leaves no gap. The moments before it can be asked about as before, those from the time that was taken back as well.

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

Old files are deleted after each snapshot. When that does not work, the log of the server says so once, with the reason, and once more when it works again.

With `appendonly no` there is no log, and so no past.

## What it is not

A backup. The history lives on the same disk as the data. [`--backup s3://bucket/path`](backup.md), or a folder on another disk, keeps a copy of both somewhere else, all the time.
