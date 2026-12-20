#include <cstdint>
#include <cstdio>
#include <cstdlib>

#if defined(__GNUC__) || defined(__clang__)
#define DEMO_NOINLINE __attribute__((noinline))
#else
#define DEMO_NOINLINE
#endif

/* Uses only the C++ subset so it builds with GNU Objective-C++ on Linux
   without Foundation or Apple frameworks. The .mm extension exercises the
   Objective-C++ compiler path in setup.sh and bench.py. */
DEMO_NOINLINE
std::uint64_t slow_objcpp(std::uint32_t n) {
    std::uint64_t acc = 0x452821e638d01377ULL;
    for (std::uint32_t i = 1; i <= n; ++i) {
        std::uint64_t x = static_cast<std::uint64_t>(i) * 0xa4093822299f31d0ULL;
        x ^= x >> 30;
        x *= 0xbf58476d1ce4e5b9ULL;
        x ^= x >> 27;
        x *= 0x94d049bb133111ebULL;
        x ^= x >> 31;
        acc += x ^ (static_cast<std::uint64_t>(i) * 0x100000001b3ULL);
    }
    return acc;
}

int main(int argc, char **argv) {
    std::uint32_t n = 500000000u;
    if (argc > 1) {
        n = static_cast<std::uint32_t>(std::strtoul(argv[1], nullptr, 10));
    }
    std::printf("%llu\n", static_cast<unsigned long long>(slow_objcpp(n)));
    return 0;
}
