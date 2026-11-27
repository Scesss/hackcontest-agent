#include <algorithm>
#include <iostream>
#include <limits>

int main() {
    int n;
    std::cin >> n;
    int best = std::numeric_limits<int>::min();
    for (int i = 0; i < n; ++i) {
        int value;
        std::cin >> value;
        best = std::max(best, value);
    }
    std::cout << best << '\n';
}
