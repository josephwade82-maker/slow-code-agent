#!/usr/bin/env sh
# Build and run the small C, C++ and Objective-C demo tests.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
CC=${CC:-gcc}
CXX=${CXX:-g++}
OBJC=${OBJC:-gcc}
TMP=${TMPDIR:-/tmp}/slow-code-demo-tests.$$
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP"

"$CC" -O2 "$ROOT/tests/test_c.c" -o "$TMP/test_c"
"$TMP/test_c"

"$CXX" -O2 -std=c++17 "$ROOT/tests/test_cpp.cpp" -o "$TMP/test_cpp"
"$TMP/test_cpp"

"$OBJC" -O2 -std=gnu11 "$ROOT/tests/test_objc.m" -o "$TMP/test_objc"
"$TMP/test_objc"

echo "demo tests passed: C, C++ and Objective-C"
