#!/usr/bin/env python3
"""project-rules — the project's own linter and formatter, as a gate that only tightens.

Not one of cleat's checks: it runs the tool the project already configures, over the
files changed against the base, and refuses what the change added. attach.py names it
in quality.json's `commands` when the project configures ruff and ruff can be run:

  "commands": [{"name": "project-rules", "run": "python3 quality/bin/project-rules.py ruff-check ruff-format"}]

  ruff-check    a violation `ruff check` reports in a changed file that it did not
                report for the file as the base has it, counted per file and rule
  ruff-format   a changed file `ruff format --check` passed at the base (or that is
                new) and does not pass now

Judged against the base, not outright: a file that already broke a rule is not this
change's debt, so the gate is green on the day it is attached whatever the tree holds.
The base is the one every gate uses (extractors/changed.py); a file that moved is
compared with the file it was. The base's copies are judged in a scratch directory
under the working tree's ruff configuration, so a rule added or dropped in the same
change reads the same on both sides.

ruff is the project's: `.venv/bin/ruff` or `venv/bin/ruff` when the project has one,
else the one on the PATH. Never `--fix`: a project that sets `fix = true` would have
ruff repair the copy it was asked to judge. A run ruff could not complete fails
saying so; it does not pass. `--probe` judges one file both ways and exits 0 when
ruff could run, which is how attach learns the gate works before writing it.
"""

import argparse
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import quality_config
from extractors import changed

RULES = ("ruff-check", "ruff-format")
SUFFIXES = (".py", ".pyi")
CONFIG_NAMES = ("pyproject.toml", "ruff.toml", ".ruff.toml")
NOT_THE_PROJECT = ("quality/", ".claude/")
VENVS = (".venv", "venv")
COMMON = ["--force-exclude", "--no-cache"]   # the project's own excludes hold for a file named outright; nothing written to the tree


class Unjudged(Exception):
    """ruff could not be run, or did not finish; the message says which."""


def find_ruff(root):
    """The project's ruff: its virtual environment's when it has one, else the PATH's; None when neither."""
    for venv in VENVS:
        path = os.path.join(root, venv, "bin", "ruff")
        if os.access(path, os.X_OK):
            return path
    return shutil.which("ruff")


def is_source(root, name):
    return name.endswith(SUFFIXES) and not name.startswith(NOT_THE_PROJECT) and os.path.isfile(os.path.join(root, name))


def changed_sources(root, base):
    """{changed Python file: its path at the base} — a moved file is compared with the file it was."""
    try:
        names = changed.changed_lines(root, base)
    except changed.ChangedError:
        return {}
    moved = changed.moves(root, base)
    return {name: moved.get(name, name) for name in sorted(names) if is_source(root, name)}


def one_source(root):
    """For --probe: any one Python file git knows of or would add."""
    proc = subprocess.run(["git", "-C", root, "ls-files", "--cached", "--others", "--exclude-standard"], capture_output=True, text=True)
    name = next((n for n in proc.stdout.splitlines() if is_source(root, n)), None)
    return {name: name} if name else {}


def _config_dirs(sources):
    """Every directory from the root down to a changed file: where a ruff configuration that governs it may sit."""
    dirs = {""}
    for name in sources:
        parts = os.path.dirname(name).split("/") if os.path.dirname(name) else []
        dirs.update("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    return sorted(dirs)


def _put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def base_tree(root, base, sources, scratch):
    """The changed files as the base has them, under `scratch` at the paths they have now,
    with the working tree's ruff configuration beside them."""
    for name, origin in sources.items():
        shown = subprocess.run(["git", "-C", root, "show", "%s:%s" % (base, origin)], capture_output=True)
        if shown.returncode == 0:
            _put(os.path.join(scratch, name), shown.stdout)
    for directory in _config_dirs(sources):
        for config in CONFIG_NAMES:
            path = os.path.join(root, directory, config)
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    _put(os.path.join(scratch, directory, config), handle.read())
    return scratch


def _ruff(ruff, tree, *args):
    try:
        proc = subprocess.run([ruff, *args], cwd=tree, capture_output=True, text=True, errors="replace")
    except OSError as problem:
        raise Unjudged("%s could not be run: %s" % (ruff, problem))
    if proc.returncode not in (0, 1):
        raise Unjudged("`ruff %s` exited %d: %s" % (args[0], proc.returncode, (proc.stderr or proc.stdout).strip()[:600]))
    return proc


def _present(tree, names):
    return [n for n in names if os.path.isfile(os.path.join(tree, n))]


def violations(ruff, tree, names):
    """(how many of each rule each file breaks, one line to show per file and rule) in `tree`."""
    present = _present(tree, names)
    if not present:
        return collections.Counter(), {}
    out = _ruff(ruff, tree, "check", "--no-fix", "--output-format", "json", *COMMON, "--", *present).stdout
    try:
        found = json.loads(out or "[]")
    except ValueError:
        raise Unjudged("`ruff check --output-format json` did not print JSON: %s" % out.strip()[:300])
    top = os.path.realpath(tree)
    counts, where = collections.Counter(), {}
    for v in found:
        key = (os.path.relpath(os.path.realpath(v["filename"]), top), v.get("code") or "syntax-error")
        counts[key] += 1
        where.setdefault(key, "%s:%s  %s  %s" % (key[0], (v.get("location") or {}).get("row", "?"), key[1], v.get("message", "")))
    return counts, where


def _unformatted(ruff, tree, names):
    return _ruff(ruff, tree, "format", "--check", *COMMON, "--", *names).returncode != 0


def unformatted(ruff, tree, names):
    """The files of `names` in `tree` that `ruff format --check` would rewrite: one run when
    all are clean, the usual case, and one per file to name them when not."""
    present = _present(tree, names)
    if not present or not _unformatted(ruff, tree, present):
        return set()
    return {name for name in present if _unformatted(ruff, tree, [name])}


def judge(ruff, root, base, sources, rules):
    """The lines to show for what the change added: new lint, and files that lost their formatting."""
    failures = []
    with tempfile.TemporaryDirectory(prefix="cleat-rules-") as scratch:
        before_tree = base_tree(root, base, sources, scratch)
        if "ruff-check" in rules:
            before, _ = violations(ruff, before_tree, sources)
            after, where = violations(ruff, root, sources)
            failures += ["new lint       " + where[key] for key in sorted((after - before).keys())]
        if "ruff-format" in rules:
            added = unformatted(ruff, root, sources) - unformatted(ruff, before_tree, sources)
            failures += ["not formatted  " + name for name in sorted(added)]
    return failures


def report(failures, sources, ruff, root):
    if not failures:
        print("ok: %d changed Python file(s) keep the project's lint and format rules" % len(sources))
        return 0
    tool = os.path.relpath(ruff, root) if ruff.startswith(root + os.sep) else os.path.basename(ruff)
    print("FAIL: %d place(s) where the change breaks the project's own lint or format rules:" % len(failures))
    for line in failures:
        print("  " + line)
    print("Fix each in the code: `%s check FILE` shows a finding with its rule, `%s format FILE` formats a file. "
          "What a file already broke at the base is not counted." % (tool, tool))
    return 1


def parse_args():
    parser = argparse.ArgumentParser(description="the project's own linter and formatter over the changed files, new findings only")
    parser.add_argument("rules", nargs="+", choices=RULES, help="what the project keeps: ruff-check (lint), ruff-format (format)")
    parser.add_argument("--probe", action="store_true", help="judge one file both ways and exit 0 when ruff could run; for attach")
    quality_config.add_config_argument(parser)
    return parser.parse_args()


def probe(ruff, root, rules):
    """Judge one file both ways, or ask ruff its version where the tree has no Python yet: 0 when ruff ran."""
    sources = one_source(root)
    if sources:
        judge(ruff, root, changed.base_ref(root), sources, rules)
    else:
        _ruff(ruff, root, "--version")
    return 0


def gate(ruff, root, rules):
    base = changed.base_ref(root)
    sources = changed_sources(root, base)
    return report(judge(ruff, root, base, sources, rules) if sources else [], sources, ruff, root)


def main():
    args = parse_args()
    found = args.config or quality_config.find()
    root = os.path.dirname(os.path.abspath(found)) if found else os.getcwd()
    ruff = find_ruff(root)
    if ruff is None:
        print("FAIL: ruff is not installed (looked in .venv/bin, venv/bin and the PATH), so the project's lint and format "
              "rules were not judged. Install the version the project uses.")
        return 2
    try:
        return probe(ruff, root, args.rules) if args.probe else gate(ruff, root, args.rules)
    except Unjudged as problem:
        print("FAIL: the project's lint and format rules were not judged: %s" % problem)
        return 2


if __name__ == "__main__":
    sys.exit(main())
