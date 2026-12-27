"""languages — the one table of the languages cleat reads: each one's file suffixes and
the escapes worth a site each.

Every gate that takes a `languages` list in its section — escapes, complexity,
duplication, conventions, crap — and attach, which recognises a project's
languages by suffix, read this table. `language(name)` follows an alias
(`javascript` is `typescript`'s suffixes and patterns); `suffixes(names)` is the
file suffixes for a list of names, the shape a walker wants.
"""

# JaCoCo and Kover leave out what carries an annotation whose name ends in `Generated`, or
# one named for the purpose. `@GeneratedValue` is a column's, and is not one.
JACOCO_SKIPPED = r"@(?:\w+\.)*\w*Generated\b|@ExcludeFrom\w*Coverage\w*|@ExcludeFromJacoco\w*|@NoCoverage\b|@KoverIgnore\b"

# Per language: the file suffixes it lives in, and the escapes worth a site each.
# A pattern is a regex over the raw text — comments included, since most escapes
# are comments — anchored loosely enough to survive spacing. "no cover" is each
# stack's way to leave code out of the coverage report: under a gate that asks for
# coverage, it is the line an agent writes in place of the test.
LANGUAGES = {
    "python": {
        "suffixes": [".py"],
        "patterns": {
            "type ignore": r"#\s*type:\s*ignore",
            "noqa": r"#\s*noqa\b",
            "no cover": r"#\s*pragma:\s*no cover",
            "skipped test": r"pytest\.mark\.skip|pytest\.skip\(|unittest\.skip|@skip\b",
            "bare except": r"^\s*except\s*:",
        },
    },
    "typescript": {
        "suffixes": [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"],
        "patterns": {
            "any": r":\s*any\b|\bas\s+any\b|<any>",
            # `x as unknown as Foo` is the assertion the compiler cannot refuse. One `as Foo` is not here: the
            # compiler still checks that the two types overlap, and it is how a union is narrowed.
            "double assertion": r"\bas\s+unknown(?:\s*\)\s*|\s+)as\b",
            "ts-ignore": r"@ts-(?:ignore|expect-error|nocheck)",
            "eslint-disable": r"eslint-disable",
            "no cover": r"\b(?:istanbul|c8|v8)\s+ignore\b",
            # `x!` before what can follow a value: `.`, `[`, `(`, `,`, `;`, a closing bracket, ` as`, the `:` of a
            # definite assignment (`name!: string`), or the end of a line that is not a comment — a sentence
            # ends in `!` too. `!=`, `!==` and a `!` that negates never follow a name with one of those.
            "non-null assertion": r"[\w)\]]!(?=[.\[(,;)\]}:]|\s+as\b)|^(?=(?!\s*(?://|/?\*))(?:(?!//)[^\n])*[\w)\]]!\s*$)",
            "skipped test": r"\b(?:it|test|describe)\.(?:skip|only)\(|\bx(?:it|test|describe)\(",
        },
    },
    "javascript": {"alias": "typescript"},
    "swift": {
        "suffixes": [".swift"],
        "patterns": {
            "force try": r"\btry!",
            "force cast": r"\bas!",
            "force unwrap": r"[\w)\]]!(?:\.|\s*[,;)\]]|$)",
            "swiftlint:disable": r"swiftlint:disable",
            "unchecked Sendable": r"@unchecked\s+Sendable",
            "skipped test": r"\bXCTSkip|\bthrow\s+XCTSkip",
        },
    },
    "rust": {
        "suffixes": [".rs"],
        "patterns": {
            "unwrap": r"\.unwrap\(\)",
            "expect": r"\.expect\(",
            "unsafe": r"\bunsafe\s*\{",
            # `#[expect(...)]` silences a lint as `#[allow(...)]` does; `cfg_attr(test, allow(...))` is one behind a condition.
            "allow": r"#!?\[(?:allow|expect)\(|#!?\[cfg_attr\([^\]\n]*\b(?:allow|expect)\(",
            "todo": r"\b(?:todo|unimplemented)!\(",
            "no cover": r"\bcoverage\(off\)|tarpaulin::skip|not\(tarpaulin_include\)|not\(coverage\)|LCOV_EXCL|grcov-excl",
            "skipped test": r"#\[ignore\b",
        },
    },
    "kotlin": {
        "suffixes": [".kt", ".kts"],
        "patterns": {
            "not-null assertion": r"!!",
            "suppress": r"@Suppress\(",
            "no cover": JACOCO_SKIPPED,
            "skipped test": r"@(?:Ignore|Disabled)\b",
        },
    },
    "java": {
        "suffixes": [".java"],
        "patterns": {
            "suppress warnings": r"@SuppressWarnings\(",
            "no cover": JACOCO_SKIPPED,
            "skipped test": r"@(?:Ignore|Disabled)\b",
        },
    },
    "go": {
        "suffixes": [".go"],
        "patterns": {
            "nolint": r"//\s*nolint",
            "no cover": r"//\s*coverage:ignore",
            "skipped test": r"\bt\.Skip(?:Now|f)?\(",
        },
    },
    "ruby": {
        "suffixes": [".rb"],
        "patterns": {
            "rubocop:disable": r"rubocop:disable",
            "no cover": r"#\s*:nocov:",
            "skipped test": r"\bskip\b|\bxit\b|\bpending\b",
        },
    },
    # C and C++ share what silences a tool: a clang-tidy `NOLINT`, a diagnostic pragma, an lcov or gcovr marker.
    # A `.h` is counted as C: by its suffix it cannot be told from a C++ header, and the patterns are the same.
    "c": {
        "suffixes": [".c", ".h"],
        "patterns": {
            "nolint": r"\bNOLINT(?:NEXTLINE|BEGIN)?\b",
            "diagnostic ignored": r"#\s*pragma\s+(?:GCC|clang)\s+diagnostic\s+ignored|#\s*pragma\s+warning\s*\(\s*disable",
            "no cover": r"\b(?:LCOV|GCOVR?)_EXCL",
        },
    },
    "cpp": {
        "suffixes": [".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx"],
        "patterns": {
            "nolint": r"\bNOLINT(?:NEXTLINE|BEGIN)?\b",
            "diagnostic ignored": r"#\s*pragma\s+(?:GCC|clang)\s+diagnostic\s+ignored|#\s*pragma\s+warning\s*\(\s*disable",
            "no cover": r"\b(?:LCOV|GCOVR?)_EXCL",
            # GoogleTest's `DISABLED_` prefix and `GTEST_SKIP()`, Catch2's `[.]` tag and `SKIP()`, doctest's `skip()`
            "skipped test": r"\bGTEST_SKIP\(|\bDISABLED_\w+|\bdoctest::skip\(|^\s*SKIP\(",
        },
    },
    "csharp": {
        "suffixes": [".cs"],
        "patterns": {
            # `x!` before what can follow a value, as TypeScript's non-null assertion: `!=` and a `!` that negates never match
            "null-forgiving": r"[\w)\]]!(?=[.\[;,)\]])",
            "pragma warning disable": r"#\s*pragma\s+warning\s+disable",
            "nullable disable": r"#\s*nullable\s+disable",
            "suppress message": r"\[(?:\w+\s*:\s*)?(?:\w+\.)*(?:Unconditional)?SuppressMessage(?:Attribute)?\(",
            "no cover": r"\bExcludeFromCodeCoverage\b",
            "skipped test": r"\bSkip\s*=\s*\"|\[(?:Ignore|Explicit)\b",
        },
    },
    "php": {
        "suffixes": [".php"],
        "patterns": {
            # the `@` that silences an error, on a line that is not a comment: a docblock's `@param` is not one
            "error suppressed": r"^(?!\s*(?:/?\*|//|#))[^\n]*?(?<![\w\\@])@(?=\$\w|\\?\w+(?:\\\w+)*\()",
            "analysis ignored": r"@phpstan-ignore|@psalm-suppress|\bphpcs:(?:ignore|disable)|@SuppressWarnings\b",
            "no cover": r"@codeCoverageIgnore",
            "skipped test": r"\bmarkTest(?:Skipped|Incomplete)\(",
        },
    },
    "shell": {
        "suffixes": [".sh", ".bash", ".zsh"],
        "patterns": {
            "errors ignored": r"\|\|\s*true\b|^\s*set\s+\+e\b",
            "shellcheck disable": r"shellcheck\s+disable",
        },
    },
}


def language(name):
    """A language's suffixes and patterns, following an alias."""
    spec = LANGUAGES.get(name)
    if spec is None:
        raise KeyError("no built-in escape patterns for \"%s\" — one of: %s" % (name, ", ".join(sorted(LANGUAGES))))
    return LANGUAGES[spec["alias"]] if "alias" in spec else spec


def suffixes(names):
    """The file suffixes of the languages `names`, in one tuple."""
    return tuple(s for name in names for s in language(name)["suffixes"])


def every_suffix():
    """Every suffix any language in the table lives in."""
    return tuple(s for spec in LANGUAGES.values() if "suffixes" in spec for s in spec["suffixes"])
