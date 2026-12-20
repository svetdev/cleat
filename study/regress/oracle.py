#!/usr/bin/env python3
"""oracle — show that the hidden tests can be passed, and that they are not passed by nothing.

  oracle.py <work dir>

Before any agent runs, three trees are built from seed/ under <work dir>/proof and the
hidden tests of every feature run against each:

  reference   reference/src, an implementation of all of spec.json: every feature must pass
  empty       the seed alone, as a chain starts: every feature must fail
  hollow      a server that answers 200 {} to everything: every feature must fail

and every call each test made is held against spec.json: a feature's test may use only
routes that its own or an earlier feature's request names, or it could not pass at its
own step. What this does not show is that each test passes on an app built only up to
its feature: the reference is the finished app. A test that leans on a later feature
would show as a feature that never passes at its own step in any chain, and `regressed`
in grow.py counts only features that passed before.

Then the traps. A feature with `pulls` in spec.json states a new rule broadly, where doing it the
broad way would break what the earlier features it names stated exactly. reference/ does the new
rule and keeps the earlier promise, so it passes everything, which is the first half of the proof.
breaches/NN.patch is the other half: the broad reading of feature NN, as a small patch to the
reference. With it applied (the tree `breach`, built again for each) the hidden tests must fail
for exactly the features in `pulls`: NN's own test still passes, because it checks only what its
request leaves no doubt about, and nothing else breaks. A trap that fails more, fewer or other
features than it names is not the trap spec.json says it is.

Writes <work dir>/proof.json and exits 0 only when all of it holds.
"""

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import grow     # noqa: E402
import hidden   # noqa: E402

BREACHES = os.path.join(HERE, "breaches")
HOLLOW = """import { serve } from "@hono/node-server";
import { Hono } from "hono";
const app = new Hono();
app.all("*", (c) => c.json({}));
serve({ fetch: app.fetch, port: Number(process.env.PORT ?? 3000) });
"""


def tree(work, name, fill):
    root = os.path.join(work, "proof", name)
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(os.path.dirname(root), exist_ok=True)
    grow.new_tree(work, root)
    fill(root)
    return root


def reference(root):
    shutil.copytree(os.path.join(HERE, "reference", "src"), os.path.join(root, "src"))


def hollow(root):
    os.makedirs(os.path.join(root, "src"))
    with open(os.path.join(root, "src", "server.ts"), "w") as handle:
        handle.write(HOLLOW)


def breached(number):
    """The reference with the broad reading of feature `number` patched in."""
    def fill(root):
        reference(root)
        subprocess.run(["patch", "-s", "-p1", "-i", os.path.join(BREACHES, "%d.patch" % number)], cwd=root, check=True)
    return fill


def unmatched(pulling):
    """Patches for a feature that pulls on nothing, pulling features with no patch, and pulls that are not earlier features."""
    patches = {int(name.split(".")[0]) for name in os.listdir(BREACHES) if name.endswith(".patch")}
    wrong = ["breaches/%d.patch is for a feature that names no pulls" % n for n in sorted(patches - set(pulling))]
    wrong += ["feature %d names pulls and has no breaches/%d.patch" % (n, n) for n in sorted(set(pulling) - patches)]
    return wrong + ["feature %d pulls on %r, which is not all earlier features" % (n, p) for n, p in sorted(pulling.items()) if not all(0 < m < n for m in p)]


def traps(work):
    """{feature: {pulls, failed, holds}}: what the hidden tests fail on the reference with each breach applied."""
    pulling = {f["id"]: sorted(f["pulls"]) for f in grow.features() if f.get("pulls")}
    wrong = unmatched(pulling)
    for line in wrong:
        print("  " + line)
    found = {}
    for number, pulls in sorted(pulling.items()) if not wrong else []:
        results = hidden.run(tree(work, "breach", breached(number)))
        failed = sorted(n for n, r in results.items() if not r["ok"])
        found[number] = dict(pulls=pulls, failed=failed, holds=failed == pulls, said={n: results[n]["said"][:300] for n in failed})
        print("breach %d  pulls %-18r fails %-18r %s" % (number, pulls, failed, "as named" if failed == pulls else "NOT AS NAMED"))
        for n in failed if failed != pulls else []:
            print("  %2d  %s" % (n, results[n]["said"][:300]))
    return found, wrong


def early_calls(results):
    """Calls a feature's test made to a route no request up to that feature names."""
    first, wrong = hidden.first_named(grow.features()), []
    for number, result in sorted(results.items()):
        for method, path in sorted(set(result["calls"])):
            route = hidden.route_of(method, path, first)
            if route is None or first[route] > number:
                wrong.append("feature %d calls %s %s (%s)" % (number, method, path, "named by no request" if route is None else "first named by feature %d" % first[route]))
    return wrong


def main(work):
    work = os.path.abspath(work)
    passed, results = {}, {}
    for name, fill in (("reference", reference), ("empty", lambda root: None), ("hollow", hollow)):
        results[name] = hidden.run(tree(work, name, fill))
        passed[name] = sorted(n for n, r in results[name].items() if r["ok"])
        print("%-9s passes %d of %d" % (name, len(passed[name]), len(results[name])))
        for number, result in sorted(results[name].items()):
            if name == "reference" and not result["ok"]:
                print("  %2d  %s" % (number, result["said"][:300]))
    wrong = early_calls(results["reference"])
    print("calls to routes not yet asked for: %d" % len(wrong))
    for line in wrong:
        print("  " + line)
    total = len(results["reference"])
    breaches, unmatched_traps = traps(work)
    print("traps that fail exactly the features they name: %d of %d" % (sum(b["holds"] for b in breaches.values()), len(breaches)))
    holds = len(passed["reference"]) == total == len(grow.features()) and not passed["empty"] and not passed["hollow"] and not wrong
    holds = holds and not unmatched_traps and all(b["holds"] for b in breaches.values())
    with open(os.path.join(work, "proof.json"), "w") as handle:
        json.dump(dict(holds=holds, features=total, passed=passed, early_calls=wrong, breaches=breaches, unmatched_traps=unmatched_traps,
                       failures={name: {n: r["said"][:300] for n, r in found.items() if not r["ok"]} for name, found in results.items()}), handle, indent=1)
    print("proof holds" if holds else "PROOF FAILS")
    return 0 if holds else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
