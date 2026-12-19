#include <stdio.h>

#define main demo_bench_objc_main
#include "../bench/bench_objc.m"
#undef main

int main(void) {
    const unsigned long long expected = 2778903280039524760ULL;
    unsigned long long actual = (unsigned long long)slow_objc(64);
    if (actual != expected) {
        fprintf(stderr, "Objective-C demo test failed: expected %llu, got %llu\n", expected, actual);
        return 1;
    }
    return 0;
}
