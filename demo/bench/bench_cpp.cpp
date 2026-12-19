#include <cstdint>
#include <cstdio>
#include <cstdlib>

#if defined(__GNUC__) || defined(__clang__)
#define DEMO_NOINLINE __attribute__((noinline))
#else
#define DEMO_NOINLINE
#endif

DEMO_NOINLINE
std::uint64_t slow_cpp(std::uint32_t n) {
    std::uint64_t acc = 0x243f6a8885a308d3ULL;
    for (std::uint32_t i = 1; i <= n; ++i) {
        std::uint64_t x = static_cast<std::uint64_t>(i) * 0x9e3779b97f4a7c15ULL;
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
    std::printf("%llu\n", static_cast<unsigned long long>(slow_cpp(n)));
    return 0;
}
