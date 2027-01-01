# Help wanted

BloodKV is young, and there is far more to do than one pair of hands can. Every bit helps, and much of it needs no code and no knowledge of Blood.

## Pick something

| You have | You could |
|---|---|
| **Ten minutes** | Run it with a program of yours, and [say how it went](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml). Give the [issues](https://github.com/qnoox/bloodkv/issues) you care about a thumbs-up: that decides what comes next |
| **A page that confused you** | Fix the sentence. The pencil on GitHub is enough |
| **A machine I do not have** | Many cores: [measure it](https://github.com/qnoox/bloodkv/issues/14). Windows: [run it there](docs/install.md#windows), and `tests/windows.sh`. A Raspberry Pi, a NAS, a BSD: [how did it go](https://github.com/qnoox/bloodkv/issues/new?template=tried.yml)? |
| **A favourite language** | An [example](examples) in it. A client library that [`tests/clients`](tests/clients) does not have yet. A binding on top of the [C library](docs/embedding.md): five functions, and the [one for Python](examples/embed/bloodkv.py) shows how |
| **An evening** | [Good first issues](https://github.com/qnoox/bloodkv/issues?q=is%3Aopen+label%3A%22good+first+issue%22), or a command of Redis that you miss: [what is not there yet](docs/compatibility.md) |
| **A weekend** | [Scripts that calculate faster](https://github.com/qnoox/bloodkv/issues/74), or one of the others that [ask for help](https://github.com/qnoox/bloodkv/issues?q=is%3Aopen+label%3A%22help+wanted%22) |
| **Experience with databases** | Try to make it lose data. Read [how it works](docs/internals.md) and tell me what is wrong with it. |

Say in the issue that you are at it, so that nobody does the same. Something half finished is welcome: open it as a draft, and write where you are stuck.

## Your first change, in ten minutes

You need [what it takes to build](README.md#start): the Blood toolchain (`workspace.blood` pins the version, `blood` fetches it), Clang, `lld`, `make` and Python 3. You do not need to know Blood: if you have written Rust, Go or Swift, you can read it.

Let us add a command that says what a key holds, but louder. In `tools/gen_table.py`, after the line `strlen`, its arguments and what it does to keys:

```
shout 2 r 1 1 1 string o
```

In `tools/words.txt`, what people read in `COMMAND DOCS`, in the console and in the documentation:

```
shout | key | Returns a string value in capital letters.
```

Then run `python3 tools/gen_table.py && python3 tools/gen_docs.py`. In `engine/db.blood`, next to `.Strlen`, who does it:

```rust
        .Shout => cmd_shout(mut s, mut c, a, mut o)?
```

In `engine/strings.blood`, the command itself:

```rust
fn cmd_shout(mut s: Shard, mut c: Call, a: Args, mut o: Out) fails { Bad } {
    match s.look(mut c, key_at(c.h, a, 1), .Str)? {
        .Some(i) => { let v = own(s.ks[c.db].ents[i].val()); for j in 0..v.len() { if v[j] >= 'a' && v[j] <= 'z' { v[j] -= 32 } }; o.bulk(v) }
        .None => o.nil()
    }
}
```

And a test at the end of `engine/db_tests.blood`:

```rust
test "shouting" {
    let r = Rig.new(1)
    r.is("SET k hello", "+OK")
    r.is("SHOUT k", "$$5|HELLO")
    Db.close(move r.db)
}
```

`blood test engine -k shouting` takes a few seconds. `make && build/bloodkv`, and it works with every client, over HTTP, in scripts, in the past (`ASOF -1m SHOUT k`) and in the dashboard. That is all there is to a command.

## Building and testing

```sh
make                                   # build/bloodkv; do this once before the tests, they need a file it makes
blood test engine                      # fast: the tests inside a package
tests/run.sh build/bloodkv behave      # the server from outside
tests/run.sh build/bloodkv             # everything; whatever needs a tool you do not have is left out
tests/long.sh build/bloodkv 60         # an hour of random tests, with new seeds that it prints
```

On a Mac, connections use up its ports faster than it gives them back. Until the next restart, this helps: `sudo sysctl -w net.inet.ip.portrange.first=32768 net.inet.ip.portrange.hifirst=32768 net.inet.tcp.msl=1000`.

You cannot break much without noticing: the tests kill servers, fill disks, compare every reply with Valkey, and run Valkey's own suite.

| If you change | look in | and run |
|---|---|---|
| a command or data type | `engine/` | `blood test engine`, `tests/run.sh build/bloodkv fuzz` |
| files, recovery, history | `store/` | `blood test store`, `tests/run.sh build/bloodkv crash` |
| connections, HTTP, settings | `server/` | `blood test server`, `tests/run.sh build/bloodkv behave` |
| scripts | `lua/` | `blood test lua` |
| takeover | `sentinel/` | `blood test sentinel`, `tests/run.sh build/bloodkv sentinel` |
| clusters | `cluster/` | `blood test cluster`, `tests/run.sh build/bloodkv cluster` |
| SQL and files | `sql/`, `tables/`, `desk/` | `blood test sql`, `tests/run.sh build/bloodkv tables` |
| the dashboard | `web/` | `make` puts it into the binary |
| packages, `install.sh` | `tools/pack.py`, `packages/` | `tests/run.sh build/bloodkv packages` |

[docs/internals.md](docs/internals.md) explains how it fits together.

## What a change needs

- **A test that fails without it.** For a command that Redis has too, the best test is usually a line in `tests/fuzz.py`: it compares with the real thing. If several clients see it happen, `tests/crowd.py` does the same with five of them.
- **All tests pass.** That includes Valkey's suite for whatever you touched: `tests/valkey/run.sh build/bloodkv unit/type/zset`. With `TLS=1` in front, every connection is encrypted.
- **Numbers for claims about speed**, from `tools/compare.py` or `bloodkv bench`, before and after.
- **No new dependencies.**

For a command:

- If Redis has one for it, use its name, its arguments and its replies, errors included.
- If running it twice would give a different result, log its effect rather than the command itself: look for `fx_begin`.

## Style

Look around and do the same. Short names, few comments, and those say why. Text for users is plain: what happened, and what they can do.

## Making a release

1. Write the new number into `server/state.blood`, and as a heading over what is new into `CHANGELOG.md`.
2. When that comes to `main`, [`release.yml`](.github/workflows/release.yml) starts by itself, because the number is not out yet. It builds and tests for Linux and macOS, and tries the packages. If something fails on the way, there is no release, and nothing to clean up. *Actions → release → Run workflow* starts it by hand, for instance when the last commit said `[skip ci]`: GitHub starts nothing then.
3. When all of it is there, it stops and waits for a yes: *Review deployments → release → Approve and deploy*. Until then nothing has gone out, and what was built can be downloaded from the page of the run. Look first whether the [tests](https://github.com/qnoox/bloodkv/actions/workflows/ci.yml) of the same commit are green, too.
4. Then it makes the release: the tag, archives, `.deb`, `.rpm`, wheels, the npm package, the sums. It pushes the container image, brings the Homebrew formula and the links in `docs/install.md` up to date, gives the wheels to PyPI, and puts the same version on the [page that runs without a server](https://qnoox.github.io/bloodkv/).
5. npm gets the package too, but keeps it back until somebody lets it out: on npmjs.com, in the settings of the account, *Staged Packages → Approve*.

The yes in step 3 needs to be set up once: *Settings → Environments → release → Required reviewers*. Without it, the workflow goes on by itself.

PyPI and npm have to know once that this repository may publish there. No password is kept anywhere; GitHub vouches for the workflow.

- **PyPI**: *Your account → Publishing → Add a new pending publisher*: project `bloodkv`, this repository, workflow `release.yml`, environment `pypi`. Then set the variable `PYPI` to `yes` here (Settings → Secrets and variables → Actions → Variables).
- **npm**: *Settings* of the package *→ Trusted publishing*: this repository, workflow `release.yml`, environment `npm`. `npm publish` stays unticked, so that the workflow can only stage. Then set the variable `NPM` to `yes`. npm forgets this again if nothing is published within two days.

## Something else

Questions are welcome as [issues](https://github.com/qnoox/bloodkv/issues), "how do I" included: if you had to ask, the documentation is missing something. Weaknesses that could harm people go [here](SECURITY.md) instead.
