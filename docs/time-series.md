# Time series

What a sensor measures, how busy a server is, what a share costs: numbers, each with its time. BloodKV keeps them in very little memory, sums them up as they come in, and finds them by their labels. The commands are those of RedisTimeSeries, so its client libraries work.

```
TS.CREATE temp:kitchen RETENTION 86400000 LABELS room kitchen unit C
TS.CREATE temp:attic RETENTION 86400000 LABELS room attic unit C
TS.ADD temp:kitchen 1767225600000 20.5                    → 1767225600000
TS.ADD temp:kitchen 1767225630000 21.5                    → 1767225630000
TS.MADD temp:kitchen 1767225660000 21 temp:attic 1767225660000 14.5
TS.GET temp:kitchen                                       → 1767225660000 21
TS.RANGE temp:kitchen - +                                 → 1767225600000 20.5 1767225630000 21.5 1767225660000 21
TS.RANGE temp:kitchen - + AGGREGATION avg 60000           → 1767225600000 21 1767225660000 21
```

Times are in milliseconds, and `*` is now. `RETENTION` says how long a sample is kept, here a day. The last line asks for one value a minute.

## Keep the averages for longer

A day of every reading, and a year of one value an hour. A rule has each hour written into a second series:

```
TS.CREATE temp:kitchen:hour RETENTION 31536000000 LABELS room kitchen unit C per hour
TS.CREATERULE temp:kitchen temp:kitchen:hour AGGREGATION avg 3600000
TS.ADD temp:kitchen 1767229200000 22                      → 1767229200000
TS.ADD temp:kitchen 1767231000000 23                      → 1767231000000
TS.ADD temp:kitchen 1767232800000 19                      → 1767232800000
TS.RANGE temp:kitchen:hour - +                            → 1767229200000 22.5
TS.RANGE temp:kitchen:hour - + LATEST                     → 1767229200000 22.5 1767232800000 19
```

- An hour is written down once the next one begins. `LATEST` shows the one that is not over yet, too.
- A rule counts from when it is made. What was there before is left out, as you see.
- A sample that comes late or is deleted changes the hour that it belongs to.
- `avg`, `sum`, `min`, `max`, `range`, `count`, `first`, `last`, `std.p`, `std.s`, `var.p`, `var.s`, `twa` (the mean by time, for readings at uneven intervals), `countnan` and `countall` are there. A series can have several rules.

To have this for every new series by itself: `bloodkv --ts-compaction-policy "avg:1h:365d;max:1h:365d"`. `TS.ADD temp:cellar * 9` then makes `temp:cellar`, `temp:cellar_AVG_3600000` and `temp:cellar_MAX_3600000`.

## What a dashboard asks

It does not know the names, only the labels:

```
TS.QUERYINDEX unit=C per=                                 → temp:attic temp:kitchen
TS.MGET FILTER room=kitchen per=                          → temp:kitchen 1767232800000 19
TS.MRANGE - + COUNT 1 AGGREGATION max 60000 FILTER unit=C per=
TS.MRANGE - + AGGREGATION max 7200000 FILTER unit=C per= GROUPBY unit REDUCE max
```

The third line gives each room its own curve, with a point a minute. The last one makes one curve of all, the warmest room at any time.

| | |
|---|---|
| `room=kitchen`, `room!=kitchen` | has this value, has not |
| `room=(kitchen,attic)`, `room!=(kitchen,attic)` | one of these, none of these |
| `room=`, `room!=` | has no such label, has one |

All conditions have to hold, and one at least must name a value with `=`.

## Good to know

- **Memory.** A reading every ten seconds takes a quarter of a byte while it stays the same, and one and a half when every fifth differs. Written out it would be 16. Numbers with many digits that always change take more, up to 9 bytes or so.
- **One value for each time.** A second one is refused, unless `ON_DUPLICATE` or `DUPLICATE_POLICY` says what to do: `LAST`, `FIRST`, `MIN`, `MAX`, `SUM`. So a sender can repeat what it is not sure of with `ON_DUPLICATE LAST`.
- **`RETENTION` looks at the newest sample,** not at the clock. A series that gets nothing more keeps what it has. To have it vanish, use `EXPIRE`.
- **Waiting for samples:** `TS.READ temp:kitchen $ BLOCK 5000 1` answers as soon as one arrives.
- **A crash, a replica, [time travel](time-travel.md):** as with everything else. A sample and what it does to other series happen together, or not at all. `ASOF -1h TS.RANGE ...` shows what was known then. After `REVERT`, a series has its samples and labels again, but its rules have to be made once more, as after `DUMP` and `RESTORE`.
- **Coming from Redis:** series are taken along, rules included, whether you [follow a running server](moving.md) or load its file. [What is different](compatibility.md#what-is-different)
