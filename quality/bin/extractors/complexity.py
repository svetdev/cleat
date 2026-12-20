"""complexity — per-function cyclomatic complexity and length, from lizard or SwiftLint.

Two readers, one shape: `Function(path, line, end, cc, length, name)`, keyed by
`(realpath, start line)` so a coverage reader can join on position.

lizard (pip/brew `lizard`) parses Python, TypeScript/TSX, JavaScript, Rust,
Swift, Go, Kotlin, Java, Ruby and more, and prints one CSV row per function:

    NLOC, CCN, tokens, params, length, "name@start-end@file", file, name, long name, start, end

Inline Rust tests are the one wrinkle: `#[cfg(test)] mod tests { … }` lives in
the production file, and a test's complexity is not production complexity.
`rust_test_ranges(path)` finds each `#[cfg(test)]` item's lines; a function
starting inside one is dropped when `skip_rust_tests` is on, and a function
after the module's closing brace is production.

SwiftLint reads Swift natively: `cyclomatic_complexity` and
`function_body_length` at threshold 1 report every function's numbers, and
the two reports are merged by file and line. Each runner gives its child a
wall-clock ceiling (`LIZARD_TIMEOUT_SECONDS`, `SWIFTLINT_TIMEOUT_SECONDS`,
600s by default) and turns a hang into a `ToolError` naming it.

`measure(spec, root)` is the one entrypoint the gates use: `spec` is the
`complexity` section — `tool` (lizard or swiftlint; lizard when `languages`
is given), `sources`, `languages`, `exclude`, `exclude_except`,
`skip_rust_tests` — and it returns (functions, skipped as tests, tool, version).

TypeScript has one wrinkle of lizard's own: a `function` with a plain return type
annotation is reported running past its closing brace. Swift has another: a regex
literal holding a brace, or an `#if` whose branches each open one, runs a function
to the end of its type. Every TypeScript and Swift span is cut back to the brace
that closes its body (typescript.py, swift.py), never lengthened.
"""

import csv
import fnmatch
import io
import json
import os
import re
import shutil
import subprocess
import tempfile

from . import patterns, swift, typescript

LIZARD_TIMEOUT_SECONDS = int(os.environ.get("LIZARD_TIMEOUT_SECONDS", "600"))


class ToolError(Exception):
    """A tool is missing or refused to run; printed as FAIL, exit 2."""


# `r"` or `r#"`, not the tail of an identifier or of a string such as "owner".
RAW_STRING_RE = re.compile(r'(?<![\w"])b?r(#*)"(.*?)"\1', re.S)


def masked_raw_strings(text):
    """`text` with every Rust raw string's body blanked, newlines kept, so a line
    number in the copy is a line number in the original. lizard reads a multi-line
    `r#"…"#` as code from its second line on and counts every `?` in it — one per
    sqlx `"column?"` nullability override — as a branch."""
    def blank(match):
        opener = match.group(0)[:match.start(2) - match.start(0)]
        return '%s%s"%s' % (opener, re.sub(r"[^\n]", " ", match.group(2)), match.group(1))
    return RAW_STRING_RE.sub(blank, text)


# `b'_'`, `b'\n'`, `b'\''`, `b'\x7f'`: not the `b'` that ends the char literal `'b'`.
BYTE_LITERAL_RE = re.compile(r"""(?<![\w"'])b'(?:\\.[^'\n]*|[^'\\\n])'""")


def masked_byte_literals(text):
    """`text` with every Rust byte literal written as a number of the same width. lizard
    reads the quote of `b'_'` as opening a text that runs to the next apostrophe in the
    file, often a lifetime many lines on, and measures nothing in between as code."""
    return BYTE_LITERAL_RE.sub(lambda match: "0".ljust(len(match.group(0))), text)


def masked_rust(text):
    return masked_byte_literals(masked_raw_strings(text))


# The languages lizard reads from a masked copy: {language: (suffix, the mask)}.
MASKED = {"rust": (".rs", masked_rust), "swift": (".swift", swift.masked)}
MASKED_SUFFIXES = tuple(suffix for suffix, _ in MASKED.values())


def _mirror(paths, mirror, suffix, mask):
    """Every `suffix` file under `paths`, masked, at its own absolute path under `mirror` —
    the path as the repository spells it, a symlinked source kept by name, so the
    root-relative excludes match the same names in both passes; returns the mirror-side
    paths to hand lizard, one per entry of `paths`."""
    mirrored = []
    for path in paths:
        real = os.path.abspath(path)
        files = [real] if os.path.isfile(real) else [os.path.join(d, f) for d, _, fs in os.walk(real) for f in fs]
        os.makedirs(mirror + (os.path.dirname(real) if os.path.isfile(real) else real), exist_ok=True)
        for file in files:
            if file.endswith(suffix):
                _write_masked(file, mirror + file, mask)
        mirrored.append(mirror + real)
    return mirrored


def _write_masked(file, target, mask):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(file, errors="replace") as source, open(target, "w") as copy:
        copy.write(mask(source.read()))


def _lizard_csv(paths, languages, excludes, root=None):
    """One lizard --csv run per reader over `paths`, or a ToolError: the other
    languages over the tree as it is, Rust and Swift each over a masked mirror of it."""
    others = [language for language in languages if language not in MASKED]
    plain = _named_files_where(paths, lambda file: not file.endswith(MASKED_SUFFIXES))
    output = _lizard(plain, others, excludes, root) if others and plain else ""
    for language in (l for l in languages if l in MASKED):
        output += _lizard_masked(paths, language, excludes, root)
    return output


def _named_files_where(paths, keep):
    """`paths` with a file named outright kept only where `keep(file)`; directories stay.
    lizard reads a file it is handed by name whatever `-l` says, so under `--only` each
    pass must be handed its own languages' files and no others — a Rust or Swift file
    read unmasked as well as from its masked copy is every function twice, and the
    second of each pair new to the baseline."""
    return [p for p in paths if not os.path.isfile(p) or keep(p)]


def _lizard_masked(paths, language, excludes, root):
    """lizard over a masked mirror of `paths` for one language, its paths put back."""
    suffix, mask = MASKED[language]
    paths = _named_files_where(paths, lambda file: file.endswith(suffix))
    if not paths:
        return ""
    with tempfile.TemporaryDirectory(prefix="lizard-%s-" % language) as tmp:
        mirror = os.path.realpath(tmp)
        mirror_root = mirror + os.path.abspath(root) if root else None
        if mirror_root:
            os.makedirs(mirror_root, exist_ok=True)  # a source outside the root mirrors nothing under it
        return _lizard(_mirror(paths, mirror, suffix, mask), [language], excludes, mirror_root).replace(mirror, "")


def _lizard(paths, languages, excludes, root=None):
    """One lizard --csv run over `paths`, or a ToolError. With `root`, lizard runs from
    there over root-relative paths, so an exclude glob matches the path as the repository
    knows it: "*/tmp/*" is a tmp directory in the tree, not a checkout that happens to live
    under /tmp (which used to match on its prefix and judge nothing). Paths are taken as
    the repository spells them (a symlinked source keeps its name, so a glob written
    against it still matches). The CSV comes back with absolute paths either way."""
    command = ["lizard", "--csv"]
    for language in languages:
        command += ["-l", language]
    for pattern in excludes:
        command += ["-x", pattern]
    command.append("--")  # a root-relative path may begin with "-"; without this lizard reads it as a flag
    if root:
        root = os.path.abspath(root)
        command += [os.path.relpath(os.path.abspath(p), root) for p in paths]
    else:
        command += list(paths)
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=LIZARD_TIMEOUT_SECONDS, cwd=root)
    except subprocess.TimeoutExpired:
        raise ToolError("lizard ran past its %ds time limit — ended" % LIZARD_TIMEOUT_SECONDS)
    if proc.returncode not in (0, 1):  # 1 is lizard's own "over its thresholds" — not ours to act on
        raise ToolError("lizard exited %d: %s" % (proc.returncode, proc.stderr.strip()[:300]))
    return _absolute(proc.stdout, root) if root else proc.stdout


def _absolute(csv_text, root):
    """lizard's CSV with its path column (the seventh) joined back onto `root`."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in csv.reader(io.StringIO(csv_text)):
        if len(row) > 6:
            row[6] = os.path.normpath(os.path.join(root, row[6]))
        writer.writerow(row)
    return out.getvalue()


def run_lizard(sources, languages, excludes, exclude_except=None, root=None):
    """lizard's CSV over `sources` with `excludes` applied, plus — for `exclude_except`,
    paths an exclude glob would otherwise drop by name but that are production code —
    a second pass over exactly those paths with no exclude at all. Raises ToolError."""
    if not shutil.which("lizard"):
        raise ToolError("lizard is not installed — brew install lizard (or pip install lizard)")
    output = _lizard_csv(sources, languages, excludes, root)
    if exclude_except:
        output += _lizard_csv(exclude_except, languages, [], root)
    return output


def excluded(relative, excludes):
    """Whether an exclude glob drops the repo-relative path, as lizard would on a walk
    from the root, where it sees `./tests/a.py`. lizard reads a file it is handed by name
    whatever `-x` says, so under `--only` the globs are applied with this."""
    return any(fnmatch.fnmatch(spelling, glob) for glob in excludes for spelling in (relative, "./" + relative))


def only_files(only, sources, suffixes, path_of):
    """The `--only` files worth measuring: on disk, under one of `sources`, ending in one of
    `suffixes`. `path_of` turns a repo-relative path into an absolute one."""
    inside = [os.path.join(os.path.realpath(root), "") for root in sources]
    files = (path_of(p) for p in only)
    return [f for f in files if os.path.isfile(f) and f.endswith(suffixes)
            and any(os.path.realpath(f).startswith(r) for r in inside)]


class Function:
    __slots__ = ("path", "line", "end", "cc", "length", "name", "unreported")

    def __init__(self, path, line, end, cc, length, name, unreported=False):
        self.path, self.line, self.end, self.cc, self.length, self.name = path, line, end, cc, length, name
        self.unreported = unreported   # lizard did not report it: read by typescript.declared


# What a baseline's provenance carries once it was recorded with the TypeScript functions
# lizard does not report in it. One recorded before is judged without them (`as_recorded`),
# or every such function over the gate would be new debt the day cleat is upgraded.
TS_READER = "ts-declared-1"


def reads_typescript(spec):
    return "typescript" in spec.get("languages", [])


def version_with(version, spec):
    """lizard's version, marked when the TypeScript reader ran beside it."""
    return "%s %s" % (version or "lizard", TS_READER) if reads_typescript(spec) else version


def recorded_with(stored):
    """Whether the baseline whose provenance is `stored` holds the unreported functions:
    it says so, or there is no baseline yet and the first one written will."""
    return not stored or TS_READER in (stored.get("version") or "")


def as_recorded(functions, stored, noun="the gate"):
    """`functions` as the baseline's reader saw them: all of them, or without the ones lizard
    does not report when the baseline was recorded before cleat read those, with a NOTE."""
    left_out = [f for f in functions if f.unreported]
    if recorded_with(stored) or not left_out:
        return functions
    print("NOTE: the baseline was recorded before cleat read the TypeScript functions lizard does not report, so %d of "
          "them are not judged by %s. Recording it again with --write-baseline is a person's step." % (len(left_out), noun))
    return [f for f in functions if not f.unreported]


def _typescript_files(roots, excludes, root):
    """The TypeScript files under `roots` (a file is itself) that no exclude glob drops."""
    base = root or os.getcwd()
    for start in roots:
        found = [start] if os.path.isfile(start) else patterns.files([start], typescript.SUFFIXES)
        for path in found:
            if path.endswith(typescript.SUFFIXES) and not excluded(os.path.relpath(path, base), excludes):
                yield os.path.realpath(path)


def unreported(functions, roots, excludes, root=None):
    """[Function] for the named TypeScript functions under `roots` that lizard did not report:
    declared on a line, give or take one, where lizard starts no function (see typescript.py)."""
    starts = {}
    for f in functions:
        starts.setdefault(f.path, set()).update((f.line - 1, f.line, f.line + 1))
    out = []
    for path in sorted(set(_typescript_files(roots, excludes, root))):
        try:
            with open(path, errors="replace") as handle:
                found = typescript.declared(handle.read())
        except OSError:
            continue
        out += [Function(path, line, end, cc, end - line + 1, name, unreported=True)
                for name, line, end, cc in found if line not in starts.get(path, ())]
    return out


def functions_from_csv(text, skip_rust_tests=True):
    """[Function] from lizard CSV; inline Rust test modules dropped when asked.
    Returns (functions, skipped_as_tests)."""
    functions, skipped = [], 0
    test_ranges = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 11:
            continue
        try:
            cc, length, start, end = int(row[1]), int(row[4]), int(row[9]), int(row[10])
        except ValueError:
            continue  # a header line, if lizard ever prints one
        path = os.path.realpath(row[6])
        if skip_rust_tests and path.endswith(".rs"):
            if path not in test_ranges:
                test_ranges[path] = patterns.rust_test_ranges(path)
            if patterns.in_ranges(test_ranges[path], start):
                skipped += 1
                continue
        functions.append(Function(path, start, end, cc, length, row[7]))
    clamp_spans(functions)
    return functions, skipped


# The languages whose spans lizard can run past a closing brace, and the reader that finds it.
BODY_READERS = (typescript, swift)


def clamp_spans(functions):
    """Shorten each TypeScript or Swift function lizard ran past its closing brace (see
    typescript.py and swift.py) to where its body ends; a span is never lengthened."""
    lines = {}
    for f in functions:
        reader = next((r for r in BODY_READERS if f.path.endswith(r.SUFFIXES)), None)
        if reader is not None:
            if f.path not in lines:
                lines[f.path] = _code_lines(f.path, reader)
            _clamp(f, reader, lines[f.path])


def _clamp(f, reader, lines):
    """`f` ended where `reader` says its body ends, when that is earlier than lizard said."""
    end = reader.body_end(lines, f.line, f.name) if lines else None
    if end is not None and f.line <= end < f.end:
        f.end, f.length = end, end - f.line + 1


def _code_lines(path, reader):
    try:
        with open(path, errors="replace") as handle:
            return reader.code_lines(handle.read())
    except OSError:
        return None


def complexities(functions):
    """{(realpath, line): cc} — the shape the CRAP judge joins on."""
    return {(f.path, f.line): f.cc for f in functions}


def ends(functions):
    """{(realpath, line): last line} — a function's own range, for a coverage reader that
    never listed it (a nested closure) and has to be asked what ran inside it."""
    return {(f.path, f.line): f.end for f in functions}


def lizard_version():
    """lizard's own version string, for baseline provenance; None when it cannot be asked."""
    try:
        proc = subprocess.run(["lizard", "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() or None


# ---------------------------------------------------------------- swiftlint

SWIFTLINT_TIMEOUT_SECONDS = int(os.environ.get("SWIFTLINT_TIMEOUT_SECONDS", "600"))
SWIFTLINT_CONFIG = """only_rules: [cyclomatic_complexity, function_body_length]
cyclomatic_complexity: {warning: 1, error: 1, ignores_case_statements: true}
function_body_length: {warning: 1, error: 1}
excluded: ["**/*Tests", Frameworks, Tests]
"""
CC_RE = re.compile(r"currently complexity is (\d+)")
LENGTH_RE = re.compile(r"currently spans (\d+) lines")


def swiftlint_violations(roots):
    """SwiftLint's JSON violations over `roots` with the two measuring rules at
    threshold 1, or a ToolError."""
    if not shutil.which("swiftlint"):
        raise ToolError("swiftlint is not installed — brew install swiftlint")
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
        handle.write(SWIFTLINT_CONFIG)
        config = handle.name
    try:
        try:
            proc = subprocess.run(["swiftlint", "lint", "--quiet", "--reporter", "json", "--config", config, *roots],
                                  capture_output=True, text=True, timeout=SWIFTLINT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            raise ToolError("swiftlint ran past its %ds time limit — ended" % SWIFTLINT_TIMEOUT_SECONDS)
        return json.loads(proc.stdout.strip() or "[]")
    finally:
        os.unlink(config)


def functions_from_swiftlint(violations):
    """[Function] from SwiftLint's violations: the complexity and length reports for
    one declaration merged by file and line; a number nobody reported is 1."""
    found = {}
    for v in violations:
        if not v.get("file"):
            continue
        key = (os.path.realpath(v["file"]), int(v.get("line", 0)))
        cc = CC_RE.search(v.get("reason", ""))
        length = LENGTH_RE.search(v.get("reason", ""))
        entry = found.setdefault(key, [1, 1])
        if cc:
            entry[0] = int(cc.group(1))
        if length:
            entry[1] = int(length.group(1))
    return [Function(path, line, line, cc, length, "") for (path, line), (cc, length) in sorted(found.items())]


def complexities_from_swiftlint(violations):
    """{(abs file, line): cc} — the CRAP join, from the complexity reports alone."""
    return {(f.path, f.line): f.cc for f in functions_from_swiftlint(violations) if any(
        CC_RE.search(v.get("reason", "")) for v in violations if os.path.realpath(v.get("file", "")) == f.path and int(v.get("line", 0)) == f.line)}


def swiftlint_complexities(roots):
    return complexities_from_swiftlint(swiftlint_violations(roots))


def lizard_complexities(roots, languages, excludes, skip_rust_tests=True, root=None):
    functions, _ = functions_from_csv(run_lizard(roots, languages, excludes, root=root), skip_rust_tests=skip_rust_tests)
    return complexities(functions)


def swiftlint_version():
    try:
        proc = subprocess.run(["swiftlint", "version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() or None


def declaration_text(path, line):
    try:
        with open(path, errors="replace") as handle:
            lines = handle.read().split("\n")
        return lines[line - 1].strip() if 0 < line <= len(lines) else ""
    except OSError:
        return ""


# ---------------------------------------------------------------- the entrypoint

def tool_of(spec):
    return spec.get("tool") or ("lizard" if spec.get("languages") else "swiftlint")


def measure(spec, roots, exclude_except=(), root=None):
    """(functions, skipped as tests, tool, version) for the `complexity` section `spec`
    over the absolute `roots`; `root` is the repository the exclude globs are written
    against (the directory of quality.json). Raises ToolError."""
    if tool_of(spec) == "swiftlint":
        return functions_from_swiftlint(swiftlint_violations(roots)), 0, "swiftlint", swiftlint_version()
    text = run_lizard(roots, spec.get("languages", []), spec.get("exclude", []), list(exclude_except), root=root)
    functions, skipped = functions_from_csv(text, skip_rust_tests=spec.get("skip_rust_tests", True))
    if reads_typescript(spec):
        functions += unreported(functions, roots, spec.get("exclude", []), root) + unreported(functions, exclude_except, [], root)
    return functions, skipped, "lizard", version_with(lizard_version(), spec)
