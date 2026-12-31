#!/bin/bash
# Builds the C libraries and the WebAssembly modules and tests them: tests/embed/run.sh path/to/bloodkv
set -euo pipefail
cd "$(dirname "$0")/../.."
bin=$(realpath "$1"); out=$PWD/build/embed; mkdir -p "$out"
so=so; [ "$(uname)" = Darwin ] && so=dylib
make -s lib wasm playground server/page.blood
cc -O1 -Wall -Wextra -Ibuild tests/embed/embed.c "build/libbloodkv.$so" -Wl,-rpath,"$PWD/build" -pthread -o "$out/embed"
cc -O1 -Wall -Wextra -Ibuild tests/embed/sql.c "build/libbloodkv.$so" "build/libbloodkv-sql.$so" -Wl,-rpath,"$PWD/build" -pthread -o "$out/sql"
dir=$(mktemp -d); printf 'c       '; "$out/embed" "$dir"
dir=$(mktemp -d); printf 'c sql   '; "$out/sql" "$dir"
printf 'python  '; BLOODKV_LIB=$PWD/build/libbloodkv.$so python3 tests/embed/embed.py "$bin" | tee "$out/python.txt" | grep -v '^ok' 
printf 'py sql  '; BLOODKV_LIB=$PWD/build/libbloodkv.$so python3 tests/embed/sql.py "$bin" | tee "$out/python-sql.txt" | grep -v '^ok' 
printf 'wasm    '; if command -v node > /dev/null; then node tests/embed/wasm.mjs build/bloodkv.wasm; printf 'js sql  '; node tests/embed/sql.mjs build/bloodkv.wasm build/bloodkv-sql.wasm; printf 'page    '; node tests/embed/page.js build/sql.lz | tail -1; else echo "left out: no node"; fi
printf 'browser '; if node -e 'require("playwright")' 2> /dev/null; then node tests/embed/playground.js build/playground; printf 'keys    '; node tests/embed/page_keys.js build/playground "$bin" | tail -1; else echo "left out: no node with Playwright"; fi
