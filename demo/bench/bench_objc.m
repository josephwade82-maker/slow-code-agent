#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#if defined(__GNUC__) || defined(__clang__)
#define DEMO_NOINLINE __attribute__((noinline))
#else
#define DEMO_NOINLINE
#endif

/* Uses only the C subset so it builds with GNU Objective-C on Linux without
   Foundation or Apple frameworks. The .m extension exercises the Objective-C
   compiler path in setup.sh and bench.py. */
DEMO_NOINLINE
uint64_t slow_objc(uint32_t n) {
    uint64_t acc = 0x13198a2e03707344ULL;
    for (uint32_t i = 1; i <= n; ++i) {
        uint64_t x = (uint64_t)i * 0xa4093822299f31d0ULL;
        x ^= x >> 30;
        x *= 0xbf58476d1ce4e5b9ULL;
        x ^= x >> 27;
        x *= 0x94d049bb133111ebULL;
        x ^= x >> 31;
        acc += x ^ ((uint64_t)i * 0x100000001b3ULL);
    }
    return acc;
}

int main(int argc, char **argv) {
    uint32_t n = 500000000u;
    if (argc > 1) {
        n = (uint32_t)strtoul(argv[1], NULL, 10);
    }
    printf("%llu\n", (unsigned long long)slow_objc(n));
    return 0;
}
