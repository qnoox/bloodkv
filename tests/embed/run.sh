#!/bin/bash
# Builds the C library and the WebAssembly module and tests both: tests/embed/run.sh path/to/bloodkv
set -eu
cd "$(dirname "$0")/../.."
bin=$(realpath "$1"); out=$PWD/build/embed; mkdir -p "$out"
make -s lib wasm
cc -O1 -Wall -Wextra -Ibuild tests/embed/embed.c build/libbloodkv.so -Wl,-rpath,"$PWD/build" -pthread -o "$out/embed"
dir=$(mktemp -d); printf 'c       '; "$out/embed" "$dir"
printf 'python  '; BLOODKV_LIB=$PWD/build/libbloodkv.so python3 tests/embed/embed.py "$bin" | tee "$out/python.txt" | grep -v '^ok' 
printf 'wasm    '; if command -v node > /dev/null; then node tests/embed/wasm.mjs build/bloodkv.wasm; else echo "left out: no node"; fi
