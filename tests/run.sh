#!/bin/bash
# Runs every test there is, or those named.
#
#   tests/run.sh path/to/bloodkv [unit] [behave] [tables] [embed] [crash] [fuzz] [valkey] [valkey-tls] [sentinel] [cluster] [clients] [packages]
#
# Needs python3; what else a part needs, it leaves out with a word when it is missing.
#   unit     the tests inside the packages, with the Blood toolchain
#   behave   the server as its users see it: network, HTTP, MCP, JSON, vectors, durability, command line
#   tables   files, and SQL, compared with DuckDB, SQLite, pyarrow, openpyxl, xlrd, xlwt and LibreOffice, as far as they are there
#            (PYTHONPATH says where). SQLTESTS=path/to/duckdb/test/sql runs the tests of DuckDB that have to pass, too
#   embed    the C library from C and Python, and the WebAssembly module
#   crash    SIGKILL while clients write, then: is everything there that was acknowledged? The same with replicas
#   fuzz     random commands sent to us and to a real Redis or Valkey, every reply compared (REFERENCE=path), a
#            replica that has to end up with the same data, and moving over from that server while it is written to.
#            Several clients at once, too: waiting, listening, with copies of their own. SEED=... for other dice
#            MODULES="path/to/redis-server path/to/redisbloom.so path/to/redistimeseries.so path/to/rejson.so", all of
#            Redis 8, compares filters, estimates, time series, JSON and vectors, too
#            SEARCH="path/to/redis-server path/to/redisearch.so path/to/rejson.so", all of Redis 8, compares search, words with vectors, and suggestions
#   valkey   the test suite of Valkey 8.0.6; valkey-tls: the same, with every connection encrypted
#   sentinel the tests that Valkey has for its Sentinel, plain and encrypted
#   cluster  slots that move and servers that die while clients write, also with real Valkeys in the same cluster, random
#            commands sent to a cluster of ours and one of theirs (both need REFERENCE to be a Valkey 8 or newer), and the
#            tests that Valkey has for its cluster
#   clients  client libraries in eight languages, and a shell
#   packages npm, pip, .deb, .rpm, Homebrew and the install script: made, installed and tried
set -u
cd "$(dirname "$0")/.." || exit 2
bin=$(realpath "$1") || exit 2; shift
parts=("$@"); [ ${#parts[@]} -gt 0 ] || parts=(unit behave tables embed crash fuzz valkey valkey-tls sentinel cluster clients packages)
out=build/tests; mkdir -p "$out"
bad=()
say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
file() { # name, command...: run it, show the last line, or everything when it fails
  local log="$out/$1.txt"; shift
  if "$@" > "$log" 2>&1; then tail -1 "$log"; else cat "$log"; return 1; fi
}
export -f file; export out

unit() {
  export PATH="$HOME/.blood/bin:$PATH"
  command -v blood > /dev/null || { echo "left out: no Blood toolchain"; return; }
  # what SQL in the dashboard is made of: not in the repository, and the server does not compile without it
  [ -f server/page.blood ] || python3 tools/gen_web.py --without
  local r=0; for p in engine store lua sentinel cluster tables sql desk live pocket server; do printf '%-7s' $p; file "unit-$p" blood test $p || r=1; done; return $r
}
behave() { ls tests/behave/*.py | grep -v rig.py | xargs -P 3 -I{} bash -c 'file "$(basename {} .py)" python3 {} "$1"' _ "$bin"; }
tables() {
  export PATH="$HOME/.blood/bin:$PATH"
  command -v blood > /dev/null || { echo "left out: no Blood toolchain"; return; }
  make -s build/desk || return 1
  local r=0
  printf '%s\n' text duck duckedit lite parquet sheets parse calls sql sqltraps sqlspill | xargs -P 3 -I{} bash -c 'file "tables-{}" python3 tests/tables/{}.py build/desk' || r=1
  file "tables-joins" python3 tests/tables/joins.py "$bin" || r=1
  if [ -d "${SQLTESTS:-}" ] && [ -f tests/tables/green.txt ]; then xargs python3 tests/tables/sqltest.py build/desk "$SQLTESTS" < tests/tables/green.txt > "$out/tables-sqltest.txt" 2>&1 || r=1; tail -1 "$out/tables-sqltest.txt"
  else echo "left out: the tests of DuckDB, SQLTESTS says where they are"; fi
  return $r
}
embed() { tests/embed/run.sh "$bin"; }
crash() {
  local r=0
  file crash python3 tests/crash.py "$bin" "${ROUNDS:-6}" "$(port)" || r=1
  file failover python3 tests/failover.py "$bin" "${FAILOVER_SECONDS:-30}" || r=1
  export BLOODKV_ENCRYPTION_KEY; BLOODKV_ENCRYPTION_KEY=$(python3 -c 'import os; print(os.urandom(32).hex())')
  if "$bin" check "$(mktemp -d)" 2>&1 | grep -q "the static one"; then echo "encrypted: left out, the static build cannot"
  else
    echo "encrypted, server b of the second one not:"
    file crash-encrypted python3 tests/crash.py "$bin" "${ROUNDS:-6}" "$(port)" || r=1
    file failover-encrypted env MORE_b="--encryption no" python3 tests/failover.py "$bin" "${FAILOVER_SECONDS:-30}" || r=1
  fi
  unset BLOODKV_ENCRYPTION_KEY
  return $r
}
fuzz() {
  local ref=${REFERENCE:-$(command -v valkey-server || command -v redis-server)} a b c r
  [ -n "$ref" ] || { echo "left out: neither valkey-server nor redis-server found"; return; }
  a=$(port); b=$(port); c=$(port)
  "$bin" --port "$a" --dir "$(mktemp -d)" --enable-debug-command yes > "$out/fuzz-ours.txt" 2>&1 & local ours=$!
  "$bin" --port "$c" --dir "$(mktemp -d)" --enable-debug-command yes --appendonly no --replicaof 127.0.0.1 "$a" > "$out/fuzz-replica.txt" 2>&1 & local replica=$!
  "$ref" --port "$b" --save '' > "$out/fuzz-theirs.txt" 2>&1 & local theirs=$!
  sleep 1
  "$ref" --version | cut -c1-60
  local loose=(); "$ref" --version | grep -q 'v=7' && loose=(--loose) # older ones differ in a few known replies
  echo strings bits lists hashes sets zsets generic streams geo hll small scripts acl lua | tr ' ' '\n' | nl -v0 | xargs -P 4 -L 1 bash -c \
    'f=$2; printf "%-8s %s\n" $f "$(file "fuzz-$f" python3 tests/fuzz.py '"$a $b"' --seconds '"${SECONDS_EACH:-10}"' --workers 1 --db $1 --only $f '"${loose[*]:-} ${SEED:+--seed $SEED}"')"; grep -q " 0 kinds" "$out/fuzz-$f.txt"' _
  r=$?
  # The same families once more, one at a time, with somebody who listens to every change.
  if [ ${#loose[@]} -eq 0 ]; then
    for f in strings bits lists hashes sets zsets generic streams geo hll small; do
      printf '%-8s told: ' $f; file "told-$f" python3 tests/fuzz.py "$a" "$b" --seconds "$((${SECONDS_EACH:-10} / 2))" --told --db 11 --only $f ${SEED:+--seed $SEED} || r=1
      grep -q " 0 kinds" "$out/told-$f.txt" || r=1
    done
    file crowd python3 tests/crowd.py "$bin" "$ref" "${CROWD_SECONDS:-20}" ${SEED:-} || r=1
  else echo "events and crowds left out: they need Valkey 8 or Redis 8"; fi
  if [ -n "${MODULES:-}" ]; then
    local mods d x; read -r -a mods <<< "$MODULES"; d=$(port)
    local more=(--enable-debug-command local); for x in "${mods[@]:1}"; do more+=(--loadmodule "$x"); done
    "${mods[0]}" --port "$d" --save '' "${more[@]}" > "$out/fuzz-modules.txt" 2>&1 & local others=$!
    sleep 1
    for f in filters sketches digests vectors json patterns series; do
      # The module for time series knows its keys by their names only, and works in the first database.
      local how=(--workers 2 --db 12); [ $f = series ] && how=(--workers 1)
      printf '%-8s ' $f; file "fuzz-$f" python3 tests/fuzz.py "$a" "$d" --seconds "${SECONDS_EACH:-10}" "${how[@]}" --only $f ${SEED:+--seed $SEED} || r=1
      grep -q " 0 kinds\|^left out" "$out/fuzz-$f.txt" || r=1
    done
    kill $others; wait $others 2> /dev/null
    file moving-modules python3 tests/moving.py "$bin" "${mods[0]}" "${MOVING_SECONDS:-20}" "${SEED:-$RANDOM}" -- "${more[@]}" || r=1
  else echo "filters, sketches, digests, vectors, JSON and series left out: MODULES does not say where a Redis 8 with these modules is"; fi
  if [ -n "${SEARCH:-}" ]; then
    # With a server of its own on both sides: an index is only in database 0.
    local search d e; read -r -a search <<< "$SEARCH"; d=$(port); e=$(port)
    # Few shards: with one of the 64 for every document a mistake in choosing the best few of a shard went unseen.
    "$bin" --port "$e" --dir "$(mktemp -d)" --shards 2 --enable-debug-command yes --appendonly no > "$out/fuzz-search-ours.txt" 2>&1 & local mine=$!
    "${search[0]}" --port "$d" --save '' --enable-debug-command local --loadmodule "${search[2]}" --loadmodule "${search[1]}" > "$out/fuzz-search-theirs.txt" 2>&1 & local searched=$!
    sleep 2
    printf '%-8s ' search; file fuzz-search python3 tests/fuzz.py "$e" "$d" --seconds "$(( ${SECONDS_EACH:-10} * 3 ))" --workers 1 --db 0 --only search || r=1
    grep -q " 0 kinds" "$out/fuzz-search.txt" || r=1
    printf '%-8s ' suggest; file fuzz-suggest python3 tests/fuzz.py "$e" "$d" --seconds "${SECONDS_EACH:-10}" --workers 1 --db 0 --only suggest || r=1
    grep -q " 0 kinds" "$out/fuzz-suggest.txt" || r=1
    printf '%-8s ' hybrid; file fuzz-hybrid python3 tests/fuzz.py "$e" "$d" --seconds "$(( ${SECONDS_EACH:-10} * 2 ))" --workers 1 --db 0 --only hybrid || r=1
    grep -q " 0 kinds" "$out/fuzz-hybrid.txt" || r=1
    kill $searched $mine; wait $searched $mine 2> /dev/null
    file moving-suggest python3 tests/moving.py "$bin" "${search[0]}" "${MOVING_SECONDS:-20}" "${SEED:-$RANDOM}" -- --enable-debug-command local --loadmodule "${search[2]}" --loadmodule "${search[1]}" || r=1
  else echo "search left out: SEARCH does not say where a Redis 8 with that module is"; fi
  file fuzz-same python3 tests/same.py "$a" "$c" || r=1
  kill $ours $theirs $replica; wait $ours $theirs $replica 2> /dev/null
  file moving python3 tests/moving.py "$bin" "$ref" "${MOVING_SECONDS:-20}" ${SEED:-} || r=1
  return $r
}
valkey() { tests/valkey/run.sh "$bin"; }
valkey-tls() {
  echo "package require tls" | tclsh > /dev/null 2>&1 || { echo "left out: no tcl-tls"; return; }
  TLS=1 tests/valkey/run.sh "$bin"
}
cluster() {
  local ref=${REFERENCE:-$(command -v valkey-server)} s=${SEED:-$RANDOM} r=0
  file cluster python3 tests/cluster.py "$bin" "${CLUSTER_SECONDS:-40}" "$s" || r=1
  if [ -n "$ref" ] && "$ref" --version | grep -q '^Valkey'; then
    printf 'together with theirs: '; file cluster-mixed python3 tests/cluster.py "$bin" "${CLUSTER_SECONDS:-40}" "$s" "$ref" || r=1
    file slots python3 tests/slots.py "$bin" "$ref" "${CLUSTER_SECONDS:-40}" "$s" || r=1
  else echo "a mixed cluster, and one of theirs to compare with: left out, there is no valkey-server"; fi
  if command -v tclsh > /dev/null; then tests/valkey/cluster.sh "$bin" || r=1; else echo "the tests of Valkey: left out, no tclsh"; fi
  return $r
}
sentinel() {
  command -v tclsh > /dev/null || { echo "left out: no tclsh"; return; }
  tests/valkey/sentinel.sh "$bin" || return 1
  echo "package require tls" | tclsh > /dev/null 2>&1 || { echo "encrypted: left out, no tcl-tls"; return; }
  echo "encrypted:"; TLS=1 tests/valkey/sentinel.sh "$bin"
}
clients() { tests/clients/run.sh "$bin"; }
packages() { make -s lib wasm && tests/packages.sh "$bin"; }

for p in "${parts[@]}"; do say "$p"; "$p" || bad+=("$p"); done
say "$([ ${#bad[@]} -eq 0 ] && echo "all of it passed: ${parts[*]}" || echo "FAILED: ${bad[*]}")"
[ ${#bad[@]} -eq 0 ]
