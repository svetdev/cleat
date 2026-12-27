/* Conformance fixture: known escapes and one function of known complexity. */
#include <stdio.h>

#pragma GCC diagnostic ignored "-Wunused-parameter"

int parse(const char *text); /* NOLINT(readability-identifier-naming) */

/* decoys: a lint named in prose is no site, nor is a pragma that is not a suppression */
#pragma once
static const char *note = "run the linter";

int branchy(int n) {
    if (n == 1) { return 1; }
    if (n == 2) { return 2; }
    if (n == 3) { return 3; }
    if (n == 4) { return 4; }
    return 0; /* LCOV_EXCL_LINE */
}
