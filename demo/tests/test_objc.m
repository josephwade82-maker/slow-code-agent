#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#define main demo_bench_objc_main
#include "../bench/bench_objc.m"
#undef main

int main(void) {
    static const struct {
        uint32_t n;
        unsigned long long expected;
    } cases[] = {
        {0u, 1376283091369227076ULL},
        {1u, 11369028038113435749ULL},
        {16u, 13534084362552922264ULL},
        {64u, 2778903280039524760ULL},
        {1000u, 10262664769110122200ULL},
    };
    int failed = 0;
    size_t count = sizeof(cases) / sizeof(cases[0]);
    for (size_t i = 0; i < count; ++i) {
        unsigned long long actual = (unsigned long long)slow_objc(cases[i].n);
        if (actual != cases[i].expected) {
            fprintf(
                stderr,
                "Objective-C demo test failed for n=%u: expected %llu, got %llu\n",
                cases[i].n,
                cases[i].expected,
                actual
            );
            failed = 1;
        }
    }
    if (failed) {
        return 1;
    }
    printf("Objective-C demo test passed: %zu cases\n", count);
    return 0;
}
