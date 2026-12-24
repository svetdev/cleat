#!/usr/bin/env python3
"""check-duplication — fail on copied code in the lines you changed, and on the
repository getting more duplicated overall.

Duplication is the measured failure mode of agent-paced development: a block
copied and adjusted is faster than a function extracted, and nothing in the
build says otherwise. Two judgments, from one reading:

  changed lines   any clone one of whose copies overlaps a line changed
                  against the base (see extractors/changed.py) fails — the
                  block you just wrote, or just touched, has a twin
  density         the share of significant lines inside some clone, held by
                  a baseline that only ever lowers

Clones are not baselined by pair: a pair's identity shifts as either side is
edited, so such a baseline would churn stale entries forever. The density is
one number; the changed-lines scope needs no baseline at all — the base is
its baseline. A clone touching a changed line fails when its block, with
identifiers blanked, now appears more often across the clone's files and the
changed files than it did at the base, and one of its copies is mostly lines
this change wrote: a copy made fails, while a rename or a reorder inside a
clone that already existed does not, and neither does the same edit made to
both copies of one — which is how a clone is kept consistent, not how one is made.

The density fails only when the share and the count of duplicated lines both rose: a
change that deletes code leaves the same copies in a smaller tree, which is a higher share
and no new duplication.

`variants` names directories that hold one thing written once per platform — Kotlin
Multiplatform's `iosMain` beside `jvmMain`. A clone whose copies sit in different
directories of one such family, under the same parent, is how that is done and is not
reported or counted.

Clones come from the built-in finder (exact after whitespace normalisation,
nothing to install) or from a jscpd report when `report.jscpd` names one.

  "duplication": {
    "roots":     ["src"],                            # trees read
    "languages": ["python", "typescript"],           # which suffixes (the escapes table's)
    "exclude":   ["*.test.ts"],                      # file globs left unread
    "min_lines": 6,                                  # shortest clone reported (default 6)
    "variants":  ["*Main"],                          # directory-name globs: one source set per platform
    "skip_rust_tests": true,                         # lines inside `#[cfg(test)]` modules are not production (default)
    "baseline":  "quality/duplication-baseline.json",
    "base_ref":  "origin/main",                      # optional; see extractors/changed.py
    "report":    {"jscpd": "reports/jscpd-report.json"}   # optional: read the scanner instead
  }

  quality/bin/check-duplication.py
  quality/bin/check-duplication.py --write-baseline   # accept today's density
  quality/bin/check-duplication.py --base REF          # what "changed" is measured against
  quality/bin/check-duplication.py --repo-only         # skip the changed-lines judgment
  quality/bin/check-duplication.py --strict
"""

import argparse
import collections
import fnmatch
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import quality_config
import ratchet
from extractors import census, languages, changed, duplication, patterns


SECTION = "duplication"
DENSITY_KEY = "duplicated share of significant lines"


def sources(section, config):
    roots = config.paths(section.get("roots", ["."]))
    skip = set(section.get("skip_dirs", []))
    suffixes = section.get("suffixes") or sorted(
        set(languages.suffixes(section.get("languages", []))))
    if not suffixes:
        raise KeyError("%s: \"%s\" names no \"languages\" and no \"suffixes\" — nothing to read" % (config.file, SECTION))
    made = census.accepted(config)
    return [p for p in patterns.files(roots, suffixes, skip, section.get("exclude", []), config.root) if os.path.relpath(p, config.root) not in made]


def clones_for(section, config, paths):
    report = section.get("report", {})
    if "jscpd" in report:
        with open(config.path(report["jscpd"])) as handle:
            return duplication.from_jscpd(json.load(handle), config.root), "jscpd"
    found = duplication.find(paths, config.root, int(section.get("min_lines", 6)), section.get("skip_rust_tests", True))
    variants = section.get("variants", [])
    return [c for c in found if not (variants and by_design(c, variants))], "built-in"


def by_design(clone, variants):
    """Whether every copy sits in a different directory of one variant family under one
    parent: `lib/src/iosMain/…` and `lib/src/jvmMain/…` for the family `*Main`."""
    homes = set()
    for rel, _, _ in clone.locations:
        parts = rel.split("/")
        at = next((i for i, part in enumerate(parts[:-1]) if any(fnmatch.fnmatch(part, v) for v in variants)), None)
        if at is None:
            return False
        homes.add(("/".join(parts[:at]), parts[at]))
    return len(homes) == len(clone.locations) and len({parent for parent, _ in homes}) == 1


def describe(clone):
    copies = ", ".join("%s:%d-%d" % loc for loc in clone.locations)
    return "%d lines  %s" % (clone.lines, copies)


def judge_changed(clones, config, base):
    """The clones that touch a changed line and copy a block more often than the base had
    it, and how many lines changed — none when the tree is not a git repository, so
    density alone is judged."""
    try:
        lines = changed.changed_lines(config.root, base)
    except changed.ChangedError:
        return [], 0
    shapes = Shapes(config.root, base)
    touching = [c for c in clones if c.touches(lines) and shapes.written(c, lines) and shapes.copied(c, set(lines))]
    return touching, sum(len(v) for v in lines.values())


class Shapes:
    """Significant lines with identifiers blanked, of a file now and at the base, read once."""

    def __init__(self, root, base):
        self.root, self.base, self.cache, self.windows, self.seen = root, base, {}, {}, {}
        self.moved = changed.moves(root, base)

    def lines(self, rel, at_base):
        key = (rel, at_base)
        if key not in self.cache:
            if at_base:
                code, text = changed._git(self.root, "show", "%s:%s" % (self.base, self.moved.get(rel, rel)))
                text = text if code == 0 else ""
            else:
                path = os.path.join(self.root, rel)
                text = open(path, errors="replace").read() if os.path.isfile(path) else ""
            self.cache[key] = [(n, ratchet.shape(s)) for n, s in duplication.significant(text)]
        return self.cache[key]

    def count(self, rel, block, at_base):
        """How many times `block` appears in the file — every window of its length counted once
        per file and length, so a tree with thousands of clones is not rescanned per clone."""
        key = (rel, at_base, len(block))
        if key not in self.windows:
            shaped = [s for _, s in self.lines(rel, at_base)]
            self.windows[key] = collections.Counter(tuple(shaped[i:i + len(block)]) for i in range(len(shaped) - len(block) + 1))
        return self.windows[key][block]

    def written(self, clone, changed):
        """Whether some copy is mostly lines the change wrote. The same edit made in both
        copies of a clone the base already had leaves each copy mostly as it was."""
        for rel, start, end in clone.locations:
            numbers = [n for n, _ in self.lines(rel, False) if start <= n <= end]
            if 2 * sum(n in changed.get(rel, ()) for n in numbers) > len(numbers):
                return True
        return False

    def copied(self, clone, changed_files):
        """Whether the clone's block appears more often now than at the base."""
        rel, start, end = clone.locations[0]
        block = tuple(s for n, s in self.lines(rel, False) if start <= n <= end)
        files = frozenset({loc[0] for loc in clone.locations} | changed_files)
        if (block, files) not in self.seen:
            now = sum(self.count(f, block, False) for f in files)
            self.seen[(block, files)] = not block or now > sum(self.count(f, block, True) for f in files)
        return self.seen[(block, files)]


def measure(section, config):
    """(finding, clones, provenance): the density as one Finding, and what was read."""
    paths = sources(section, config)
    clones, tool = clones_for(section, config, paths)
    duplicated, total = duplication.density(clones, paths, config.root, section.get("skip_rust_tests", True))
    share = round(100.0 * duplicated / total, 2) if total else 0.0
    finding = ratchet.Finding(".", 0, DENSITY_KEY, {"percent": share, "duplicated_lines": duplicated, "total_lines": total})
    measured = ratchet.provenance(tool, None, {k: section[k] for k in sorted(section) if k != "baseline"})
    return finding, clones, measured


def print_touching(touching, changed_count):
    print("FAIL: %d clone pair(s) overlap the %d line(s) changed against the base — the block has a twin:"
          % (len(touching), changed_count))
    for clone in touching[:20]:
        print("  %s" % describe(clone))
    print("Extract the shared block into one function both sites call, or make the copies genuinely "
          "different. A clone in changed lines is judged without a baseline: there is nothing to accept.")


GATE = ratchet.Gate(
    noun="measurement(s)", over="of duplication with no baseline yet",
    fix="Extract the copied blocks into shared functions until the share is back under the baseline. "
        "Accepting more duplication is a policy decision for a person — see quality/README.md.",
    remedy="quality/bin/check-duplication.py --tighten",
    show=lambda v: "%.2f%% duplicated (%s of %s lines)" % (v["percent"], v.get("duplicated_lines", "?"), v.get("total_lines", "?")),
    brief=lambda v: "%.2f%%" % v["percent"])


def ok_line_for(values, pairs, changed_count):
    tail = "" if changed_count is None else "; none overlap the %d changed line(s)" % changed_count
    return "OK: %.2f%% of %d significant lines duplicated (%d clone pairs), within the baseline%s" % (
        values["percent"], values["total_lines"], pairs, tail)


def parse_args():
    parser = argparse.ArgumentParser(description="fail on copied code in changed lines, and on rising duplication")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--base", help="the ref changed lines are measured against")
    parser.add_argument("--repo-only", action="store_true", help="judge the density only")
    parser.add_argument("--changed-only", action="store_true", help="gate.py --changed: the changed-lines clones, and the density where a baseline is there to hold it")
    ratchet.add_tighten_argument(parser)
    ratchet.add_strict_argument(parser)
    quality_config.add_config_argument(parser)
    return parser.parse_args()


def no_new_copies(finding, entries):
    """The finding, with its share held at the baseline's when no more lines are duplicated
    than the baseline counted: the share rose because the tree shrank."""
    entry = next((e for e in entries if e.get("text") == DENSITY_KEY), None)
    if entry is None or "duplicated_lines" not in entry:
        return finding
    values = finding.values
    if values["percent"] > entry["percent"] and values["duplicated_lines"] <= entry["duplicated_lines"]:
        return ratchet.Finding(finding.file, finding.line, finding.text, dict(values, percent=entry["percent"]))
    return finding


def judge_all(args, section, config, baseline_path, finding, clones, measured):
    """The changed-lines judgment, then the density ratchet; the exit code."""
    touching, changed_count = [], 0
    if not args.repo_only:
        base = changed.base_ref(config.root, args.base or section.get("base_ref"))
        touching, changed_count = judge_changed(clones, config, base)
    if touching:
        print_touching(touching, changed_count)
    entries, stored = ratchet.read(baseline_path)
    ok_line = ok_line_for(finding.values, len(clones), None if args.repo_only else changed_count)
    verdict = ratchet.judge([no_new_copies(finding, entries)], entries, ["percent"], stored, measured)
    code = ratchet.report(verdict, GATE, len(entries), ok_line, quiet=args.quiet, strict=args.strict,
                          tighten=args.tighten, baseline=(baseline_path, measured, ()))
    return 1 if touching else code


def judge_changed_alone(args, section, config, clones):
    """The changed-lines judgment where no baseline holds the density; the exit code."""
    touching, changed_count = judge_changed(clones, config, changed.base_ref(config.root, args.base or section.get("base_ref")))
    if touching:
        print_touching(touching, changed_count)
        return 1
    if not args.quiet:
        print("OK: none of %d clone pair(s) overlap the %d changed line(s)" % (len(clones), changed_count))
    return 0


def main():
    args = parse_args()
    config = quality_config.load(args.config)
    try:
        section = config.section(SECTION)
        baseline_path = config.path(config.get(SECTION, "baseline"))
        finding, clones, measured = measure(section, config)
    except (KeyError, OSError, ValueError) as problem:
        print("FAIL: %s" % (problem.args[0] if problem.args else problem), file=sys.stderr)
        return 2
    if args.changed_only and not os.path.isfile(baseline_path):   # with a baseline the hook's pass holds the share too
        return judge_changed_alone(args, section, config, clones)
    if args.write_baseline:
        ratchet.write(baseline_path, [finding], measured)
        v = finding.values
        print("baseline written: %.2f%% of %d significant lines duplicated (%d clone pairs)" % (v["percent"], v["total_lines"], len(clones)))
        return 0
    return judge_all(args, section, config, baseline_path, finding, clones, measured)


if __name__ == "__main__":
    sys.exit(main())
