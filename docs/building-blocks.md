# Building blocks

Things that every second project builds out of a key-value store and a script, and that are easy to get subtly wrong. Here they are commands, each atomic, each in the log, each usable from any Redis client's "send this command" function.

## Job queues

```
QPUSH mail '{"to":"ann"}' DELAY 5000 PRIORITY 2 ID welcome:ann RETRIES 5
QPOP  mail COUNT 10 VISIBILITY 30000 BLOCK 0        → [id, body, attempt] for each
QACK  mail welcome:ann
QNACK mail welcome:ann DELAY 60000
```

- **At least once.** A job that is neither acknowledged nor given back within `VISIBILITY` milliseconds goes back in line. `QEXTEND` asks for more time.
- **Once per id.** While a job with the same `ID` waits or runs, pushing it again returns nil.
- **Delayed and prioritised.** Higher priorities first; in order within one.
- **A dead end that isn't.** Out of `RETRIES`, a job joins the dead ones. `QLIST mail DEAD` shows them, `QRETRY mail ALL` gives them another go.
- `QINFO mail` counts what is ready, delayed, active, dead and done.

Several workers can `QPOP ... BLOCK` on the same queue. They are served in the order in which they asked.

## Locks that are safe to use

```
LOCK deploy alice 30000 WAIT 5000    → 1798337152793000, or nil
RENEW deploy alice 30000
LOCKINFO deploy                      → owner, token, and the milliseconds left
UNLOCK deploy alice
```

`LOCK` returns a **fencing token**, a number that grows with every grant. Send it along with whatever the lock protects, and have that refuse smaller numbers than it has seen: then a holder that was paused for longer than its lock lasted cannot do harm. Only the owner can renew or unlock.

## Rate limits

```
THROTTLE api:ann 100 60000    → [1, 99, -1, 600]
```

100 per minute, spread smoothly (GCRA) so that nobody can use up two minutes' worth around the full minute. The reply says whether it is allowed, how many are left, after how many milliseconds to try again, and when the limit is back to full. `COST n` charges more than one.

## Caches that don't stampede

A popular key runs out, and a thousand requests recompute it at once. With `FETCH`, one does:

```
FETCH report LEASE 5000 EARLY 10000
→ ["hit",     value, nil]      here it is
→ ["miss",    nil,   token]    you compute it, then: FILL report token value 60000
→ ["refresh", value, token]    the same, but there is still an old value to use
```

Everybody else who asks during a `miss` waits for the new value. If whoever has the lease does not deliver in time, the next one in line gets it. With `EARLY`, one caller is told to `refresh` a little before the value runs out, while the others still get the old one: then nobody ever waits. `NOWAIT` answers `wait` rather than waiting.

## Change it only if nobody else has

```
SET key new IFEQ old
DELIFEQ key old
```

Both as in Valkey. For anything larger there are `WATCH`, `MULTI` and `EXEC`, and scripts.
