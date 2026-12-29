#!/bin/bash
# Everything here that rolls dice, over and over with new dice, until something breaks or the time is up.
#   tests/long.sh path/to/bloodkv [minutes, 60 unless said otherwise]
# Each round begins with its number. `SEED=that number tests/long.sh path/to/bloodkv 0` plays it again, and only it.
# REFERENCE and MODULES are those of run.sh.
set -u
cd "$(dirname "$0")/.." || exit 2
bin=$(realpath "$1") || exit 2; end=$((SECONDS + ${2:-60} * 60)); n=0
out=build/tests/long; mkdir -p "$out"
part() { # name, command...
  local name=$1 began=$SECONDS; shift
  if "$@" > "$out/$name.txt" 2>&1; then printf '  %-9s %4ss  %s\n' "$name" $((SECONDS - began)) "$(tail -1 "$out/$name.txt" | cut -c1-150)"
  else cat "$out/$name.txt"; printf '\n%s broke. Again: SEED=%s tests/long.sh %s 0\n' "$name" "$SEED" "$bin"; exit 1; fi
}
while [ $n = 0 ] || [ $SECONDS -lt $end ]; do
  n=$((n + 1)); export SEED=${SEED:-$((RANDOM * 32768 + RANDOM))}
  echo "round $n, SEED=$SEED"
  part fuzz env SECONDS_EACH="${SECONDS_EACH:-40}" CROWD_SECONDS="${SECONDS_EACH:-40}" MOVING_SECONDS=40 tests/run.sh "$bin" fuzz
  part failover python3 tests/failover.py "$bin" 60 "$SEED"
  part crash python3 tests/crash.py "$bin" 6
  part damage env CASES=400 python3 tests/behave/damage.py "$bin"
  part wild env TIMES=4 python3 tests/behave/wild.py "$bin"
  part wild_web env TIMES=6000 python3 tests/behave/wild_web.py "$bin"
  unset SEED
done
echo "$n rounds, nothing broke"
