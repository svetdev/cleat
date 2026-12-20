#!/usr/bin/env python3
"""length — would the length ceiling give way to few branches, and is a long plain body fixed less?

  length.py <dir of history.py's <repo>.json>
  length.py <dir of history.py's <repo>.json> <clones dir> [<clones dir> …]

history.py says which merged commits the complexity gate refused and keeps the gate's own lines.
A refusal names functions: new ones over the gate and baselined ones that grew past their
allowance. The functions listed under a NOTE (improved, moved, gone) were not refused and are
not read; counting them hides a commit refused for length alone behind a branchy function that
got better. A refused commit whose list was cut from the output history.py kept is left out
and counted.

First, the rules that were considered. A named function is still refused under a rule when its
numbers are still over the gate as the rule draws it: cyclomatic over 8, or longer than the
line ceiling with more branches than the rule waives length for. A commit stays refused while
one of its functions is. `lines not read` goes further and lets a baselined function over the
cyclomatic ceiling grow in lines alone. Then the commits that name only functions at or under
the cyclomatic ceiling, and how the cyclomatic numbers of those functions are spread.

With clones, the second question, over a replay old enough for fixes to have landed
(later_fixes.py): of the named functions, how many had a line the commit added rewritten by a
later fix, by kind: long with cyclomatic 2 or less, long with 3 to 8, and over 8. Counted over
all named functions and again over those the commit added a line to: a refusal can name a
function the commit's own diff does not reach, and no fix can be blamed back to it there.
No agent and no tokens.
"""

import collections
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fix_sites   # noqa: E402
import refusals    # noqa: E402

CC, LINES = 8, 60   # the ceilings attach.py writes, which history.py's replay is judged by
GROWTH = 0.1        # and the share a baselined function may grow, at least 1 cyclomatic
FUNCTION = re.compile(r"^\s+(\S.*?):(\d+)\s+cc (\d+)[^,]*, (\d+) lines(?:, was cc (\d+)[^,]*, \d+ lines)?")
Named = collections.namedtuple("Named", "file line cc lines was_cc")
RULES = [("as it is", 0, LINES)] + [("length waived at cyclomatic %d or less" % k, k, LINES) for k in (1, 2, 4)] + [
    ("no length ceiling", CC, LINES)] + [("line ceiling %d" % n, 0, n) for n in (100, 120, 150)]
KINDS = ("long, cyclomatic 2 or less", "long, cyclomatic 3 to 8", "cyclomatic over 8")


def named(said):
    """The functions a complexity refusal names as refused, those under a NOTE left out."""
    out, refusing = [], False
    for line in refusals.said_by({"said": said}, "complexity").splitlines():
        head = line.strip()
        if head.startswith(("FAIL:", "NOTE:")):
            refusing = head.startswith("FAIL:")
        found = FUNCTION.match(line) if refusing else None
        if found:
            file, *numbers = found.groups()
            out.append(Named(file, *(int(n) if n else None for n in numbers)))
    return out


def over(function, waived, ceiling):
    return function.cc > CC or (function.lines > ceiling and function.cc > waived)


def branchy_growth(function):
    """Whether the function is refused with lines not read: over the ceiling and new, or grown in cyclomatic past the allowance."""
    was = function.was_cc
    return function.cc > CC and (was is None or function.cc > was + max(int(was * GROWTH), 1))


def refused(directory):
    """[(repository, row, functions named)] of the commits the complexity gate refused."""
    out = []
    for path in sorted(glob.glob(os.path.join(directory, "*.json"))):
        with open(path) as handle:
            rows = json.load(handle)
        out += [(os.path.basename(path)[:-5], row, named(row.get("said", "")))
                for row in rows if "complexity" in (row.get("failing") or [])]
    return out


def report_rules(commits):
    cut = sum(not found for _, _, found in commits)
    commits = [commit for commit in commits if commit[2]]
    functions = [f for _, _, found in commits for f in found]
    print("%d commits refused by complexity, naming %d functions (%d new, %d baselined that grew)%s" % (
        len(commits), len(functions), sum(f.was_cc is None for f in functions), sum(f.was_cc is not None for f in functions),
        "; %d more left out, their list cut from the output history.py kept" % cut if cut else ""))
    print("still refused under each rule:")
    for label, waived, ceiling in RULES:
        print("  %-40s %3d" % (label, sum(any(over(f, waived, ceiling) for f in found) for _, _, found in commits)))
    print("  %-40s %3d" % ("lines not read", sum(any(branchy_growth(f) for f in found) for _, _, found in commits)))
    plain = [f for f in functions if f.cc <= CC]
    spread = collections.Counter(f.cc for f in plain)
    print("commits naming only functions at cyclomatic %d or less: %d" % (
        CC, sum(all(f.cc <= CC for f in found) for _, _, found in commits)))
    print("those functions: %d, by cyclomatic 1 to %d: %s" % (
        len(plain), CC, ", ".join(str(spread[n]) for n in range(1, CC + 1))))


def kind(function):
    if function.cc > CC:
        return KINDS[2]
    return None if function.lines <= LINES else KINDS[0] if function.cc <= 2 else KINDS[1]


def fixes(directory, commits, clone_dirs):
    """[(kind, lines of the function the commit added, of them rewritten by a later fix)] per named function."""
    out = []
    for name in sorted({repo for repo, _, _ in commits}):
        clone = next((os.path.join(d, name) for d in clone_dirs if os.path.isdir(os.path.join(d, name))), None)
        if not clone:
            continue
        with open(os.path.join(directory, name + ".json")) as handle:
            oldest = [row for row in json.load(handle) if "failing" in row][-1]["sha"]
        mine = [(row["sha"], found) for repo, row, found in commits if repo == name]
        hits = fix_sites.fixed_lines(clone, oldest, {sha for sha, _ in mine})
        for sha, found in mine:
            added = fix_sites.added(clone, sha)
            for f in found:
                span = {(f.file, n) for n in range(f.line, f.line + f.lines)} & added
                out.append((kind(f), len(span), len(span & hits.get(sha, set()))))
    return out


def share(part):
    hit = sum(1 for _, _, fixed in part if fixed)
    return "%3d of %3d (%2.0f%%)" % (hit, len(part), 100 * hit / len(part)) if part else "  none"


def report_fixes(rows):
    print("\nnamed functions with a line the commit added rewritten by a later fix:")
    for label in KINDS:
        part = [row for row in rows if row[0] == label]
        lines = sorted((fixed for _, _, fixed in part), reverse=True)
        print("  %-27s %s | of those the commit added a line to %s | fixed lines %d, the two largest %d" % (
            label, share(part), share([row for row in part if row[1]]), sum(lines), sum(lines[:2])))


def main(directory, *clone_dirs):
    commits = refused(directory)
    report_rules(commits)
    if clone_dirs:
        report_fixes(fixes(directory, commits, clone_dirs))


if __name__ == "__main__":
    main(*sys.argv[1:])
