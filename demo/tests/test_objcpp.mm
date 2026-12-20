#include <cstddef>
#include <cstdint>
#include <cstdio>

#define main demo_bench_objcpp_main
#include "../bench/bench_objcpp.mm"
#undef main

int main() {
    static const struct {
        std::uint32_t n;
        unsigned long long expected;
    } cases[] = {
        {0u, 4983270260364809079ULL},
        {1u, 14976015207109017752ULL},
        {16u, 17141071531548504267ULL},
        {64u, 6385890449035106763ULL},
        {1000u, 13869651938105704203ULL},
    };
    int failed = 0;
    std::size_t count = sizeof(cases) / sizeof(cases[0]);
    for (std::size_t i = 0; i < count; ++i) {
        unsigned long long actual = static_cast<unsigned long long>(slow_objcpp(cases[i].n));
        if (actual != cases[i].expected) {
            std::fprintf(
                stderr,
                "Objective-C++ demo test failed for n=%u: expected %llu, got %llu\n",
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
    std::printf("Objective-C++ demo test passed: %zu cases\n", count);
    return 0;
}
