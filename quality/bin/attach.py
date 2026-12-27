#!/usr/bin/env python3
"""attach — attach cleat to a project, in one command.

Looks at the tree, writes a `quality.json` for what it finds, writes the
baselines so day one is green, and wires the gates into the places an agent
and a CI run actually pass through. Nothing has to be installed: the tier 0
gates are stdlib Python. With `lizard` on the path the complexity ratchet is
attached too.

  python3 quality/bin/attach.py                          # in a repository that already carries quality/
  python3 …/cleat/quality/bin/attach.py --into ~/proj    # copy quality/ there first, then attach
  python3 quality/bin/attach.py --dry-run                # say what would be written, write nothing
  python3 quality/bin/attach.py --force                  # rewrite a quality.json that already exists
  python3 …/cleat/quality/bin/attach.py --into ~/proj --refresh   # replace a vendored quality/ with this one
  python3 quality/bin/attach.py --add                    # add the gates attach would write that the config lacks
  python3 quality/bin/attach.py --git-hooks              # also a pre-push git hook running the gates
  python3 quality/bin/attach.py --ci                     # also the CI workflow, CODEOWNERS and the ruleset command
  python3 quality/bin/attach.py --no-tests               # do not run the project's tests, nor attach them
  python3 quality/bin/attach.py --with test-hygiene      # also a gate attach leaves out by default (or changed-coverage, rust-format)
  python3 quality/bin/attach.py --no-project-rules       # do not attach the project's own linter and formatter

What it writes, and why each one:

  quality.json                   the project's facts — languages, documents, ceilings, baselines;
                                 the gates: document ceilings, escapes, exclusions, duplication,
                                 complexity (with lizard), and two `commands` entries: the linter
                                 and formatter the project already configures (ruff, over the files
                                 a change touches, new findings only; --no-project-rules leaves it
                                 out), and the project's own tests when they pass today (run once
                                 to find out; a change that breaks the build or a test is then the
                                 agent's next task, not the next person's). Nothing is installed,
                                 and no linter is added that the project does not configure.
                                 `--with test-hygiene` and `--with changed-coverage` add the two
                                 gates the studies found refuse nothing a top model wrote
                                 (study/README.md); `--with rust-format` adds `cargo fmt --check`
                                 where a rustfmt.toml says so and the tree passes it today, which
                                 no study has yet put in front of an agent
  quality/*-baseline.json        the debt that exists today, accepted once; from here it only tightens
  .claude/settings.json          a Stop hook running the gates (a failure is handed back to the agent
                                 as its next task) and a PreToolUse guard refusing commands that
                                 rewrite policy; both merged into whatever is already there
  CLAUDE.md                      a short block telling the agent how the gates work and that a
                                 baseline is not a fix — appended, once, to CLAUDE.md or AGENTS.md
  .git/hooks/pre-push            with --git-hooks: the gates before code leaves the machine, for
                                 whoever works without an agent harness
  .github/workflows/cleat.yml    with --ci: the gates under --strict on every pull request
  .github/CODEOWNERS             with --ci: the control plane — quality.json, the baselines, the
                                 gates, the hooks — needs a person's review

That is local by default: the gates, the baselines and the agent's loop, on
this machine, nothing under .github/. Local gives feedback and the guard;
what it cannot do is stop whoever holds the keyboard from removing the hook.
When there is a second person, or the agent pushes with your keys, `--ci`
adds the workflow and CODEOWNERS and prints the `gh api` command that makes
the check required on the default branch with code-owner review and no
bypass — the one step attach cannot take itself — and what the agent's own
token must lack for that to mean anything.

Every file that already exists is left alone (the settings file is merged),
so attaching twice is safe. `--force` rewrites quality.json and the baselines.

Upgrading a project that already carries a copy: `--refresh` replaces the
template's own files — `bin/`, `tests/`, the two documents — with this
checkout's, and keeps everything else under `quality/`: the baselines, and
the project's own scripts inside `bin/` and `tests/` (a wrapper whose name
its tooling is wired to). A file by a name the template retired is the old
template file and is dropped, unless it says "Not part of cleat's template"
in its header, which is how a project keeps a retired name as its own. `--add` puts the sections attach would
generate today into an existing quality.json where they are missing, writes
their baselines, and touches no section that is already there.
"""

import argparse
import fnmatch
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from extractors import languages, mirrors, patterns, shell
import runlock


SKIP_DIRS = set(patterns.DEFAULT_SKIP_DIRS) | {"quality", ".claude", ".github", ".idea", ".vscode"}

# The languages attach can recognise: suffixes → the escapes language, and lizard's -l name.
LIZARD_NAMES = {"python": "python", "typescript": "typescript", "javascript": "javascript", "swift": "swift",
                "rust": "rust", "kotlin": "kotlin", "java": "java", "go": "go", "ruby": "ruby",
                "c": "cpp", "cpp": "cpp", "csharp": "csharp", "php": "php"}   # lizard reads C as `cpp`
SUFFIX_LANGUAGE = {}
for _name, _spec_ in languages.LANGUAGES.items():
    if "alias" in _spec_:
        continue
    for _suffix in _spec_["suffixes"]:
        SUFFIX_LANGUAGE.setdefault(_suffix, _name)
for _suffix in (".js", ".jsx", ".mjs", ".cjs"):
    SUFFIX_LANGUAGE[_suffix] = "javascript"

# A fixed sleep in a test, per language: the one habit every suite grows and every
# suite regrets — the tier 0 hygiene ratchet.
SLEEP_PATTERNS = {
    "python": r"time\.sleep\(",
    "typescript": r"new Promise\([^)]*setTimeout",
    "javascript": r"new Promise\([^)]*setTimeout",
    "swift": r"Task\.sleep\(|\busleep\(|Thread\.sleep\(",
    "rust": r"thread::sleep\(",
    "kotlin": r"Thread\.sleep\(|\bdelay\(",
    "java": r"Thread\.sleep\(",
    "go": r"time\.Sleep\(",
    "ruby": r"\bsleep\b",
    "c": r"\b(?:u?sleep|nanosleep)\(",
    "cpp": r"\b(?:u?sleep|nanosleep)\(|\bsleep_(?:for|until)\(",
    "csharp": r"Thread\.Sleep\(|Task\.Delay\(",
    "php": r"\bu?sleep\(",
    "shell": r"\bsleep\s+[0-9]",
}
# `AppTests`, and Kotlin's source sets: `jvmTest`, `commonTest`, `androidTest` — by case, so `latest` is not one
TEST_DIR_RE = re.compile(r"^(?:tests?|specs?|__tests__|[A-Za-z]+Tests?|testing|e2e)$")
# The files an agent is handed at every turn. A README is not one: it is the project's own
# documentation, and a ceiling on it has the agent cutting what the maintainers wrote.
AGENT_DOCS = ["CLAUDE.md", "AGENTS.md", "GEMINI.md", ".github/copilot-instructions.md", ".cursorrules"]

AGENT_BLOCK_MARKER = "## Quality gates (cleat)"
# The block says what the gate is and that the task comes first, and asks for nothing about the size or
# shape of a change. A longer one, which asked for simple functions and the least code, took a quarter of
# the production lines out of an easy change (DECISIONS.md, 2026-12-07) and made a hard one wrong more
# often: 28 of 78 right against 39 with this block, under the same gates (2026-12-20, 2026-12-24).
AGENT_BLOCK = """
## Quality gates (cleat)

`python3 quality/bin/gate.py` runs every quality gate; it also runs when you
stop, and a failing gate is handed back to you as the next thing to fix. A
failure names the file, the line and what fixes it. Do the whole task first,
then mend what a gate names, keeping every behaviour the task asks for.

Do not edit `quality.json`, anything under `quality/`, or the hooks to make a
gate pass, and do not run `--write-baseline`: the baselines record debt a
person accepted, and only a person loosens them, in a reviewed commit. When
a NOTE offers `--tighten`, run it: it only ever lowers a baseline. The gates
only ever tighten; that is the point.
"""

CI_WORKFLOW = """name: cleat
on:
  pull_request:
  push:
    branches: [main, master]
jobs:
  gates:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
%(install)s      - name: quality gates
        # a gate whose tool this runner cannot have (SwiftLint on Linux) is reported as skipped, not failed
        run: python3 quality/bin/gate.py --strict --skip-missing-tools
"""

CODEOWNERS = """# The quality control plane. A change here is a policy decision — a ceiling
# raised, a baseline rewritten, an exemption added, a gate edited — and needs
# a person's approval, not just a green run. With branch protection requiring
# review from code owners, no agent can loosen a gate on its own.
/quality.json          %(owner)s
/quality/              %(owner)s
/.claude/settings.json %(owner)s
/.github/              %(owner)s
"""


class Plan:
    """What attach found and what it will write."""

    def __init__(self, root):
        self.root = root
        self.languages = {}      # language → file count
        self.test_roots = []     # repo-relative
        self.docs = []           # repo-relative
        self.copies = []         # top-level directories that are a built copy of another: no gate reads them
        self.writes = []         # (relative path, what was done)
        self.notes = []
        self.refreshing = False
        self.force = False
        self.ci = False
        self.dry_run = False
        self.run_tests = True    # --no-tests: neither run the project's tests nor attach them
        self.opted = set()       # --with: the sections attach writes only when asked (OPT_IN)
        self.wired_runs = ""        # the `run` of every `commands` entry a kept config already holds
        self.project_rules = True   # --no-project-rules: the project's own linter and formatter are not attached

    def say(self, path, what):
        self.writes.append((path, what))


# ---------------------------------------------------------------- looking

def _note_tests(tests, rel_dir, dirnames):
    for d in dirnames:
        if TEST_DIR_RE.match(d) and rel_dir.count(os.sep) < 3:
            tests.add(os.path.normpath(os.path.join(rel_dir, d)))


def _note_languages(counts, filenames):
    for name in filenames:
        language = SUFFIX_LANGUAGE.get(os.path.splitext(name)[1])
        if language:
            counts[language] = counts.get(language, 0) + 1


def _kept(dirnames, dirpath="."):
    return sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".") and not patterns.is_nested_checkout(os.path.join(dirpath, d)))


def _outermost(tests):
    """The test directories that are not inside another found test directory."""
    out = []
    for t in sorted(tests):
        if not any(t != o and t.startswith(o + os.sep) for o in tests):
            out.append(t)
    return out


def survey(plan):
    """Languages by file count, test directories, and agent-facing documents."""
    counts = {}
    tests = set()
    for dirpath, dirnames, filenames in os.walk(plan.root):
        dirnames[:] = _kept(dirnames, dirpath)
        _note_tests(tests, os.path.relpath(dirpath, plan.root), dirnames)
        _note_languages(counts, filenames)
    plan.languages = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    plan.test_roots = _outermost(tests)
    plan.docs = [d for d in AGENT_DOCS if os.path.isfile(os.path.join(plan.root, d))]
    note_copies(plan)


def note_copies(plan):
    """A top-level directory that is a checked-in build of another (see extractors/mirrors.py)
    is left out of every gate; a mirror whose names do not say which is built is a note."""
    decided, undecided = mirrors.copies(plan.root, suffixes_of(plan.languages), SKIP_DIRS)
    plan.copies = sorted({copy for copy, _ in decided})
    plan.test_roots = [t for t in plan.test_roots if t.split(os.sep)[0] not in plan.copies]
    for copy, source in decided:
        plan.notes.append("%s/ is a copy of %s/ (the same files, nearly line for line), so no gate reads it: "
                          "take it out of the skip_dirs and exclude lists in quality.json if it is written by hand." % (copy, source))
    for a, b in undecided:
        plan.notes.append("%s/ and %s/ hold the same files, nearly line for line. If one is built from the other, add it "
                          "to the skip_dirs and exclude lists in quality.json, or every gate reads the code twice." % (a, b))


def ceiling_for(words):
    """A document ceiling: today's count with a little room, rounded up to 50."""
    return max(200, int(math.ceil(words * 1.1 / 50.0)) * 50)


def suffixes_of(names):
    return sorted(set(languages.suffixes(names)))


def sleep_count(plan, languages):
    """How many fixed sleeps the test trees hold today — the hygiene ceiling on day one —
    and the regex that counted them; (None, None) when there is no test tree to count in."""
    parts = ["(?:%s)" % SLEEP_PATTERNS[name] for name in languages if name in SLEEP_PATTERNS]
    if not plan.test_roots or not parts:
        return None, None
    regex = "|".join(parts)
    roots = [os.path.join(plan.root, r) for r in plan.test_roots]
    files = patterns.files(roots, suffixes_of(languages), SKIP_DIRS)
    return sum(1 for _ in patterns.sites(files, {"fixed sleeps": regex}, plan.root)), regex


def hygiene_section(plan, languages):
    """The fixed-sleeps ceiling at today's count — written only with `--with test-hygiene` (OPT_IN)."""
    total, regex = sleep_count(plan, languages) if "hygiene" in plan.opted else (None, None)
    if total is None:
        return None
    return {"roots": plan.test_roots, "skip_dirs": [], "extensions": suffixes_of(languages),
            "habits": {"fixed sleeps": {"pattern": regex, "ceiling": total,
                                        "use": "wait for the condition, not the clock"}}}


# A test beside its source, by name. A `describe` block or a table of cases is long and
# branchless by design: judged as production it fails the line ceiling on every test added.
TEST_FILE_GLOBS = ["*.test.*", "*.spec.*", "*_test.py", "*/test_*.py", "*/conftest.py", "*_test.go", "*_test.rs",
                   "*_spec.rb", "*_test.rb", "*Tests.swift", "*Test.kt", "*Test.java",
                   "*Tests.cs", "*Test.cs", "*Test.php", "*_test.c", "*_test.cc", "*_test.cpp"]


# Build manifests in a project's own language: one per toolchain or per module, alike by
# design, and not code the project ships.
BUILD_MANIFESTS = ["Package.swift", "Package@swift-*.swift", "*.gradle.kts", "*.gradle"]
SOURCE_SET = "*Main"   # Kotlin Multiplatform: `commonMain`, `iosMain`, `jvmMain`, one per platform


def source_sets(plan):
    """Whether some directory holds two source sets or more, so one thing is written per platform."""
    for _dirpath, dirnames, _files in os.walk(plan.root):
        dirnames[:] = _kept(dirnames)
        if sum(fnmatch.fnmatch(d, SOURCE_SET) for d in dirnames) > 1:
            return True
    return False


def test_globs(plan):
    """Globs that name the project's tests, for the gates that judge production code only
    (complexity, duplication) or judge tests by another rule (escapes): every test directory
    the survey found, by its name wherever it sits, and the test files named as such."""
    names = sorted({os.path.basename(root) for root in plan.test_roots})
    return ["*/%s/*" % name for name in names] + TEST_FILE_GLOBS


def complexity_section(plan, languages):
    """The lizard ratchet when lizard is installed; a note on how to reach it when not."""
    lizard_languages = list(dict.fromkeys(LIZARD_NAMES[n] for n in languages if n in LIZARD_NAMES))   # C and C++ are one name
    if not lizard_languages:
        return None
    if not shutil.which("lizard"):
        plan.notes.append("lizard is not installed, so the complexity ratchet was not attached: "
                          "`pip install lizard`, then run attach again (tier 1).")
        return None
    return {"tool": "lizard", "sources": ["."], "languages": lizard_languages,
            "exclude": ["*/%s/*" % d for d in sorted(SKIP_DIRS) + plan.copies] + test_globs(plan),
            "ceilings": {"cc": 8, "lines": 60}, "helpers": "inline",
            "growth": {"share": 0.1, "cc": 1, "lines": 5}, "baseline": "quality/complexity-baseline.json"}


COVERAGE_REPORT_NAMES = ("lcov.info", "coverage.xml", "cobertura.xml", "cobertura-coverage.xml")


def coverage_report(plan):
    """A coverage report the tests already write, if one is lying in the tree."""
    for dirpath, dirnames, filenames in os.walk(plan.root):
        dirnames[:] = _kept(dirnames)
        for name in filenames:
            if name in COVERAGE_REPORT_NAMES:
                return os.path.relpath(os.path.join(dirpath, name), plan.root)
    return None


# Gates attach writes only when asked, `--with NAME`: the gate's name → its section, or for
# rust-format its own name, being an entry of `commands`. Hygiene and changed-line coverage
# refused nothing a top model wrote in the studies (DECISIONS.md 2026-11-19, 2026-11-23), and
# a coverage report that happens to lie in the tree is not a person's decision to gate on it;
# `cargo fmt` has not been put in front of an agent at all (the rule of 2026-11-23).
OPT_IN = {"test-hygiene": "hygiene", "changed-coverage": "changed_coverage", "rust-format": "rust-format"}


def changed_coverage_section(plan):
    report = coverage_report(plan)
    if "changed_coverage" not in plan.opted:
        if report is not None:
            plan.notes.append("a coverage report (%s) is in the tree; changed-line coverage is attached only when asked: "
                              "`--add --with changed-coverage` (it then runs with gate.py --postflight)." % report)
        return None
    if report is None:
        plan.notes.append("no coverage report found (lcov.info or a Cobertura XML), so changed-line coverage was "
                          "not attached: have the tests write one, then run attach again (tier 2).")
        return None
    section = {"report": report, "minimum": 0.8, "min_lines": 20}
    if plan.copies:
        section["exclude"] = ["%s/*" % d for d in plan.copies]
    return section


TESTS_TIMEOUT = 600   # seconds attach waits for the project's tests on day one
NPM_PLACEHOLDER = "no test specified"   # what `npm init` puts in an empty test script
LOCKFILE_MANAGERS = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), ("bun.lock", "bun"))
ROOT_TEST_COMMANDS = (("Cargo.toml", "cargo test --no-fail-fast", "cargo"), ("go.mod", "go test ./...", "go"),
                      ("Package.swift", "swift test", "swift"),
                      ("*.sln", "dotnet test", "dotnet"), ("*.slnx", "dotnet test", "dotnet"), ("*.csproj", "dotnet test", "dotnet"))
PYTEST_MARKERS = (("pyproject.toml", "[tool.pytest"), ("setup.cfg", "[tool:pytest]"), ("tox.ini", "[pytest]"))


def package_scripts(root):
    try:
        with open(os.path.join(root, "package.json")) as handle:
            scripts = json.load(handle).get("scripts")
    except (OSError, ValueError, AttributeError):
        return {}
    return scripts if isinstance(scripts, dict) else {}


def pytest_configured(root):
    if any(os.path.isfile(os.path.join(root, name)) for name in ("pytest.ini", "conftest.py")):
        return True
    return any(marker in _read_if_exists(os.path.join(root, name)) for name, marker in PYTEST_MARKERS)


def _has(root, *names):
    return any(glob.glob(os.path.join(root, name)) for name in names)


def jvm_test_command(root):
    """Gradle or Maven, through the project's own wrapper when it carries one: the wrapper pins the version."""
    if _has(root, "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"):
        return ("./gradlew test", "java") if _has(root, "gradlew") else ("gradle test", "gradle")
    if _has(root, "pom.xml"):
        return ("./mvnw -q test", "java") if _has(root, "mvnw") else ("mvn -q test", "mvn")
    return None


def php_test_command(root):
    """Composer's `test` script when the project names one, else PHPUnit by its config."""
    try:
        with open(os.path.join(root, "composer.json")) as handle:
            scripts = json.load(handle).get("scripts")
    except (OSError, ValueError, AttributeError):
        scripts = None
    if isinstance(scripts, dict) and "test" in scripts:
        return "composer test", "composer"
    if _has(root, "phpunit.xml", "phpunit.xml.dist"):
        return "vendor/bin/phpunit", "php"
    return None


def pytest_command(root):
    """pytest through the project's own virtual environment when it has one at the root: the system
    interpreter does not hold the project's dependencies, and reads their absence as a failing suite."""
    if not pytest_configured(root):
        return None
    for venv in (".venv", "venv"):
        if os.path.isfile(os.path.join(root, venv, "bin", "python")):
            return "%s/bin/python -m pytest -q" % venv, "python3"
    return "python3 -m pytest -q", "python3"


def node_test_command(root):
    script = package_scripts(root).get("test")
    if not isinstance(script, str) or NPM_PLACEHOLDER in script:
        return None
    manager = next((m for lock, m in LOCKFILE_MANAGERS if os.path.isfile(os.path.join(root, lock))), "npm")
    return "%s test" % manager, manager


def marked_test_command(root):
    """The toolchains one file at the root names: Cargo, Go, SwiftPM, .NET."""
    for marker, command, tool in ROOT_TEST_COMMANDS:
        if _has(root, marker):
            return command, tool
    return None


def rspec_command(root):
    return ("bundle exec rspec", "bundle") if _has(root, "Gemfile") and os.path.isdir(os.path.join(root, "spec")) else None


TEST_COMMAND_FINDERS = (node_test_command, marked_test_command, jvm_test_command, php_test_command, rspec_command, pytest_command)


def test_command(root):
    """(the command that runs the project's tests, the tool it needs) from what sits at the
    root — a package.json test script through the lockfile's manager, Cargo.toml, go.mod,
    Package.swift, a .NET solution or project, a Gradle or Maven build, Composer or PHPUnit,
    a Gemfile beside `spec/`, a pytest config — or None when nothing there says how."""
    return next((found for found in (finder(root) for finder in TEST_COMMAND_FINDERS) if found), None)


def _tests_run(plan, command, limit):
    """(exit code, seconds) of the tests run once at the root; the code is None past `limit` seconds."""
    started = time.time()
    try:
        proc = subprocess.run(["sh", "-c", command], cwd=plan.root, capture_output=True, text=True, timeout=max(limit, 1),
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, time.time() - started
    return proc.returncode, time.time() - started


def cargo_members(root):
    """The packages of the Cargo workspace at `root`, by name; none when cargo cannot say."""
    try:
        proc = subprocess.run(["cargo", "metadata", "--no-deps", "--format-version", "1"], cwd=root, capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)
        return sorted(package["name"] for package in json.loads(proc.stdout)["packages"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return []


def members_sorted(plan, command, members):
    """(members whose tests pass alone today, those whose tests fail), or None when the time
    attach gives the tests runs out first."""
    left, sorted_out = TESTS_TIMEOUT, {True: [], False: []}
    for name in members:
        code, took = _tests_run(plan, "%s -p %s" % (command, name), left)
        left -= took
        if code is None:
            return None
        sorted_out[code == 0].append(name)
    return sorted_out[True], sorted_out[False]


def passing_members(plan, command):
    """A workspace whose tests fail as a whole may fail in one package only: one that needs a
    service of its own, say. (the command over the packages whose tests pass alone today, the
    packages left out), or None when that is none of them, all of them, or cannot be learned in
    the time attach gives the tests."""
    members = cargo_members(plan.root) if command.startswith("cargo ") else []
    found = members_sorted(plan, command, members) if len(members) > 1 else None
    if not found or not all(found):
        return None
    passing, failing = found
    return "%s %s" % (command, " ".join("-p %s" % name for name in passing)), failing


def tests_entry(command, tool):
    """The `commands` entry for the tests. A suite that fails is run once more before the gate
    says so: one test that fails only sometimes would otherwise send an agent after a failure
    that is not its own."""
    return {"name": "tests", "run": command, "needs": [tool], "retries": 1}


def tests_section(plan):
    """A `commands` entry running the project's tests, so a change that breaks the build or a
    test fails the gate like any other. It is attached only when the tests pass today, which
    attach runs them once to learn: a suite red on day one would hand the agent a failure it
    did not cause at every stop."""
    found = test_command(plan.root)
    if found is None:
        return None
    command, tool = found
    later = "add %s to \"commands\" in quality.json" % json.dumps(tests_entry(command, tool))
    if not plan.run_tests:
        plan.notes.append("--no-tests: `%s` was neither run nor attached; to gate on it, %s." % (command, later))
        return None
    if plan.dry_run:
        plan.notes.append("would run `%s` once, and attach it as the tests gate if it passes." % command)
        return None
    if not shutil.which(tool):
        plan.notes.append("%s is not installed, so the tests (`%s`) were not attached: install it, then %s." % (tool, command, later))
        return None
    return tests_tried(plan, command, tool, later)


def tests_tried(plan, command, tool, later):
    """Run the tests once and attach them, whole or the part of a workspace that passes; else say why not."""
    code, took = _tests_run(plan, command, TESTS_TIMEOUT)
    if code is None:
        plan.notes.append("the tests (`%s`) ran over %d minutes, too long for every agent stop, so they were not attached: "
                          "%s with \"postflight\": true to run them with --postflight." % (command, TESTS_TIMEOUT // 60, later))
        return None
    if code:
        narrower = passing_members(plan, command)
        if narrower is None:
            plan.notes.append("the tests fail today (`%s` exited %d), so they were not attached: once they pass, %s."
                              % (command, code, later))
            return None
        whole, (command, failing) = command, narrower
        plan.notes.append("the tests fail today as a whole (`%s` exited %d), in %s; the rest pass and now run at every agent "
                          "stop as `%s`. Once all pass, put `%s` in that entry." % (whole, code, ", ".join(failing), command, whole))
        return [tests_entry(command, tool)]
    plan.notes.append("the tests (`%s`) passed in %ds and now run at every agent stop, once more if they fail (\"retries\"); "
                      "\"postflight\": true on their entry runs them only with --postflight." % (command, round(took)))
    return [tests_entry(command, tool)]


# ---------------------------------------------------------------- the project's own linter and formatter

RULES_GATE = "project-rules"
RULES_RUN = "python3 quality/bin/project-rules.py"
RUFF_CONFIGS = ("ruff.toml", ".ruff.toml")
RUFF_RULES = (("ruff-check", "lint"), ("ruff-format", "format"))   # project-rules.py's name for each, and the word for it
VENVS = (".venv", "venv")
TOML_TABLE_RE = re.compile(r"\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
RUFF_TOP_LINT_RE = re.compile(r"^\s*(?:lint\b|(?:extend-)?select\b|ignore\b|per-file-ignores\b)", re.M)
RUFF_TOP_FORMAT_RE = re.compile(r"^\s*format\b", re.M)
HOOK_LINT_RE = re.compile(r"^\s*-?\s*id:\s*ruff(?:-check)?\s*(?:#.*)?$", re.M)
HOOK_FORMAT_RE = re.compile(r"^\s*-?\s*id:\s*ruff-format\s*(?:#.*)?$", re.M)


def _under(name, prefix):
    """A table's name below `prefix` ("" for the prefix itself); None when it is not under it."""
    if not prefix or name == prefix:
        return name if not prefix else ""
    return name[len(prefix) + 1:] if name.startswith(prefix + ".") else None


def toml_tables(text, prefix=""):
    """{table name below `prefix`: its lines} of a TOML text, read by its headers alone —
    enough to see which of a tool's tables a project wrote, with no parser to install."""
    tables, current = {}, (None if prefix else "")
    for line in text.splitlines():
        header = TOML_TABLE_RE.match(line)
        if header:
            current = _under(header.group(1).strip(), prefix)
        if current is not None:
            tables.setdefault(current, [])
            tables[current] += [] if header else [line]
    return {name: "\n".join(lines) for name, lines in tables.items()}


def ruff_tables(root):
    """({ruff table: its lines} from pyproject.toml and any ruff.toml, whether the project has a ruff configuration at all)."""
    tables = toml_tables(_read_if_exists(os.path.join(root, "pyproject.toml")), "tool.ruff")
    own = [name for name in RUFF_CONFIGS if os.path.isfile(os.path.join(root, name))]
    for name in own:
        tables.update(toml_tables(_read_if_exists(os.path.join(root, name))))
    return tables, bool(tables or own)


def _seen(*searches):
    return any(pattern.search(text) for pattern, text in searches)


def ruff_rules(root):
    """(ruff's lint is the project's rule, ruff's format is) from what the project wrote:
    `[tool.ruff…]` in pyproject.toml, a ruff.toml, or a ruff hook in its pre-commit config.
    Format needs a format table or the ruff-format hook. Lint needs a lint table, a selection
    of rules or the ruff hook — or a ruff configuration that says nothing of format, which
    is what the lint study counted as a project that lints."""
    tables, configured = ruff_tables(root)
    hooks, top = _read_if_exists(os.path.join(root, ".pre-commit-config.yaml")), tables.get("", "")
    formats = "format" in tables or _seen((RUFF_TOP_FORMAT_RE, top), (HOOK_FORMAT_RE, hooks))
    lints = any(name.startswith("lint") for name in tables) or _seen((RUFF_TOP_LINT_RE, top), (HOOK_LINT_RE, hooks))
    return lints or (configured and not formats), formats


def ruff_refusal(plan, entry, what):
    """Why the ruff entry is not written — ruff is not installed, this is a dry run, or ruff
    could not judge one file of the tree both ways (project-rules.py --probe) — else None."""
    later = "add %s to \"commands\" in quality.json" % json.dumps(entry)
    if "needs" in entry and not shutil.which("ruff"):
        return ("the project configures ruff, but ruff is not installed here, so its %s were not attached: "
                "install the version the project uses, then attach.py --add, or %s." % (what, later))
    if plan.dry_run:
        return "would attach the project's own ruff (%s) as the %s gate, if it runs." % (what, RULES_GATE)
    probe = [sys.executable, os.path.join(HERE, "project-rules.py"), *entry["run"].split()[2:], "--probe",
             "--config", os.path.join(plan.root, "quality.json")]
    proc = subprocess.run(probe, cwd=plan.root, capture_output=True, text=True)
    if proc.returncode != 0:
        return ("the project's ruff could not judge a file here, so its %s were not attached (%s): once it runs, %s."
                % (what, (proc.stdout + proc.stderr).strip()[:300], later))
    return None


def venv_ruff(root):
    """The ruff in the project's own virtual environment, when it has one."""
    found = [os.path.join(root, venv, "bin", "ruff") for venv in VENVS]
    return next((path for path in found if os.access(path, os.X_OK)), None)


def ruff_entry(plan):
    """A `commands` entry holding the changed files to the project's own ruff: what a change
    adds fails, what the tree already carries does not (bin/project-rules.py). Written only
    when the project configures ruff and ruff runs here — the project's .venv first, else
    the PATH, which the entry then names as a need; attach installs nothing."""
    kept = dict(pair for pair, on in zip(RUFF_RULES, ruff_rules(plan.root)) if on)
    if not kept:
        return None
    what = " and ".join(kept.values())
    entry = {"name": RULES_GATE, "run": "%s %s" % (RULES_RUN, " ".join(kept))}
    if not venv_ruff(plan.root):
        entry["needs"] = ["ruff"]
    refusal = ruff_refusal(plan, entry, what)
    if refusal:
        plan.notes.append(refusal)
        return None
    plan.notes.append("the project's own ruff (%s) now runs at every agent stop over the files a change touches; "
                      "only what the change adds fails, not what the tree already carries." % what)
    return entry


RUSTFMT_CONFIGS = ("rustfmt.toml", ".rustfmt.toml")
RUSTFMT_TIMEOUT = 120


def _exits(command, root, timeout=RUSTFMT_TIMEOUT):
    try:
        return subprocess.run(command, cwd=root, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout).returncode
    except (OSError, subprocess.TimeoutExpired):
        return -1


def rustfmt_refusal(plan, entry):
    """Why the rustfmt entry is not written — nobody asked for it, this is a dry run, cargo fmt
    does not run here, or the tree does not pass it today — else None."""
    later = "add %s to \"commands\" in quality.json" % json.dumps(entry)
    if "rust-format" not in plan.opted:
        return ("the project keeps a rustfmt.toml; `%s` is attached only when asked: attach.py --add --with rust-format "
                "(no study has yet put it in front of an agent)." % entry["run"])
    if plan.dry_run:
        return "would run `%s` once, and attach it as a gate if the tree passes it." % entry["run"]
    if not shutil.which("cargo") or _exits(["cargo", "fmt", "--version"], plan.root) != 0:
        return "the project keeps a rustfmt.toml, but `cargo fmt` does not run here, so it was not attached: install rustfmt, then %s." % later
    if _exits(entry["run"].split(), plan.root) != 0:
        return "`%s` does not pass today, so it was not attached: once the tree is formatted, %s." % (entry["run"], later)
    return None


def rustfmt_entry(plan):
    """`cargo fmt --all --check` as a `commands` entry, for a crate that keeps a rustfmt.toml —
    only with `--with rust-format` (OPT_IN), and only when the tree passes it today, so
    whatever fails later is what a change added. rustfmt reads sources and runs none of the
    project's code."""
    if not os.path.isfile(os.path.join(plan.root, "Cargo.toml")) or not any(os.path.isfile(os.path.join(plan.root, n)) for n in RUSTFMT_CONFIGS):
        return None
    entry = {"name": "rust-format", "run": "cargo fmt --all --check", "needs": ["cargo"]}
    refusal = rustfmt_refusal(plan, entry)
    plan.notes.append(refusal or "the project's rustfmt (`%s`) passes today and now runs at every agent stop." % entry["run"])
    return None if refusal else entry


CHECK_SCRIPTS = ("lint", "typecheck", "validate", "check", "verify")   # a project's own checks, by the names projects give them
MAKE_TARGET_RE = re.compile(r"^(%s):" % "|".join(CHECK_SCRIPTS), re.M)


def check_entries(root):
    """A `commands` entry for each check the project names: package.json scripts, then Makefile targets."""
    scripts = package_scripts(root)
    manager = next((m for lock, m in LOCKFILE_MANAGERS if os.path.isfile(os.path.join(root, lock))), "npm")
    entries = [{"name": name, "run": "%s run %s" % (manager, name), "needs": [manager]} for name in CHECK_SCRIPTS if isinstance(scripts.get(name), str)]
    targets = MAKE_TARGET_RE.findall(_read_if_exists(os.path.join(root, "Makefile")) or "")
    return entries + [{"name": name, "run": "make %s" % name, "needs": ["make"]} for name in dict.fromkeys(targets) if name not in scripts]


def note_check_scripts(plan):
    """A `lint`, `typecheck`, `validate`, `check` or `verify` script or Makefile target is the
    project's own rule too (a linter, a schema or manifest validator), but whether it passes
    today is only learnt by running it, and attach runs none of a project's scripts but its tests."""
    for entry in check_entries(plan.root):
        if entry["run"] in plan.wired_runs:
            continue
        where = "the Makefile has a `%s` target" if entry["needs"] == ["make"] else "package.json has a `%s` script"
        plan.notes.append("%s; attach did not run it, so it is not a gate: if it passes today, add %s to \"commands\" in quality.json."
                          % (where % entry["name"], json.dumps(entry)))


def project_rules_off(plan):
    plan.notes.append("--no-project-rules: the project's own linter and formatter were neither looked for nor attached.")


# What marks a project's linter as already wired, in the `run` of a `commands` entry it has.
SELF_DECIDED = "\n"   # a mark no `run` holds: the maker reads plan.wired_runs and decides entry by entry
PROJECT_RULES = ((ruff_entry, "ruff"), (rustfmt_entry, "cargo fmt"), (note_check_scripts, SELF_DECIDED))
RULE_MAKERS = {True: PROJECT_RULES, False: ((project_rules_off, "--no-project-rules"),)}   # by plan.project_rules


def commands_section(plan, have):
    """The `commands` list: the project's own linter and formatter, then its tests. `have` is
    the list a config already holds, if it holds one: its tests are not run again, and a
    linter one of its entries already runs is not attached a second time."""
    have = have or ()
    runs = " ".join(str(entry.get("run")) for entry in have)
    plan.wired_runs = runs
    entries = list(filter(None, [make(plan) for make, mark in RULE_MAKERS[plan.project_rules] if mark not in runs]))
    tests = [] if have else tests_section(plan) or []
    return entries + tests or None


def unwired_note(plan, existing):
    """A config that is kept is not changed; a linter the project configures and no gate
    runs is said, with the command that wires it."""
    runs = " ".join(str(entry.get("run")) for entry in existing.get("commands") or [])
    if plan.project_rules and "ruff" not in runs and any(ruff_rules(plan.root)):
        plan.notes.append("the project configures ruff and no gate runs it: attach.py --add wires its lint and format "
                          "in as a gate over the files a change touches (new findings only).")


BLOCK_WORDS = len(AGENT_BLOCK.split())


def agent_doc(root):
    """The file the agent block goes into: CLAUDE.md or AGENTS.md when present, else CLAUDE.md."""
    return next((d for d in ("CLAUDE.md", "AGENTS.md") if os.path.isfile(os.path.join(root, d))), "CLAUDE.md")


def block_words_pending(root):
    """How many words the agent block will add to its document — 0 when it is already there."""
    return 0 if AGENT_BLOCK_MARKER in _read_if_exists(os.path.join(root, agent_doc(root))) else BLOCK_WORDS


def doc_ceiling(plan, doc):
    """A document's ceiling from today's words — the agent block attach is about to append
    counted in, so attach's own edit cannot trip the gate it installs."""
    words = _words(os.path.join(plan.root, doc))
    if _same_file(plan.root, doc, agent_doc(plan.root)):
        words += block_words_pending(plan.root)
    return ceiling_for(words)


def _same_file(root, doc, other):
    """Whether two documents are one file: `CLAUDE.md` is often a link to `AGENTS.md`, and
    the block appended through one is words in the other."""
    return os.path.realpath(os.path.join(root, doc)) == os.path.realpath(os.path.join(root, other))


def xcode_projects(root):
    """Repo-relative project.pbxproj paths of every .xcodeproj in the tree."""
    out = []
    for dirpath, dirnames, _files in os.walk(root):
        dirnames[:] = _kept(dirnames)
        for d in dirnames:
            pbx = os.path.join(dirpath, d, "project.pbxproj")
            if d.endswith(".xcodeproj") and os.path.isfile(pbx):
                out.append(os.path.relpath(pbx, root))
    return out


def manifests_section(plan):
    """A `manifests` entry per Xcode project in the tree, over the test roots beside it —
    a generated project that omits a new test file is the silent kind of failure."""
    roots = [r for r in plan.test_roots if r.endswith("Tests")]
    entries = [_manifest_entry(plan, pbx, roots) for pbx in xcode_projects(plan.root)]
    return [e for e in entries if e] or None


MANIFEST_DAY_ONE = "not in the project on the day cleat was attached"


def _unnamed_under(plan, root, manifest_text):
    """The Swift files under a root the project does not name, or None when it names under
    half of them: such a root is not listed file by file (a Swift package's tests, a folder
    Xcode keeps in sync), and holding it to the project would fail every file in it."""
    files = list(patterns.files([os.path.join(plan.root, root)], (".swift",), set()))
    missing = [os.path.relpath(f, plan.root) for f in files if os.path.basename(f) not in manifest_text]
    return missing if 2 * len(missing) < len(files) else None


def _manifest_entry(plan, pbx, roots):
    """The entry for one Xcode project: the test roots whose files it lists, with the files
    under them it does not name today as exempt, so the gate starts green."""
    text = _read_if_exists(os.path.join(plan.root, pbx))
    unnamed = {root: _unnamed_under(plan, root, text) for root in roots}
    kept = [root for root in roots if unnamed[root] is not None]
    exempt = {rel: MANIFEST_DAY_ONE for root in kept for rel in unnamed[root]}
    entry = dict({"file": pbx, "roots": kept, "extensions": [".swift"]}, **({"exempt": exempt} if exempt else {}))
    return entry if kept else None


def config_for(plan, have):
    """The tier 0 quality.json (plus complexity when lizard is installed, plus the project's
    own linter and its tests as `commands`, plus the OPT_IN sections asked for) for what the
    survey found; a section in `have`, the config already held ({} for none), is not worked
    out (the tests not run), and of `commands` only the entries it lacks are."""
    languages = list(plan.languages)
    config = {"project": os.path.basename(os.path.abspath(plan.root))}
    if plan.docs:
        config["doc_size"] = [{"file": d, "ceiling": doc_ceiling(plan, d)} for d in plan.docs]
    if languages:
        skip = ["quality"] + plan.copies
        config["escapes"] = {"roots": ["."], "languages": languages, "skip_dirs": skip,
                             "tests": test_globs(plan), "baseline": "quality/escapes-baseline.json"}
        config["duplication"] = {"roots": ["."], "languages": languages, "skip_dirs": skip,
                                 "exclude": test_globs(plan) + BUILD_MANIFESTS, "min_lines": 6,
                                 "baseline": "quality/duplication-baseline.json"}
        if source_sets(plan):
            config["duplication"]["variants"] = [SOURCE_SET]
        config["exclusions"] = {"skip_dirs": skip, "baseline": "quality/exclusions-baseline.json"}
    sections = (("hygiene", lambda: hygiene_section(plan, languages)), ("complexity", lambda: complexity_section(plan, languages)),
                ("changed_coverage", lambda: changed_coverage_section(plan)), ("manifests", lambda: manifests_section(plan)),
                ("commands", lambda: commands_section(plan, have.get("commands"))))
    settled = set(have) - {"commands"}
    for key, make in sections:
        section = None if key in settled else make()
        if section is not None:
            config[key] = section
    return config


def _words(path):
    with open(path, errors="replace") as handle:
        return len(handle.read().split())


# ---------------------------------------------------------------- writing

def write_text(plan, rel, text, dry_run, force=False):
    path = os.path.join(plan.root, rel)
    if os.path.exists(path) and not force:
        plan.say(rel, "kept (already there)")
        return False
    plan.say(rel, "written")
    if not dry_run:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
    return True


TEMPLATE_IGNORE = shutil.ignore_patterns("__pycache__", ".DS_Store", "*-baseline.json", "REFACTOR.md", ".running", ".events.jsonl")
# What --refresh replaces: the template's own files. Everything else under quality/ is the project's.
TEMPLATE_PARTS = ("bin", "tests", "README.md", "STRATEGY.md", "quality.example.json", "reference.json",
                  "reference-repos.json")


class Busy(Exception):
    """A gate or a suite is running from the copy --refresh would replace."""


# Template files cleat retired. A file by one of these names in a vendored copy is the
# old template file — unless it says otherwise: a project that keeps the name as its own
# wrapper (the name is wired into its tooling) marks the file with KEEP_MARKER.
RETIRED_TEMPLATE_FILES = {"check-complexity.sh", "check-complexity-lizard.py", "lizard_reader.py", "check-features-map.py"}
KEEP_MARKER = "Not part of cleat's template"


def _project_owned(path, shipped):
    """Whether a file in a vendored bin/ or tests/ is the project's own — not one the
    template ships now, and not one it used to ship (unless marked as kept)."""
    name = os.path.basename(path)
    if name in shipped or name == "__pycache__":
        return False
    if name not in RETIRED_TEMPLATE_FILES:
        return True
    with open(path, errors="replace") as handle:
        return KEEP_MARKER in handle.read(4000)


def _refresh_dir(plan, src, dst):
    """Replace the template's files in a vendored directory, keep the project's own,
    drop the template's retired ones."""
    shipped = set(os.listdir(src))
    kept, dropped = [], []
    for name in sorted(os.listdir(dst)):
        path = os.path.join(dst, name)
        if name in shipped:
            continue
        if _project_owned(path, shipped):
            kept.append(name)
        else:
            dropped.append(name)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    shutil.copytree(src, dst, ignore=TEMPLATE_IGNORE, dirs_exist_ok=True)
    rel = os.path.relpath(dst, plan.root)
    if kept:
        plan.say(rel, "kept the project's own: " + ", ".join(kept))
    if dropped:
        plan.say(rel, "dropped what the template retired: " + ", ".join(dropped))


def _replace_part(plan, source, target, part):
    src, dst = os.path.join(source, part), os.path.join(target, part)
    if not os.path.exists(src):
        return
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
        _refresh_dir(plan, src, dst)
        return
    shutil.copy2(src, dst)


def refresh(plan, source, target, dry_run):
    """Replace the template's parts of an existing quality/ with this checkout's — unless a
    gate or a suite is running from it right now (--force replaces them anyway)."""
    running = runlock.active(target)
    if running and not plan.force:
        raise Busy("quality/ is in use — %s; a refresh would replace the files it is running. Wait for it, "
                   "or --force to replace them anyway." % ", ".join("%s (pid %d)" % (label, pid) for pid, label in running))
    if running:
        plan.notes.append("--force: replaced quality/ while %d process(es) were running from it" % len(running))
    plan.say("quality/", "refreshed from %s (%s replaced; the rest kept)" % (source, ", ".join(TEMPLATE_PARTS)))
    if not dry_run:
        for part in TEMPLATE_PARTS:
            _replace_part(plan, source, target, part)


def vendor(plan, dry_run, do_refresh=False):
    """Copy the template's quality/ directory into the project when it is not there;
    with --refresh, replace the template's parts of one that is."""
    source = os.path.dirname(HERE)
    target = os.path.join(plan.root, "quality")
    if os.path.realpath(source) == os.path.realpath(target):
        return
    if not os.path.isdir(target):
        plan.say("quality/", "copied from %s" % source)
        if not dry_run:
            shutil.copytree(source, target, ignore=TEMPLATE_IGNORE)
    elif do_refresh:
        refresh(plan, source, target, dry_run)
    else:
        plan.say("quality/", "kept (already there — --refresh replaces the template's files)")


# The gate script, resolved from the project's git top level rather than the
# working directory: a hook runs in the tool shell's current directory, which
# keeps the agent's last `cd`, and a relative path then fails to start — and
# Claude Code reads a hook that failed to start as a denial of the call. Seen
# as "permission denied" on every Bash, Edit and Write in two projects' agent
# runs on 2026-09-05. CLAUDE_PROJECT_DIR is what Claude Code hands every hook;
# the git top level covers a session started in a subdirectory of it.
GATE_IN_HOOK = ('python3 "$(git -C "${CLAUDE_PROJECT_DIR:-.}" rev-parse --show-toplevel 2>/dev/null '
                '|| printf %s "${CLAUDE_PROJECT_DIR:-.}")/quality/bin/gate.py"')

GUARDED_TOOLS = ("Bash", "Edit", "Write")


INTERPRETERS = ("python", "python3")


def invoked(command, mode):
    """Whether `command` runs gate.py in `mode`: as a command of its own, or after `;`, `&&`,
    a newline, `then` or `do` — a PATH prefix, an existence guard or a subshell-anchored
    path around it still counts. Not after `||` (it would run only once the guard had
    failed), not as the argument of echo, not in a comment, not inside a subshell: a
    string that only mentions the gate must not pass for a hook that runs it."""
    for segment in shell.Scan(command).segments:
        if segment["after"] != "||" and segment["depth"] == 1 and runs_gate("".join(segment["chars"]), mode):
            return True
    return False


def runs_gate(text, mode):
    """Whether one simple command is `gate.py <mode>`, run directly or through python."""
    program, words = shell.command_word(text), shell.words(text)
    at = next((i for i, word in enumerate(words) if os.path.basename(word) == program), None)
    if program == "" or at is None:
        return False
    arguments = gate_arguments(program, words[at + 1:])
    return arguments is not None and mode in arguments


def gate_arguments(program, arguments):
    """The arguments handed to gate.py when `program` runs it — directly, or through python
    with the script as the first argument; None when what runs is not gate.py."""
    if program.endswith("gate.py"):
        return arguments
    if program in INTERPRETERS and arguments and arguments[0].endswith("gate.py"):
        return arguments[1:]
    return None


def covers(entry, tools):
    """Whether a hook entry's matcher reaches every tool in `tools` (no matcher: every tool)."""
    matcher = entry.get("matcher")
    return not tools or not matcher or all(t in matcher.split("|") for t in tools)


def wired(entries, mode, tools=()):
    """The command of the hook entry that already runs gate.py in `mode` (and, for a
    matcher-bearing event, matches every tool in `tools`); None when none does."""
    for entry in entries:
        if not covers(entry, tools):
            continue
        for hook in entry.get("hooks", []):
            if invoked(hook.get("command") or "", mode):
                return hook["command"]
    return None


def merge_settings(plan, dry_run):
    """Add the Stop and PreToolUse hooks to .claude/settings.json, keeping what is there. A
    hook that already runs gate.py in that mode counts as wired however the project wrapped
    it (a PATH prefix, an existence guard, another path spelling): attach never appends a
    second, and names the command it trusted so a person can see what it took for the gate."""
    rel = os.path.join(".claude", "settings.json")
    path = os.path.join(plan.root, rel)
    settings = json.loads(_read_if_exists(path) or "{}")
    hooks = settings.setdefault("hooks", {})
    wanted = (("Stop", "--hook", (), {"hooks": [{"type": "command", "command": GATE_IN_HOOK + " --hook --changed"}]}),
              ("PreToolUse", "--guard", GUARDED_TOOLS,
               {"matcher": "Bash|Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": GATE_IN_HOOK + " --guard"}]}))
    added, trusted = [], []
    for event, mode, tools, entry in wanted:
        existing = hooks.setdefault(event, [])
        command = wired(existing, mode, tools)
        if command is None:
            existing.append(entry)
            added.append(event)
        else:
            trusted.append("%s: `%s`" % (event, command))
    if not added:
        plan.say(rel, "kept (hooks already wired — %s)" % "; ".join(trusted))
        return
    plan.say(rel, "%s hook%s added" % (" and ".join(added), "s" if len(added) > 1 else "") if os.path.isfile(path) else "written")
    if not dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            json.dump(settings, handle, indent=2)
            handle.write("\n")


def _read_if_exists(path):
    if not os.path.isfile(path):
        return ""
    with open(path) as handle:
        return handle.read()


def append_agent_block(plan, dry_run):
    """The instructions block, once, in CLAUDE.md or AGENTS.md — CLAUDE.md is created when
    neither exists. Returns the document's name when the block was appended."""
    target = agent_doc(plan.root)
    path = os.path.join(plan.root, target)
    existing = _read_if_exists(path)
    if AGENT_BLOCK_MARKER in existing:
        plan.say(target, "kept (block already there)")
        return None
    plan.say(target, "block appended" if existing else "written")
    if not dry_run:
        with open(path, "a") as handle:
            handle.write(("\n" if existing and not existing.endswith("\n") else "") + AGENT_BLOCK)
    return target


def save_config(config_path, config, dry_run):
    if not dry_run:
        with open(config_path, "w") as handle:
            json.dump(config, handle, indent=2)
            handle.write("\n")


def raise_ceiling_for_block(plan, config, config_path, doc, dry_run):
    """An existing doc_size entry for the document the block went into is raised by the
    block's words in the same write, and the report says so — attach's edit must not be
    the first thing its own gate fails on."""
    for entry in config.get("doc_size", []):
        name = entry.get("file", "")
        if _same_file(plan.root, name, doc) and _words(os.path.join(plan.root, name)) > int(entry.get("ceiling", 0)):
            entry["ceiling"] = int(entry["ceiling"]) + BLOCK_WORDS
            plan.say("quality.json", "doc_size: %s ceiling raised by %d for the cleat block" % (name, BLOCK_WORDS))
            save_config(config_path, config, dry_run)


PRE_PUSH = """#!/bin/sh
# cleat: the quality gates before code leaves the machine. Weaker than CI (--no-verify
# exists) but seconds long, for whoever works without an agent harness.
exec python3 quality/bin/gate.py
"""


def write_git_hook(plan, dry_run):
    """A pre-push hook running the gates, when the project is a git repository and no
    hook of someone else's is already there."""
    hooks = os.path.join(plan.root, ".git", "hooks")
    if not os.path.isdir(os.path.join(plan.root, ".git")):
        plan.notes.append("--git-hooks: not a git repository, so no pre-push hook was written")
        return
    path = os.path.join(hooks, "pre-push")
    existing = _read_if_exists(path)
    if existing and "cleat" not in existing:
        plan.say(".git/hooks/pre-push", "kept (a hook of yours is already there — add `python3 quality/bin/gate.py` to it)")
        return
    plan.say(".git/hooks/pre-push", "kept (already cleat's)" if existing else "written")
    if not dry_run and not existing:
        os.makedirs(hooks, exist_ok=True)
        with open(path, "w") as handle:
            handle.write(PRE_PUSH)
        os.chmod(path, 0o755)


def origin_repo(root):
    """`owner/name` from the origin remote's GitHub path, or None."""
    proc = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True)
    match = re.search(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?$", proc.stdout.strip()) if proc.returncode == 0 else None
    return "%s/%s" % (match.group(1), match.group(2)) if match else None


RULESET = """{
  "name": "cleat", "target": "branch", "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "bypass_actors": [],
  "rules": [
    {"type": "pull_request", "parameters": {"required_approving_review_count": 1, "require_code_owner_review": true,
      "dismiss_stale_reviews_on_push": true, "require_last_push_approval": true, "required_review_thread_resolution": false}},
    {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": true,
      "required_status_checks": [{"context": "%(check)s"}]}},
    {"type": "non_fast_forward"},
    {"type": "deletion"}
  ]
}"""
CHECK_NAME = "gates"   # the job name in the generated workflow, which is the status check's context


def ruleset_command(root):
    """The `gh api` call that makes the CI check required on the default branch, with
    code-owner review and no bypass — filled in for this repository."""
    repo = origin_repo(root) or "OWNER/REPO"
    return "gh api -X POST repos/%s/rulesets --input - <<'EOF'\n%s\nEOF" % (repo, RULESET % {"check": CHECK_NAME})


def owner_handle(root):
    """`@owner` from the origin remote's GitHub path, else a placeholder to fill in."""
    proc = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True)
    match = re.search(r"github\.com[:/]([^/]+)/", proc.stdout) if proc.returncode == 0 else None
    return "@" + match.group(1) if match else "@OWNER  # ← your GitHub handle or team"


def write_baselines(plan, config, dry_run, only=None):
    """Run each baselined gate's --write-baseline, so day one is green — for every
    baselined section in `config`, or only those named in `only`."""
    # exclusions first: once that baseline names the generated files, no gate reads
    # them, and a baseline written before it would hold entries that match nothing
    baselined = (("exclusions", "check-exclusions.py"), ("escapes", "check-escapes.py"),
                 ("duplication", "check-duplication.py"), ("complexity", "check-complexity.py"))
    for section, script in baselined:
        if section not in config or (only is not None and section not in only):
            continue
        rel = config[section]["baseline"]
        plan.say(rel, "written (today's debt, accepted once)")
        if dry_run:
            continue
        proc = subprocess.run([sys.executable, os.path.join(plan.root, "quality", "bin", script), "--write-baseline",
                               "--config", os.path.join(plan.root, "quality.json")], capture_output=True, text=True)
        if proc.returncode != 0:
            plan.notes.append("%s could not write its baseline: %s" % (script, (proc.stdout + proc.stderr).strip()))


def more_commands(existing, generated):
    """`commands` is the one section added to: the entries attach would write that the
    list lacks go in front of it. {} when the config has no list or nothing is lacking."""
    if not existing.get("commands") or not generated.get("commands"):
        return {}
    return {"commands": generated["commands"] + list(existing["commands"])}


def add_sections(plan, existing, generated, config_path, dry_run):
    """The sections attach would write today that `existing` lacks, merged in and their
    baselines written; what is already there is not touched."""
    additions = {key: generated[key] for key in generated if key not in existing and key != "project"}
    additions.update(more_commands(existing, generated))
    if not additions:
        plan.say("quality.json", "kept (every gate attach would add is already there)")
        return existing
    merged = dict(existing, **additions)
    named = {"commands": "commands: " + ", ".join(entry["name"] for entry in generated.get("commands", []))}
    plan.say("quality.json", "added: " + ", ".join(named.get(key, key) for key in additions))
    save_config(config_path, merged, dry_run)
    write_baselines(plan, merged, dry_run, only=list(additions))
    return merged


RETIRED_COMPLEXITY_KEYS = ("cwd", "config")


def migrate_config(plan, existing, config_path, dry_run):
    """Rewrite what --refresh knows is retired: a `complexity` section in the old
    SwiftLint-native shape becomes the one gate's shape — from a `complexity_lizard`
    beside it when there is one, else as `tool: swiftlint` over the same sources with
    a baseline still to write."""
    old = existing.get("complexity")
    if not isinstance(old, dict) or not any(k in old for k in RETIRED_COMPLEXITY_KEYS):
        return existing
    migrated = dict(existing)
    if isinstance(existing.get("complexity_lizard"), dict):
        migrated["complexity"] = {"tool": "lizard", **existing["complexity_lizard"]}
        del migrated["complexity_lizard"]
        plan.say("quality.json", "complexity: the retired SwiftLint-native section replaced by complexity_lizard, under its new name")
    else:
        cwd = old.get("cwd", ".")
        sources = old.get("sources", [])
        migrated["complexity"] = {"tool": "swiftlint", "sources": [os.path.normpath(os.path.join(cwd, s)) for s in ([sources] if isinstance(sources, str) else sources)],
                                  "ceilings": {"cc": 8, "lines": 60}, "baseline": "quality/complexity-baseline.json"}
        plan.say("quality.json", "complexity: the retired SwiftLint-native section rewritten as tool: swiftlint")
        plan.notes.append("the SwiftLint baseline was in SwiftLint's own format: write the new one with "
                          "`quality/bin/check-complexity.py --write-baseline` (on a machine with swiftlint).")
    save_config(config_path, migrated, dry_run)
    return migrated


def _replaced_sections(config_path):
    """The sections of the quality.json --force is about to rewrite; none when there is no file to read."""
    try:
        with open(config_path) as handle:
            return list(json.load(handle))
    except (OSError, ValueError):
        return []


def note_dropped(plan, replaced, generated):
    """--force writes what attach writes today: a gate the old file had and the new one lacks
    stops running, and that is said, with how to ask for the ones attach writes on request."""
    dropped = [key for key in replaced if key not in generated]
    if dropped:
        asked = ["--with " + name for name, section in OPT_IN.items() if section in dropped]
        plan.notes.append("--force: the quality.json it replaced had %s, which the new one does not, so those gates no longer run%s."
                          % (", ".join(dropped), " (%s writes them again)" % " ".join(asked) if asked else ""))


def settle_config(plan, root, dry_run, force, add):
    """The quality.json the rest of attach works from: written fresh, kept, or added to."""
    config_path = os.path.join(root, "quality.json")
    if not os.path.isfile(config_path) or force:
        replaced = _replaced_sections(config_path)
        generated = config_for(plan, {})
        write_text(plan, "quality.json", json.dumps(generated, indent=2) + "\n", dry_run, force=True)
        write_baselines(plan, generated, dry_run)
        note_dropped(plan, replaced, generated)
        return generated
    with open(config_path) as handle:
        existing = json.load(handle)
    if plan.refreshing:
        existing = migrate_config(plan, existing, config_path, dry_run)
    if add:
        return add_sections(plan, existing, config_for(plan, have=existing), config_path, dry_run)
    plan.say("quality.json", "kept (already there — --add merges missing gates, --force rewrites it)")
    unwired_note(plan, existing)
    return existing


IGNORED = ("quality/.running/", "quality/.events.jsonl", ".cleat-gate-*.json")


def ignore_runtime_files(plan, dry_run):
    """The run registry, the event log and a `gates` entry's temporary config are runtime
    state, not policy: gitignored. The last is removed after each gate, but a run killed
    mid-way leaves it, and a clean-tree guard before a release would then refuse."""
    path = os.path.join(plan.root, ".gitignore")
    existing = _read_if_exists(path)
    missing = [entry for entry in IGNORED if entry not in existing.splitlines()]
    if not missing:
        plan.say(".gitignore", "kept (runtime files already ignored)")
        return
    plan.say(".gitignore", "added " + ", ".join(missing))
    if not dry_run:
        with open(path, "a") as handle:
            handle.write(("" if not existing or existing.endswith("\n") else "\n") + "\n".join(missing) + "\n")


def attach(root, dry_run, force, do_refresh=False, add=False, git_hooks=False, ci=False, run_tests=True, opted=(), project_rules=True):
    plan = Plan(root)
    plan.opted = {OPT_IN[name] for name in opted}
    plan.project_rules = project_rules
    plan.refreshing = do_refresh
    plan.force = force
    plan.dry_run = dry_run
    plan.run_tests = run_tests
    vendor(plan, dry_run, do_refresh)
    survey(plan)
    config = settle_config(plan, root, dry_run, force, add)
    merge_settings(plan, dry_run)
    ignore_runtime_files(plan, dry_run)
    appended = append_agent_block(plan, dry_run)
    if appended and not dry_run:
        raise_ceiling_for_block(plan, config, os.path.join(root, "quality.json"), appended, dry_run)
    if git_hooks:
        write_git_hook(plan, dry_run)
    if ci:
        write_text(plan, os.path.join(".github", "workflows", "cleat.yml"), CI_WORKFLOW % {"install": ci_installs(config)}, dry_run)
        write_text(plan, os.path.join(".github", "CODEOWNERS"), CODEOWNERS % {"owner": owner_handle(root)}, dry_run)
    plan.ci = ci
    return plan, config


def ci_installs(config):
    """The workflow steps that put a gate's tool on the runner: lizard for complexity, ruff for
    the project's own lint — the same ruff judges a file before and after, whichever version."""
    tools = (["lizard"] if "complexity" in config else []) + \
            (["ruff"] if any(entry.get("name") == RULES_GATE for entry in config.get("commands") or []) else [])
    return "      - run: pip install %s\n" % " ".join(tools) if tools else ""


def _found_lines(plan, config):
    lines = []
    if plan.languages:
        lines.append("languages: " + ", ".join("%s (%d files)" % kv for kv in plan.languages.items()))
    if plan.test_roots:
        lines.append("test trees: " + ", ".join(plan.test_roots))
    gates = [k for k in ("doc_size", "hygiene", "escapes", "duplication", "exclusions", "complexity", "changed_coverage",
                         "manifests", "commands") if k in config]
    lines.append("gates: " + (", ".join(gates) if gates else "none — the tree has nothing attach recognises"))
    return lines


def summary_lines(plan, config):
    lines = _found_lines(plan, config)
    for rel, what in plan.writes:
        lines.append("%-32s %s" % (rel, what))
    for note in plan.notes:
        lines.append("note: " + note)
    return lines


def print_next(plan):
    """What attach cannot do itself. Local by default: run it, and know what the hooks
    give. With --ci: the ruleset, and the identity the agent needs for it to hold."""
    print("Next:")
    if not plan.ci:
        if plan.refreshing:
            print("  1. Run python3 quality/bin/gate.py. The refreshed checks may read more than the copy the baselines")
            print("     were recorded with; a gate that fails now names what the older copy did not see.")
        else:
            print("  1. Run python3 quality/bin/gate.py. Every gate is green today; from here they only tighten.")
        print("  2. The Stop hook hands a failing gate back to the agent; the guard refuses edits to the policy.")
        print("     What local cannot do is stop whoever holds the keyboard from removing the hook.")
        print("  3. When there is a reviewer, or the agent pushes with your keys: attach.py --ci adds the workflow,")
        print("     CODEOWNERS and the command that makes the check required. quality/README.md has the tiers.")
        return
    print("  1. Commit. Then make the check required on the default branch, with code-owner review and no bypass:")
    print("     " + ruleset_command(plan.root).replace("\n", "\n     "))
    print("  2. Give the agent its own GitHub identity — a machine user or an App with contents and pull-request")
    print("     write, no admin. A PR's author cannot approve it, so an agent that is you leaves nobody to approve;")
    print("     an agent that holds admin can turn the rules off. With its own identity, you are the reviewer.")
    print("  3. quality/README.md: the tiers above this one, and how each attachment point holds.")


def report(plan, config, dry_run):
    print("cleat %s %s" % ("would attach to" if dry_run else "attached to", plan.root))
    for line in summary_lines(plan, config):
        print("  " + line)
    if not dry_run:
        print_next(plan)


def main():
    parser = argparse.ArgumentParser(description="attach cleat's quality gates to a project")
    parser.add_argument("--into", help="the project to attach to (default: the repository this quality/ is in)")
    parser.add_argument("--dry-run", action="store_true", help="say what would be written; write nothing")
    parser.add_argument("--force", action="store_true", help="rewrite quality.json and the baselines")
    parser.add_argument("--refresh", action="store_true", help="replace a vendored quality/'s template files with this checkout's")
    parser.add_argument("--add", action="store_true", help="add the gates attach would write that an existing quality.json lacks")
    parser.add_argument("--git-hooks", action="store_true", help="also write a pre-push git hook that runs the gates")
    parser.add_argument("--ci", action="store_true", help="also write the CI workflow and CODEOWNERS, and print the ruleset command")
    parser.add_argument("--no-tests", action="store_true", help="do not run the project's tests, nor attach them as a gate")
    parser.add_argument("--with", dest="opted", action="append", default=[], choices=sorted(OPT_IN), metavar="GATE",
                        help="also write a gate attach leaves out unless asked: %s (repeatable; with --add on an attached project)" % ", ".join(sorted(OPT_IN)))
    parser.add_argument("--no-project-rules", action="store_true",
                        help="do not attach the project's own linter and formatter (ruff) as a gate")
    args = parser.parse_args()
    root = os.path.abspath(args.into) if args.into else os.path.dirname(os.path.dirname(HERE))
    if not os.path.isdir(root):
        print("FAIL: no such directory: %s" % root, file=sys.stderr)
        return 2
    try:
        plan, config = attach(root, args.dry_run, args.force, args.refresh, args.add, args.git_hooks, args.ci, not args.no_tests, args.opted, not args.no_project_rules)
    except Busy as problem:
        print("FAIL: %s" % problem, file=sys.stderr)
        return 2
    report(plan, config, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
