#!/bin/bash
# Runs the tests that Valkey has for its cluster mode: up to twenty servers, all of them BloodKV.
#
#   tests/valkey/cluster.sh path/to/bloodkv [unit ...]     e.g. failover; without units: all of them
#
# VALKEY_SRC may point to an existing, built source tree of Valkey, 8.0.6 or 9.1.0: that says whose tests these are.
# With TLS=1 everything is encrypted. WORK, JOBS, LIMIT, BASEPORT and ARGS are the same as for run.sh. What is
# left out, and why, is in cluster_skip.txt.
set -u
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "$1"); shift
work=${WORK:-$here/../../build/valkey}
mkdir -p "$work/out"
work=$(realpath "$work")
[ ${#work} -le 60 ] || { echo "the path $work is too long for sockets; set WORK to a shorter one"; exit 2; }
src=${VALKEY_SRC:-$work/source}
if [ ! -x "$src/src/valkey-cli" ]; then
  [ -d "$src" ] || git clone -q --depth 1 --branch 8.0.6 https://github.com/valkey-io/valkey "$src" || exit 2
  make -C "$src/src" -j"$(nproc)" valkey-cli valkey-benchmark > "$work/out/build.txt" 2>&1 || { tail "$work/out/build.txt"; exit 2; }
fi
version=$(sed -n 's/^#define VALKEY_VERSION "\(.*\)"/\1/p' "$src/src/version.h")
# A line may begin with the version that it is about.
sed -n "s/^${version}: //; /^#\|^\$\|^[0-9.]*: /!p" "$here/cluster_skip.txt" > "$work/cluster_skip.all"
grep -v '^unit ' "$work/cluster_skip.all" > "$work/cluster_skip.txt"
units=("$@"); [ ${#units[@]} -gt 0 ] || mapfile -t units < <(cd "$src/tests/unit/cluster" && ls *.tcl | sed 's/\.tcl$//' | grep -vxFf <(sed -n 's/^unit //p' "$work/cluster_skip.all"))
tags="-debugger -large-memory -tls"
if [ -n "${TLS:-}" ]; then
  echo 'package require tls' | tclsh || { echo "TLS=1 needs the package tcl-tls"; exit 2; }
  [ -f "$work/certs/tests/tls/valkey.crt" ] || { mkdir -p "$work/certs"; (cd "$work/certs" && bash "$src/utils/gen-test-certs.sh" > "$work/out/certs.txt" 2>&1) || { cat "$work/out/certs.txt"; exit 2; }; }
  tags="-debugger -large-memory"
fi
# Theirs do not look whether there is IPv6 before they use it.
python3 -c 'import socket; socket.create_server(("::1", 0), family=socket.AF_INET6)' 2> /dev/null || tags="$tags -ipv6"

one() { # number, unit
  local d="$work/slots$1" out="$work/out/cluster_${version}_$2.txt"
  rm -rf "$d"; mkdir -p "$d/src"
  cp -r "$src/tests" "$d/"; cp "$src/runtest" "$d/"
  [ -z "${TLS:-}" ] || { mkdir -p "$d/tests/tls"; cp "$work"/certs/tests/tls/* "$d/tests/tls/"; }
  ln -sf "$bin" "$d/src/valkey-server"; ln -sf "$src/src/valkey-cli" "$src/src/valkey-benchmark" "$d/src/"
  local from=$SECONDS
  (cd "$d" && timeout "${LIMIT:-900}" ./runtest --single "unit/cluster/$2" --clients 1 --baseport $((${BASEPORT:-12000} + $1 * 200)) --portcount 190 \
    --tags "$tags" ${TLS:+--tls} --ignore-encoding --skipfile "$work/cluster_skip.txt" ${ARGS:-} > "$out" 2>&1 < /dev/null)
  local code=$?
  printf '%-32s %4s passed %3s failed  %3ss  %s\n' "$2" "$(grep -ac '^\[ok\]' "$out")" "$(grep -ac '^\[err\]' "$out")" $((SECONDS - from)) \
    "$([ $code = 0 ] && echo ok || grep -a 'exception\|TIMEOUT\|Can.t start' "$out" | head -1 | cut -c1-160)"
  if [ $code = 0 ]; then rm -rf "$d"; else grep -a -A4 '^\[err\]\|^\[exception\]\|^\[TIMEOUT\]' "$out" | cut -c1-400 | head -60 | sed 's/^/    /'; fi
  return $code
}
export -f one; export bin work src tags version here; export TLS=${TLS:-}
i=0; for u in "${units[@]}"; do echo "$i $u"; i=$((i + 1)); done | xargs -P "${JOBS:-2}" -L 1 bash -c 'one "$0" "$1"' || { echo "some units failed"; exit 1; }
