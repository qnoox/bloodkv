#!/bin/bash
# Runs the tests that Valkey 8.0.6 has for its Sentinel: five Sentinels and five servers, all of them BloodKV.
#
#   tests/valkey/sentinel.sh path/to/bloodkv [unit ...]     e.g. 05-manual; without units: all of them
#
# SENTINEL=path has another program be the Sentinels, SERVER=path the servers. With TLS=1 everything is
# encrypted. VALKEY_SRC, WORK and JOBS are the same as for run.sh.
#
# Two tests need servers that do something BloodKV does not: move their files with CONFIG SET dir, and load
# slowly on request. These units run with Valkey's own servers, too, if VALKEY_SRC has been built (for TLS=1 with
# BUILD_TLS=yes).
set -u
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "$1"); shift
work=${WORK:-$here/../../build/valkey}
mkdir -p "$work/out"
work=$(realpath "$work")
src=${VALKEY_SRC:-$work/source}
[ -d "$src/tests/sentinel" ] || git clone -q --depth 1 --branch 8.0.6 https://github.com/valkey-io/valkey "$src" || exit 2
units=("$@"); [ ${#units[@]} -gt 0 ] || mapfile -t units < <(cd "$src/tests/sentinel/tests" && ls *.tcl | sed 's/\.tcl$//')
if [ -z "${SERVER:-}" ]; then
  all=() theirs=$src/src/valkey-server
  # Without a certificate it ends at once, either way.
  if [ ! -x "$theirs" ]; then theirs=; elif [ -n "${TLS:-}" ] && "$theirs" --port 0 --tls-port 1 2>&1 | grep -q 'Failed finding TLS'; then theirs=; fi
  for u in "${units[@]}"; do
    case $u in
      07-*) all+=("$u"); [ -z "$theirs" ] || all+=("$u@valkey") ;;
      12-*) if [ -n "$theirs" ]; then all+=("$u@valkey"); else echo "$u is left out: it needs $src/src/valkey-server${TLS:+, built with BUILD_TLS=yes}"; fi ;;
      *) all+=("$u") ;;
    esac
  done
  units=("${all[@]}")
fi
if [ -n "${TLS:-}" ]; then
  echo 'package require tls' | tclsh || { echo "TLS=1 needs the package tcl-tls"; exit 2; }
  [ -f "$work/certs/tests/tls/valkey.crt" ] || { mkdir -p "$work/certs"; (cd "$work/certs" && bash "$src/utils/gen-test-certs.sh" > "$work/out/certs.txt" 2>&1) || { cat "$work/out/certs.txt"; exit 2; }; }
fi

one() { # number, unit
  local d="$work/watch$1" out="$work/out/sentinel_$2.txt" unit=${2%@valkey} server=${SERVER:-$bin}
  [ "$unit" = "$2" ] || server="$src/src/valkey-server"
  rm -rf "$d"; mkdir -p "$d/src"
  cp -r "$src/tests" "$d/"; mkdir -p "$d/tests/sentinel/tmp"
  [ -z "${TLS:-}" ] || { mkdir -p "$d/tests/tls"; cp "$work"/certs/tests/tls/* "$d/tests/tls/"; }
  # Several units at once: each has ports of its own.
  sed -i "s/^set ::sentinel_base_port .*/set ::sentinel_base_port $((20000 + $1 * 200))/; s/^set ::valkey_base_port .*/set ::valkey_base_port $((26000 + $1 * 200))/; s/^set ::valkey_port_count .*/set ::valkey_port_count 190/" "$d/tests/instances.tcl"
  # What this one checks is in tests/behave/sentinel.py as well, with a disk that is really full.
  [ "$server" != "$bin" ] || sed -i 's/^if {!$::log_req_res} {/if {0} {/' "$d"/tests/sentinel/tests/07-*.tcl
  ln -s "$server" "$d/src/valkey-server"
  ln -s "${SENTINEL:-$bin}" "$d/src/valkey-sentinel"
  local from=$SECONDS
  (cd "$d" && timeout "${LIMIT:-900}" tclsh tests/sentinel/run.tcl --single "$unit" --dont-clean ${TLS:+--tls} ${ARGS:-} > "$out" 2>&1 < /dev/null)
  local code=$?
  printf '%-36s %4s passed %3s failed  %3ss  %s\n' "$2" "$(grep -ac ': .*OK' "$out")" "$(grep -ac 'FAILED' "$out")" $((SECONDS - from)) "$([ $code = 0 ] && echo ok || echo "exit code $code")"
  [ $code = 0 ] || grep -a -A6 'FAILED\|WARNING' "$out" | cut -c1-300 | head -40 | sed 's/^/    /'
  return $code
}
export -f one; export bin work src; export TLS=${TLS:-} SENTINEL=${SENTINEL:-} SERVER=${SERVER:-}
i=0; for u in "${units[@]}"; do echo "$i $u"; i=$((i + 1)); done | xargs -P "${JOBS:-4}" -L 1 bash -c 'one "$0" "$1"' || { echo "some units failed"; exit 1; }
