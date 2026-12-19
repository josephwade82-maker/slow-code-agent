#include <cstdio>

#define main demo_bench_cpp_main
#include "../bench/bench_cpp.cpp"
#undef main

int main() {
    const unsigned long long expected = 122047888031262213ULL;
    unsigned long long actual = static_cast<unsigned long long>(slow_cpp(64));
    if (actual != expected) {
        std::fprintf(stderr, "C++ demo test failed: expected %llu, got %llu\n", expected, actual);
        return 1;
    }
    return 0;
}
