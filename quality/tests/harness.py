"""harness — what every guard suite under quality/tests shares.

A suite is a script: it builds a throwaway tree, drives the real check over
it, and asserts on the exit code and the text. The three things each one
needs — a `check` that prints ok/FAIL and counts, a `write` that creates the
parent directories, a `run` that captures a script's output — live here so a
suite is its cases and nothing else.

  from harness import Suite, write, run
  suite = Suite("test-check-thing"); check = suite.check
  …
  suite.finish()
"""

import os
import subprocess
import sys


class Suite:
    def __init__(self, name):
        self.name = name
        self.failed = 0

    def check(self, name, ok, detail=""):
        print("  %s  %s" % ("ok  " if ok else "FAIL", name) + ("" if ok else "\n          " + detail))
        self.failed += 0 if ok else 1

    def finish(self):
        print("%s: %s" % (self.name, "all passed." if self.failed == 0 else "%d case(s) failed." % self.failed))
        sys.exit(1 if self.failed else 0)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


# A stand-in for ruff, so a suite installs nothing: `import unused…` is a lint finding
# (F401), an assignment without spaces is unformatted. It refuses to check without --no-fix,
# and exits 2, as ruff does on an error, when STUB_RUFF_BROKEN is set.
STUB_RUFF = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if os.environ.get("STUB_RUFF_BROKEN"):
    sys.exit(2)
if args[:1] == ["--version"]:
    print("ruff 0.0.0"); sys.exit(0)
files = args[args.index("--") + 1:]
if args[0] == "check":
    if "--no-fix" not in args:
        sys.exit(2)
    found = [{"filename": os.path.realpath(f), "code": "F401", "location": {"row": n}, "message": "unused import"}
             for f in files for n, line in enumerate(open(f), 1) if line.startswith("import unused")]
    print(json.dumps(found)); sys.exit(1 if found else 0)
sys.exit(1 if any("=" in line and " = " not in line for f in files for line in open(f)) else 0)
"""


def stub_ruff(directory, text=STUB_RUFF):
    """Write the stand-in as `directory`/ruff, executable; the directory, for a PATH."""
    write(os.path.join(directory, "ruff"), text)
    os.chmod(os.path.join(directory, "ruff"), 0o755)
    return directory


def path_without(tool):
    """This process's PATH with every directory that holds `tool` left out."""
    return os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep) if not os.path.exists(os.path.join(d, tool)))


def run(script, *args, cwd=None, stdin=None):
    """(exit code, stdout + stderr) of `script` run under this interpreter."""
    proc = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, cwd=cwd, input=stdin,
                          stdin=subprocess.DEVNULL if stdin is None else None)
    return proc.returncode, proc.stdout + proc.stderr
