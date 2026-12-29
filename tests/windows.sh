#!/bin/bash
# Builds the server and the C library on Windows, in Git Bash, and runs the tests that make sense there:
#
#   tests/windows.sh
#
# What is left out needs signals, permissions, Unix sockets, namespaces or a terminal of Unix.
set -u
cd "$(dirname "$0")/.." || exit 2
out=build/tests bad=(); mkdir -p "$out"
try() { # name, command...: run it, show the last line, or everything when it fails
  local name=$1; shift
  printf '%-12s ' "$name"
  if "$@" > "$out/$name.txt" 2>&1; then tail -1 "$out/$name.txt"; else cat "$out/$name.txt"; bad+=("$name"); fi
}

export BLOOD_CPU=x86-64 # for every processor, as in the Makefile
python tools/gen_web.py || exit 1
blood build server.main --lto thin -o build/bloodkv.exe || exit 1
blood build embed --release --emit cdylib --emit-header build/bloodkv.h --rt-prefix bkv -o build/bloodkv.dll || exit 1

for p in engine store lua sentinel server; do try "unit-$p" blood test $p; done
more=(); for d in OpenSSL OpenSSL-Win64; do [ -f "/c/Program Files/$d/bin/libcrypto-3-x64.dll" ] && more=(encryption); done
for f in accounts damage doors json_docs living newer payloads series sketches vector_sets web "${more[@]}"; do try $f python tests/behave/$f.py build/bloodkv.exe; done
try crash python tests/crash.py build/bloodkv.exe
BLOODKV_LIB=$PWD/build/bloodkv.dll try library python tests/embed/embed.py build/bloodkv.exe
[ ${#bad[@]} -eq 0 ] || { echo "failed: ${bad[*]}"; exit 1; }
