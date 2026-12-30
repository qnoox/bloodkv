#!/bin/bash
# Runs the test suite of Valkey 8.0.6 against BloodKV. The suite starts our binary in place of its own server.
#
#   tests/valkey/run.sh path/to/bloodkv [unit ...]     e.g. unit/type/zset; without units: all of units.txt
#
# With TLS=1 every connection is encrypted; that needs the tcl-tls package and openssl.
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
tags="-debugger -cluster -large-memory -tls"
if [ -n "${TLS:-}" ]; then
  echo 'package require tls' | tclsh || { echo "TLS=1 needs the package tcl-tls"; exit 2; }
  [ -f "$work/certs/tests/tls/valkey.crt" ] || { mkdir -p "$work/certs"; (cd "$work/certs" && bash "$src/utils/gen-test-certs.sh" > "$work/out/certs.txt" 2>&1) || { cat "$work/out/certs.txt"; exit 2; }; }
  tags="-debugger -cluster -large-memory"
fi

one() { # number, unit
  local d="$work/run$1" out; out="$work/out/$(echo "$2" | tr / _).txt"
  mkdir -p "$d/src"
  [ -d "$d/tests" ] || { cp -r "$src/tests" "$d/"; cp "$src/runtest" "$d/"; }
  [ -z "${TLS:-}" ] || { mkdir -p "$d/tests/tls"; cp "$work"/certs/tests/tls/* "$d/tests/tls/"; }
  # The second way Valkey has to send a copy, and a line in its log. Ours is on the other output.
  sed -i '/dual-channel-replication-enabled/d; /Unable to AUTH to PRIMARY/d' "$d"/tests/unit/auth.tcl
  # No step by step debugger for scripts: leave out just those lines and blocks.
  sed -i '/script_compatibility_api == "redis"} {/{n;s/scripting external:skip/scripting debugger external:skip/}; s/scripting needs:debug external:skip/scripting debugger external:skip/' "$d"/tests/unit/scripting.tcl
  # WAITAOF does not wait for the files here, it has them written: let it wait for a replica that never comes as well.
  sed -i '/WAITAOF local wait and then stop aof/,/^        }/s/waitaof 1 0 0/waitaof 1 1 0/' "$d"/tests/unit/wait.tcl
  # A replica clears away keys by itself once their time is up and everything from before has come: turn that off there, too.
  sed -i "/PFCOUNT doesn't use expired key/,/^        }/s/^ *r debug set-active-expire \\([01]\\)\$/&; r -1 debug set-active-expire \\1/" "$d"/tests/integration/replication-3.tcl
  # A snapshot of one key is done before a client has come back, and a setting that slows it down does nothing here: have more.
  sed -i '/CLIENT KILL close the client connection during bgsave/,/r bgsave/s/r config set rdb-key-save-delay 10000000/r eval {for i = 1, 500000 do redis.call("set", i, string.rep("x", 100)) end} 0/' "$d"/tests/unit/introspection.tcl
  # A copy is loaded within milliseconds here, which this one does not expect: wait until that is done.
  sed -i '/assert_error {EXECABORT Transaction discarded because of: READONLY \*} {$rr exec}/i wait_for_condition 50 100 {[string match {*master_link_status:up*} [r info replication]]} else {fail "no link"}' "$d"/tests/unit/scripting.tcl
  # What a replica needs to be allowed here is FOLLOW. When it refuses to take over, none of the others is sent away,
  # so nobody has to come back, and the line about it goes to the other output.
  sed -i 's/acl setuser default \([-+]\)psync/acl setuser default \1follow/; /Failover target rejected psync request/d
    /failover aborts if target rejects sync request/,$s/- $initial_psyncs\] 2/- $initial_psyncs] 0/' "$d"/tests/integration/failover.tcl
  # XINFO STREAM tells more since Redis 8.6, and as in Redis 8 the lag of a group is not more than what is left to read
  # after a stream lost its beginning.
  sed -i '/XINFO FULL output/,/^    }/s/llength $reply\] 18/llength $reply] 30/
    /r XTRIM x MINID = 7-0/,/groups\] 1\]/s/lag\] 2/lag] 1/; /r XADD x MINID = 7-0 8-0/,/groups\] 1\]/s/lag\] 3/lag] 2/' "$d"/tests/unit/type/stream-cgroups.tcl
  # The score of Linux's OOM killer is no business of ours. The rest of this test is.
  sed -i '/CONFIG SET rollback on apply error/,/^    }/s/set oom_adj_avail .*/set oom_adj_avail 0/' "$d"/tests/unit/introspection.tcl
  # At the LIMIT, and not after so many seconds without news, the suite stops by itself and says in which test it is.
  # Before it kills the servers, look at what they are doing.
  sed -i '/^    set ::last_progress/d; s/^ *show_clients_state$/&; catch {exec bash $::env(here)\/stuck.sh [pwd]} x; puts $x/' "$d"/tests/test_helper.tcl
  ln -sf "$bin" "$d/src/valkey-server"; ln -sf "$src/src/valkey-cli" "$src/src/valkey-benchmark" "$d/src/"
  # What this unit expects of the memory in use holds only where clients that left are gone before the next command.
  [ "$2" != unit/maxmemory ] || grep -q '^threads 1' "$d/tests/assets/default.conf" || echo "threads 1" >> "$d/tests/assets/default.conf"
  local from=$SECONDS limit=${LIMIT:-600}
  (cd "$d" && timeout $((limit + 30)) ./runtest --timeout "$limit" --single "$2" --clients 1 --baseport $((base + $1 * 200)) --portcount 150 \
    --tags "$tags" ${TLS:+--tls} --ignore-encoding --skipfile "$work/skip.txt" ${ARGS:-} > "$out" 2>&1)
  local code=$?
  printf '%-28s %4s passed %3s failed  %3ss  %s\n' "$2" "$(grep -ac '^\[ok\]' "$out")" "$(grep -ac '^\[err\]' "$out")" $((SECONDS - from)) \
    "$([ $code = 0 ] && echo ok || grep -a 'exception\|TIMEOUT\|Can.t start' "$out" | head -1 | cut -c1-160)"
  [ $code = 0 ] || { grep -a -A4 '^\[err\]\|^\[exception\]' "$out" | head -60; grep -a -B30 -A200 '^\[TIMEOUT\]' "$out"; } | cut -c1-400 | sed 's/^/    /'
  return $code
}
export -f one; export bin work src base tags here; export TLS=${TLS:-}
i=0; for u in "${units[@]}"; do echo "$i $u"; i=$((i + 1)); done | xargs -P "${JOBS:-4}" -L 1 bash -c 'one "$0" "$1"' || { echo "some units failed"; exit 1; }
