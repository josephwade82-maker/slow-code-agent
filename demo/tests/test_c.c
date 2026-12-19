#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#define main demo_bench_c_main
#include "../bench/bench_c.c"
#undef main

int main(void) {
    static const struct {
        uint32_t n;
        unsigned long long expected;
    } cases[] = {
        {0u, 11400714819323198485ULL},
        {1u, 10463584026183476201ULL},
        {16u, 17416878737234231689ULL},
        {64u, 16828982663227069629ULL},
        {1000u, 10847753922100022454ULL},
    };
    int failed = 0;
    size_t count = sizeof(cases) / sizeof(cases[0]);
    for (size_t i = 0; i < count; ++i) {
        unsigned long long actual = (unsigned long long)slow_c(cases[i].n);
        if (actual != cases[i].expected) {
            fprintf(
                stderr,
                "C demo test failed for n=%u: expected %llu, got %llu\n",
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
    printf("C demo test passed: %zu cases\n", count);
    return 0;
}
