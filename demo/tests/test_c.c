#include <stdio.h>

#define main demo_bench_c_main
#include "../bench/bench_c.c"
#undef main

int main(void) {
    const unsigned long long expected = 16828982663227069629ULL;
    unsigned long long actual = (unsigned long long)slow_c(64);
    if (actual != expected) {
        fprintf(stderr, "C demo test failed: expected %llu, got %llu\n", expected, actual);
        return 1;
    }
    return 0;
}
