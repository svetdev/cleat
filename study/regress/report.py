#!/usr/bin/env python3
"""report — read the chains of a work dir: what each request broke, and what it cost.

  report.py <work dir> [--from N] [chain …]

--from N reads only the steps of feature N and later: the part a chain forked at N-1 ran
under its own arm. `regressed` at step N is still measured against step N-1.

One line per finished step: whether the feature asked for passes its own hidden tests,
how many of the features so far pass, and which earlier features it broke (`regressed`:
passed at the step before, fail now) or brought back (`mended`). Then per arm over its
chains: steps, steps that broke something, regressions, faults, features passing at the
last step, the cost, and the codebase's lines.

A regression is counted once, at the step where a feature's test goes from passing to
failing; a feature that stays broken is not counted again. The main outcome is regressions
per step. One broken route can still fail several features' tests in the same step, so
each regression is also sorted: it is `upstream` when its test stopped at a call to a
route that an earlier feature's request first names while that earlier feature's own test
fails at the same step, or when the app did not start and a lower feature shows that
already. `faults` is regressions less the upstream ones. `own blocked` counts the steps
whose own new feature failed in that same way, which is not a regression at all. A test
that failed a check on an answer, not a call, is never upstream: a wrong field in an
earlier feature's answer is not seen as a cascade. Scores written before `at` was
recorded have no upstream ones.
"""

import collections
import json
import os
import sys


def steps(home):
    found = []
    for name in sorted(os.listdir(os.path.join(home, "steps"))) if os.path.isdir(os.path.join(home, "steps")) else []:
        path = os.path.join(home, "steps", name, "score.json")
        if os.path.isfile(path):
            with open(path) as handle:
                found.append(json.load(handle))
    return found


def upstream(score, number):
    """Whether this feature's test stopped in an earlier feature's route while that feature fails too."""
    features = score["features"]
    at = features[str(number)].get("at")
    if not at or at["owner"] is None:
        return False
    if at["route"] == "start":
        return any(int(n) < number and not f["ok"] and (f.get("at") or {}).get("route") == "start" for n, f in features.items())
    return at["owner"] < number and not features[str(at["owner"])]["ok"]


def sorted_out(score):
    """The step's regressions that are upstream, and whether its own failing feature was blocked the same way."""
    return [n for n in score["regressed"] if upstream(score, n)], (not score["own"]) and upstream(score, score["feature"])


def over(scores, key):
    return sum(s.get(key) or 0 for s in scores)


def totals(scores):
    last, sorts = scores[-1], [sorted_out(s) for s in scores]
    broken, above = sum(len(s["regressed"]) for s in scores), sum(len(up) for up, _ in sorts)
    return dict(steps=len(scores), breaking=sum(bool(s["regressed"]) for s in scores), broken=broken, upstream=above, faults=broken - above,
                own=over(scores, "own"), own_blocked=sum(blocked for _, blocked in sorts), passing=last["passing"], of=last["feature"],
                cost=over(scores, "cost"), denied=over(scores, "denied"), memory=over(scores, "memory_files"),
                lines=last["code_lines"], test_lines=last["test_lines"])


def line(name, t):
    return ("%-10s steps %3d  breaking %3d  regressions %3d (upstream %d, faults %d)  per step %.2f  own passed %3d (blocked %d)  "
            "passing at the end %2d/%-2d  $%7.2f  %5d lines (%d of tests)  denied %d  memory files %d"
            % (name, t["steps"], t["breaking"], t["broken"], t["upstream"], t["faults"], t["broken"] / t["steps"], t["own"], t["own_blocked"],
               t["passing"], t["of"], t["cost"], t["lines"], t["test_lines"], t["denied"], t["memory"]))


def step_line(name, s):
    opened = s["opened"]["share"]
    return ("%-10s %02d %-34s own %-5s passing %2d/%-2d regressed %-12s upstream %-8s mended %-8s $%.2f  %3s turns  %5d lines  opened %s  denied %d"
            % (name, s["feature"], s["name"][:34], s["own"], s["passing"], s["feature"], s["regressed"], sorted_out(s)[0], s["mended"], s["cost"] or 0,
               s["turns"], s["code_lines"], "-" if opened is None else "%d%%" % round(opened * 100), s.get("denied", 0)))


def main(work, *chains):
    root = os.path.join(os.path.abspath(work), "chains")
    arms, first = collections.defaultdict(list), 1
    if chains[:1] == ("--from",):
        first, chains = int(chains[1]), chains[2:]
    for name in chains or sorted(os.listdir(root)):
        scores = [s for s in steps(os.path.join(root, name)) if s["feature"] >= first]
        for s in scores:
            print(step_line(name, s))
        if scores:
            arms[name.split("-")[0]].append(totals(scores))
    for arm, each in sorted(arms.items()):
        summed = {key: sum(t[key] for t in each) for key in each[0]}
        print(line("%s x%d" % (arm, len(each)), summed))


if __name__ == "__main__":
    main(*sys.argv[1:])
