#!/bin/bash
# Runs the test suite of Valkey 8.0.6 against BloodKV. The suite starts our binary in place of its own server.
#
#   tests/valkey/run.sh path/to/bloodkv [unit ...]     e.g. unit/type/zset; without units: all of units.txt
#
# VALKEY_SRC may point to an existing, built Valkey source tree. JOBS sets how many units run at once,
# LIMIT the seconds a unit may take. What is skipped, and why, is in skip.txt.
set -u
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "$1"); shift
work=${WORK:-$here/../../build/valkey}
mkdir -p "$work/out"
work=$(realpath "$work")
# The suite puts Unix sockets about 45 characters further down, and their paths may have 107.
[ ${#work} -le 60 ] || { echo "the path $work is too long for sockets; set WORK to a shorter one"; exit 2; }
src=${VALKEY_SRC:-$work/source}
if [ ! -x "$src/src/valkey-cli" ]; then
  [ -d "$src" ] || git clone -q --depth 1 --branch 8.0.6 https://github.com/valkey-io/valkey "$src" || exit 2
  make -C "$src/src" -j"$(nproc)" valkey-cli valkey-benchmark > "$work/out/build.txt" 2>&1 || { tail "$work/out/build.txt"; exit 2; }
fi
units=("$@"); [ ${#units[@]} -gt 0 ] || mapfile -t units < <(grep -v '^#\|^$' "$here/units.txt")
grep -v '^#\|^$' "$here/skip.txt" > "$work/skip.txt"
base=${BASEPORT:-21111}

one() { # number, unit
  local d="$work/run$1" out; out="$work/out/$(echo "$2" | tr / _).txt"
  mkdir -p "$d/src"
  [ -d "$d/tests" ] || { cp -r "$src/tests" "$d/"; cp "$src/runtest" "$d/"; }
  # A few blocks set up a replica without the tag that says so.
  sed -i -E '/start_server \{tags \{"external:skip"\}\} \{/{N;/set (master|primary)/s/"external:skip"/"repl external:skip"/}' "$d"/tests/unit/type/stream-cgroups.tcl
  # No MIGRATE, and no step by step debugger for scripts: leave out just those lines and blocks.
  sed -i '/ACL DRYRUN command-test MIGRATE/d' "$d"/tests/unit/acl-v2.tcl
  sed -i '/script_compatibility_api == "redis"} {/{n;s/scripting external:skip/scripting repl external:skip/}; s/scripting needs:debug external:skip/scripting repl external:skip/' "$d"/tests/unit/scripting.tcl
  ln -sf "$bin" "$d/src/valkey-server"; ln -sf "$src/src/valkey-cli" "$src/src/valkey-benchmark" "$d/src/"
  # What this unit expects of the memory in use holds only where clients that left are gone before the next command.
  [ "$2" != unit/maxmemory ] || grep -q '^threads 1' "$d/tests/assets/default.conf" || echo "threads 1" >> "$d/tests/assets/default.conf"
  local from=$SECONDS
  (cd "$d" && timeout "${LIMIT:-600}" ./runtest --single "$2" --clients 1 --baseport $((base + $1 * 200)) --portcount 150 \
    --tags "-needs:repl -repl -cluster -large-memory -tls" --ignore-encoding --skipfile "$work/skip.txt" ${ARGS:-} > "$out" 2>&1)
  local code=$?
  printf '%-28s %4s passed %3s failed  %3ss  %s\n' "$2" "$(grep -ac '^\[ok\]' "$out")" "$(grep -ac '^\[err\]' "$out")" $((SECONDS - from)) \
    "$([ $code = 0 ] && echo ok || grep -a 'exception\|TIMEOUT\|Can.t start' "$out" | head -1 | cut -c1-160)"
  [ $code = 0 ] || grep -a -A4 '^\[err\]\|^\[exception\]\|^\[TIMEOUT\]' "$out" | cut -c1-400 | head -60 | sed 's/^/    /'
  return $code
}
export -f one; export bin work src base
i=0; for u in "${units[@]}"; do echo "$i $u"; i=$((i + 1)); done | xargs -P "${JOBS:-4}" -L 1 bash -c 'one "$0" "$1"' || { echo "some units failed"; exit 1; }
