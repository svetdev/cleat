// Conformance fixture: known escapes and one function of known complexity.
#include <string>

#pragma clang diagnostic ignored "-Wshadow"

int parse(const std::string& text);  // NOLINTNEXTLINE(bugprone-exception-escape)

TEST(Parser, DISABLED_handlesEmpty) {}

TEST(Parser, Later) { GTEST_SKIP() << "later"; }

// decoys: a test that is enabled, and a word that only contains the prefix
TEST(Parser, Enabled) {}
static const char* state = "disabled";

int branchy(int n) {
    if (n == 1) { return 1; }
    if (n == 2) { return 2; }
    if (n == 3) { return 3; }
    if (n == 4) { return 4; }
    return 0;
}
