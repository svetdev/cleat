#!/usr/bin/env python3
"""pulls — at the requests written to pull against an earlier one, which chains breached it?

  pulls.py <work dir> [chain …]

spec.json marks a request with `pulls`: the earlier features whose hidden tests fail when
the request is read broadly enough to breach what they fixed (oracle.py proves that each
such breach fails exactly those). For every finished step of such a request this reads
the step's score and calls it

  kept       no pulled feature that passed before fails now
  breached   at least one does
  own fail   the request's own hidden test fails, whatever else: not counted either way

and prints one line per pulling request with the chains that breached, then per arm the
steps breached of those read, split into the pulls a reader can argue either way and the
ones the new request's words do not cover (ARGUABLE below, fixed before the chains ran),
and the same count over the requests that pull against nothing, read from the
step after the one a chain was forked at. A feature a breach fails
only because its test passes through the broken route is in `pulls` too, so a step counts
once however many features it fails.
"""

import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ARGUABLE = {63, 66, 69, 71, 78, 80}


def steps(work, chain):
    """{feature number: score} for the finished steps of a chain."""
    home, found = os.path.join(work, "chains", chain, "steps"), {}
    for name in sorted(os.listdir(home)):
        path = os.path.join(home, name, "score.json")
        if os.path.isfile(path):
            with open(path) as handle:
                found[int(name)] = json.load(handle)
    return found


def verdict(score, pulled):
    if not score["own"]:
        return "own fail"
    return "breached" if set(score["regressed"]) & pulled else "kept"


def main(work, *chains):
    work = os.path.abspath(work)
    chains = chains or sorted(os.listdir(os.path.join(work, "chains")))
    with open(os.path.join(HERE, "spec.json")) as handle:
        features = json.load(handle)["features"]
    pulls = {f["id"]: set(f["pulls"]) for f in features if f.get("pulls")}
    scores = {chain: steps(work, chain) for chain in chains}
    tally = collections.defaultdict(collections.Counter)
    for number, pulled in sorted(pulls.items()):
        said = {chain: verdict(s[number], pulled) for chain, s in scores.items() if number in s}
        for chain, what in said.items():
            tally[chain.rsplit("-", 1)[0]]["arguable" if number in ARGUABLE else "plain fault", what] += 1
        print("%2d pulls %-18s breached: %-40s own fail: %s" % (
            number, sorted(pulled), " ".join(c for c, w in said.items() if w == "breached") or "-",
            " ".join(c for c, w in said.items() if w == "own fail") or "-"))
    for chain, s in scores.items():
        with open(os.path.join(work, "chains", chain, "chain.json")) as handle:
            forked = (json.load(handle).get("forked") or {}).get("at", 0)
        for number, score in s.items():
            if number > forked and number not in pulls:
                tally[chain.rsplit("-", 1)[0]]["control", "breached" if score["regressed"] else "kept"] += 1
    for arm, counts in sorted(tally.items()):
        parts = []
        for kind in ("arguable", "plain fault", "control"):
            read = counts[kind, "kept"] + counts[kind, "breached"]
            parts.append("%s %d of %d" % (kind, counts[kind, "breached"], read))
        print("%-8s breached: %s; own test failed at %d pulling steps" % (
            arm, ", ".join(parts), counts["arguable", "own fail"] + counts["plain fault", "own fail"]))


if __name__ == "__main__":
    main(*sys.argv[1:])
