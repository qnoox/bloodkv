# Contributing

You need the [Blood toolchain](https://github.com/anomalyco/blood#get-started) (`workspace.blood` pins the version, `blood` fetches it), and Python 3 for the tests.

```sh
make                                   # build/bloodkv
blood test engine                      # fast: the tests inside a package
tests/run.sh build/bloodkv behave      # the server from outside
tests/run.sh build/bloodkv             # everything; whatever needs a tool you do not have is left out
```

[docs/internals.md](docs/internals.md) explains how it fits together.

## What a change needs

- **A test that fails without it.** For a command that Redis has too, the best test is usually a line in `tests/fuzz.py`: it compares with the real thing.
- **All tests pass.** That includes Valkey's suite for whatever you touched: `tests/valkey/run.sh build/bloodkv unit/type/zset`. With `TLS=1` in front, every connection is encrypted.
- **Numbers for claims about speed**, from `tools/compare.py` or `bloodkv bench`, before and after.
- **No new dependencies.**

## Adding a command

1. A line in `tools/gen_table.py` (arity, flags, keys, group, scope) and one in `tools/words.txt` (syntax and a sentence). Then run `python3 tools/gen_table.py && python3 tools/gen_docs.py`.
2. The command itself, next to its relatives in `engine/`. If running it twice would give a different result, log its effect rather than the command itself: look for `fx_begin`.
3. If Redis has a command for it, use its name, its arguments and its replies, errors included.

## Style

Look around and do the same. Short names, few comments, and those say why. Text for users is plain: what happened, and what they can do.
