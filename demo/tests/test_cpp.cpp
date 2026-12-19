#include <cstddef>
#include <cstdint>
#include <cstdio>

#define main demo_bench_cpp_main
#include "../bench/bench_cpp.cpp"
#undef main

int main() {
    static const struct {
        std::uint32_t n;
        unsigned long long expected;
    } cases[] = {
        {0u, 2611923443488327891ULL},
        {1u, 459388885949011183ULL},
        {16u, 9110439522773411029ULL},
        {64u, 122047888031262213ULL},
        {1000u, 10858441740600712998ULL},
    };
    int failed = 0;
    std::size_t count = sizeof(cases) / sizeof(cases[0]);
    for (std::size_t i = 0; i < count; ++i) {
        unsigned long long actual = static_cast<unsigned long long>(slow_cpp(cases[i].n));
        if (actual != cases[i].expected) {
            std::fprintf(
                stderr,
                "C++ demo test failed for n=%u: expected %llu, got %llu\n",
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
    std::printf("C++ demo test passed: %zu cases\n", count);
    return 0;
}
