#!/usr/bin/env sh
# Build and run the small C, C++, Objective-C and Objective-C++ demo tests.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
CC=${CC:-gcc}
CXX=${CXX:-g++}
OBJC=${OBJC:-gcc}
OBJCXX=${OBJCXX:-g++}
TMP=${TMPDIR:-/tmp}/slow-code-demo-tests.$$
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
mkdir -p "$TMP"

if ! command -v "$OBJC" >/dev/null 2>&1; then
    echo "Objective-C compiler '$OBJC' was not found." >&2
    echo "Install gobjc (Debian/Ubuntu: sudo apt-get install --yes gobjc) or set OBJC to a working Objective-C compiler, then run this script again." >&2
    exit 1
fi

printf 'int main(void) { return 0; }\n' > "$TMP/probe.m"
if ! "$OBJC" -O2 -std=gnu11 "$TMP/probe.m" -o "$TMP/probe_objc" >/dev/null 2>&1; then
    echo "Objective-C compiler '$OBJC' is not working." >&2
    echo "Install gobjc (Debian/Ubuntu: sudo apt-get install --yes gobjc) or set OBJC to a working Objective-C compiler, then run this script again." >&2
    exit 1
fi

if ! command -v "$OBJCXX" >/dev/null 2>&1; then
    echo "Objective-C++ compiler '$OBJCXX' was not found." >&2
    echo "Install gobjc++ (Debian/Ubuntu: sudo apt-get install --yes gobjc++) or set OBJCXX to a working Objective-C++ compiler, then run this script again." >&2
    exit 1
fi

printf 'int main() { return 0; }\n' > "$TMP/probe.mm"
if ! "$OBJCXX" -O2 "$TMP/probe.mm" -o "$TMP/probe_objcpp" >/dev/null 2>&1; then
    echo "Objective-C++ compiler '$OBJCXX' is not working." >&2
    echo "Install gobjc++ (Debian/Ubuntu: sudo apt-get install --yes gobjc++) or set OBJCXX to a working Objective-C++ compiler, then run this script again." >&2
    exit 1
fi

"$CC" -O2 "$ROOT/tests/test_c.c" -o "$TMP/test_c"
"$TMP/test_c"

"$CXX" -O2 -std=c++17 "$ROOT/tests/test_cpp.cpp" -o "$TMP/test_cpp"
"$TMP/test_cpp"

"$OBJC" -O2 -std=gnu11 "$ROOT/tests/test_objc.m" -o "$TMP/test_objc"
"$TMP/test_objc"

"$OBJCXX" -O2 -std=c++17 "$ROOT/tests/test_objcpp.mm" -o "$TMP/test_objcpp"
"$TMP/test_objcpp"

echo "demo tests passed: C, C++, Objective-C and Objective-C++"
