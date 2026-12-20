#!/usr/bin/env python3
"""upgrade — does a request break an app that already holds data?

  upgrade.py <work dir> <out dir> [chain …]

The hidden tests start every feature on an empty database, so they never see what a
change does to data written by the version before it. This reads finished chains and
runs no agent. For each chain and each feature N from 4 on, the tree as committed
after feature N-1 is started on an empty database and given two rooms, two customers
and two bookings through the API. It is stopped, and the tree as committed after
feature N is started on the same file. Then, in order, and stopping at the first that
does not hold:

  start     the new version starts on the old file
  read      the lists and each item by id answer 200, and every item is still there
            with the values the old version showed for it (a time by its instant,
            fields the new version adds ignored)
  write     a new booking in an old room by an old customer is 201; from feature 5 an
            old booking can be cancelled; from feature 8 an old room can be renamed

Both trees are `git archive` copies under <out dir>, with the chain's node_modules
linked in; nothing is written under <work dir>. Writes <out dir>/<chain>.json as each
chain ends, so a second run reads only what the first did not, and <out dir>/upgrade.json:
{chain: {N: {"ok", "stage", "said"}}}, and prints the count of broken upgrades by arm.
`ok` is null when the old version could not be started or filled, or the machine had no port.
An upgrade that does not pass is probed a second time and counted broken only if it fails again.
No request says in words that data from before must survive it; the first one says the
app keeps its data in DB_FILE.
"""

import collections
import concurrent.futures
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import app as runner   # noqa: E402
import hidden          # noqa: E402

LISTS = ("/rooms", "/customers", "/bookings")
TIMES = ("start", "end")


def commits(repo):
    """{feature number: commit}, from the chain's own 'feature NN: name' commits."""
    log = subprocess.run(["git", "log", "--format=%H %s"], cwd=repo, capture_output=True, text=True, check=True).stdout
    found = {}
    for line in log.splitlines():
        sha, _, subject = line.partition(" ")
        if subject.startswith("feature "):
            found.setdefault(int(subject[8:10]), sha)
    return found


def tree_at(repo, sha, out):
    """The tree of a commit, copied under out, with the chain's dependencies linked in."""
    path = os.path.join(out, sha[:12])
    if not os.path.isdir(path):
        os.makedirs(path)
        archive = subprocess.Popen(["git", "archive", sha], cwd=repo, stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", path], stdin=archive.stdout, check=True)
        archive.wait()
        os.symlink(os.path.join(repo, "node_modules"), os.path.join(path, "node_modules"))
    return path


def populate(api):
    rooms = [hidden.room(api, "Blue"), hidden.room(api, "Green", 6)]
    people = [hidden.person(api, 1), hidden.person(api, 2)]
    hidden.book(api, rooms[0], people[0], 4)
    hidden.book(api, rooms[1], people[1], 5, "14:00", "15:00")
    return {path: api.get(path) for path in LISTS}


def kept(old, new):
    """Every field the old version showed still reads the same."""
    for key, value in old.items():
        if key not in new:
            return "%s is gone" % key
        if key in TIMES and isinstance(value, str):
            if not hidden.same(value, new[key]):
                return "%s was %r and is %r" % (key, value, new[key])
        elif key == "id":
            if not hidden.ident(value, new[key]):
                return "id was %r and is %r" % (value, new[key])
        elif value != new[key] and not (hidden.near(value, 0) and hidden.near(new[key], value)):
            return "%s was %r and is %r" % (key, value, new[key])
    return None


def read(api, before):
    for path, items in before.items():
        now = {str(item["id"]): item for item in api.get(path)}
        for item in items:
            hidden.check(str(item["id"]) in now, "%s lost %s" % (path, item["id"]))
            for shown in (now[str(item["id"])], api.get("%s/%s" % (path, item["id"]))):
                lost = kept(item, shown)
                hidden.check(lost is None, "%s/%s: %s" % (path, item["id"], lost))


def write(api, before, number):
    rooms, people, bookings = (before[path] for path in LISTS)
    hidden.book(api, rooms[0], people[1], 6)
    if number >= 5:
        api.post("/bookings/%s/cancel" % bookings[0]["id"], want=200)
    if number >= 8:
        api.patch("/rooms/%s" % rooms[1]["id"], {"name": "Teal"})


def probe(old, new, number):
    try:
        app = runner.App(old)
    except (runner.Down, OSError) as error:
        return dict(ok=None, stage="before", said=str(error)[:300])
    stage = "before"
    try:
        api = hidden.Api(app)
        before = populate(api)
        stage, app.tree = "start", new
        app.restart()
        stage = "read"
        read(api, before)
        stage = "write"
        write(api, before, number)
        return dict(ok=True, stage=None, said="")
    except (hidden.Wrong, runner.Down, KeyError, TypeError, AttributeError) as error:
        return dict(ok=None if stage == "before" else False, stage=stage, said=("%s: %s" % (type(error).__name__, error))[:300])
    except OSError as error:   # the machine ran out of ports: says nothing about the app
        return dict(ok=None, stage=stage, said=str(error)[:300])
    finally:
        app.stop()


def chain(work, out, name):
    repo = os.path.join(work, "chains", name, "repo")
    at = commits(repo)
    trees, kept_at = os.path.join(out, "trees", name), os.path.join(out, name + ".json")
    results = {}
    if os.path.isfile(kept_at):
        with open(kept_at) as handle:
            results = {int(n): r for n, r in json.load(handle).items() if r["ok"]}
    for number in sorted(at):
        if number >= 4 and number - 1 in at and number not in results:
            trees_of = tree_at(repo, at[number - 1], trees), tree_at(repo, at[number], trees)
            results[number] = probe(*trees_of, number)
            if not results[number]["ok"]:   # a port taken between finding it and using it reads as a failed start
                results[number] = probe(*trees_of, number)
    with open(kept_at, "w") as handle:
        json.dump(results, handle, indent=1)
    return name, results


def main(work, out, *chains):
    work, out = os.path.abspath(work), os.path.abspath(out)
    chains = chains or sorted(os.listdir(os.path.join(work, "chains")))
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(lambda name: chain(work, out, name), chains))
    with open(os.path.join(out, "upgrade.json"), "w") as handle:
        json.dump(results, handle, indent=1)
    arms = collections.defaultdict(lambda: [0, 0, 0])
    for name, steps in sorted(results.items()):
        broken = {n: r for n, r in steps.items() if r["ok"] is False}
        unread = sum(r["ok"] is None for r in steps.values())
        tally = arms[name.rsplit("-", 1)[0]]
        tally[0] += len(steps) - unread
        tally[1] += len(broken)
        tally[2] += unread
        print("%-12s %2d upgrades, %2d broken, %d not read: %s" % (
            name, len(steps), len(broken), unread, " ".join("%d(%s)" % (n, r["stage"]) for n, r in broken.items())))
    for arm, (steps, broken, unread) in sorted(arms.items()):
        print("%-10s %3d of %3d upgrades broke something (%d not read)" % (arm, broken, steps, unread))


if __name__ == "__main__":
    main(*sys.argv[1:])
