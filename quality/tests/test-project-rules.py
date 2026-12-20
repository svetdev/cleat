#!/usr/bin/env python3
"""test-project-rules — assert quality/bin/project-rules.py over a throwaway repository.

A git repository whose one committed file already carries a lint finding and is
unformatted, judged through a stand-in `ruff` (harness.STUB_RUFF), so nothing is
installed: with nothing changed, and with that file changed, the gate passes; a
finding the change adds fails, named by file, line and rule; a new file must be
formatted; `ruff-check` alone and `ruff-format` alone each judge only their own
rule; a count that did not rise is not new; work committed on a branch is judged
against the default branch; a moved file is compared with the file it was; quality/
and .claude/ are not the project's code; the project's .venv ruff is preferred to
the PATH's; a missing ruff, a ruff that cannot finish and output that is not JSON
fail saying so; `--probe` exits 0 when ruff can judge a file and 2 when it cannot;
a directory that is not a repository has nothing changed. Writes nothing outside a
temporary directory.

  python3 quality/tests/test-project-rules.py
"""
import os, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import Suite, write, stub_ruff, path_without
SCRIPT = os.path.join(os.path.dirname(HERE), "bin", "project-rules.py")
suite = Suite("test-project-rules"); check = suite.check


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


def commit(root):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")


tmp = tempfile.mkdtemp(prefix="project-rules-")
try:
    root = os.path.join(tmp, "proj")
    config = os.path.join(root, "quality.json")
    bare = path_without("ruff")
    without = dict(os.environ, PATH=bare)
    with_ruff = dict(os.environ, PATH=stub_ruff(os.path.join(tmp, "stub-bin")) + os.pathsep + bare)

    def rules(*args, env=with_ruff, cwd=None):
        proc = subprocess.run([sys.executable, SCRIPT, *(args or ("ruff-check", "ruff-format")), "--config", config],
                              capture_output=True, text=True, env=env, cwd=cwd or root)
        return proc.returncode, proc.stdout + proc.stderr

    old = "import unused_a\nx=1\n"
    write(os.path.join(root, "src", "a.py"), old)
    write(os.path.join(root, "pyproject.toml"), "[tool.ruff.lint]\nselect = ['F']\n")
    write(config, "{}\n")
    git(root, "init", "-q", "-b", "main")
    commit(root)

    code, out = rules()
    check("nothing changed: the gate passes, whatever the tree carries", code == 0 and "0 changed Python file(s)" in out, out)
    write(os.path.join(root, "src", "a.py"), old + "y = 2\n")
    code, out = rules()
    check("a change to a file that already broke both rules is not held to them", code == 0 and "1 changed Python file(s)" in out, out)
    write(os.path.join(root, "src", "a.py"), "y = 2\nimport unused_b\nx=1\n")
    code, out = rules()
    check("one finding swapped for another of the same rule is no more than the base had", code == 0, out)

    write(os.path.join(root, "src", "a.py"), old + "y = 2\nimport unused_b\n")
    write(os.path.join(root, "src", "new.py"), "z=3\n")
    write(os.path.join(root, "quality", "tests", "mine.py"), "import unused_c\nq=1\n")
    write(os.path.join(root, ".claude", "hook.py"), "import unused_d\n")
    code, out = rules()
    check("a finding the change adds fails, named by file, line and rule", code == 1 and "new lint       src/a.py:1  F401  unused import" in out, out)
    check("a new file must be formatted, and a file unformatted at the base is not named", "not formatted  src/new.py" in out and "not formatted  src/a.py" not in out, out)
    check("quality/ and .claude/ are not the project's code", "2 place(s)" in out and "mine.py" not in out and "hook.py" not in out, out)
    check("the failure names the project's tool and how to fix, never how to accept", "ruff check FILE" in out and "ruff format FILE" in out and "noqa" not in out and "baseline" not in out, out)
    code, out = rules("ruff-check")
    check("ruff-check alone judges lint only", code == 1 and "1 place(s)" in out and "not formatted" not in out, out)
    code, out = rules("ruff-format")
    check("ruff-format alone judges format only", code == 1 and "1 place(s)" in out and "new lint" not in out, out)
    code, out = rules(cwd=os.path.join(root, "src"))
    check("run from a subdirectory, the project is still the one --config names", code == 1 and "2 place(s)" in out, out)

    # ---- which ruff, and a ruff that cannot judge
    code, out = rules(env=without)
    check("no ruff anywhere is a failure that says so, not a pass", code == 2 and "ruff is not installed" in out, out)
    code, out = rules(env=dict(with_ruff, STUB_RUFF_BROKEN="1"))
    check("a ruff that exits with an error is a failure that says so", code == 2 and "were not judged" in out and "exited 2" in out, out)
    garbled = dict(os.environ, PATH=stub_ruff(os.path.join(tmp, "garbled-bin"), "#!/bin/sh\necho not json\n") + os.pathsep + bare)
    code, out = rules("ruff-check", env=garbled)
    check("output that is not JSON is a failure too", code == 2 and "did not print JSON" in out, out)
    stub_ruff(os.path.join(root, ".venv", "bin"))
    code, out = rules(env=garbled)
    check("the project's own .venv ruff is used before the PATH's, and named in the fix", code == 1 and "2 place(s)" in out and ".venv/bin/ruff check FILE" in out, out)
    shutil.rmtree(os.path.join(root, ".venv"))

    # ---- --probe: what attach asks before it writes the gate
    code, out = rules("ruff-check", "ruff-format", "--probe")
    check("--probe exits 0 when ruff can judge a file, whatever it finds there", code == 0, out)
    code, out = rules("ruff-check", "--probe", env=dict(with_ruff, STUB_RUFF_BROKEN="1"))
    check("--probe exits 2 when it cannot", code == 2 and "were not judged" in out, out)
    empty = os.path.join(tmp, "empty")
    write(os.path.join(empty, "quality.json"), "{}\n")
    git(empty, "init", "-q")
    for env, wanted in ((with_ruff, 0), (dict(with_ruff, STUB_RUFF_BROKEN="1"), 2)):
        proc = subprocess.run([sys.executable, SCRIPT, "ruff-check", "--probe", "--config", os.path.join(empty, "quality.json")], capture_output=True, text=True, env=env, cwd=empty)
        check("in a tree with no Python yet --probe asks ruff its version: exit %d" % wanted, proc.returncode == wanted, proc.stdout + proc.stderr)

    # ---- the base is the default branch, and a moved file is the file it was
    os.remove(os.path.join(root, "src", "new.py"))
    git(root, "checkout", "-q", "-b", "work")
    commit(root)
    code, out = rules()
    check("a finding committed on a branch is still the branch's: judged against the default branch", code == 1 and "src/a.py:1  F401" in out and "1 place(s)" in out, out)
    write(os.path.join(root, "src", "a.py"), old + "y = 2\n")
    os.rename(os.path.join(root, "src", "a.py"), os.path.join(root, "src", "moved.py"))
    code, out = rules()
    check("a file that moved is compared with the file it was", code == 0, out)
    write(os.path.join(root, "src", "moved.py"), old + "y = 2\nimport unused_e\n")
    code, out = rules()
    check("and what a change adds to it is named at its new path", code == 1 and "src/moved.py:1  F401" in out, out)

    loose = os.path.join(tmp, "loose")
    write(os.path.join(loose, "quality.json"), "{}\n")
    write(os.path.join(loose, "app.py"), "import unused_f\n")
    proc = subprocess.run([sys.executable, SCRIPT, "ruff-check", "--config", os.path.join(loose, "quality.json")], capture_output=True, text=True,
                          env=dict(with_ruff, GIT_CEILING_DIRECTORIES=tmp), cwd=loose)
    check("a directory that is not a repository has nothing changed", proc.returncode == 0 and "0 changed" in proc.stdout, proc.stdout + proc.stderr)

    proc = subprocess.run([sys.executable, SCRIPT, "eslint", "--config", config], capture_output=True, text=True, env=with_ruff, cwd=root)
    check("a rule it does not know is refused by name", proc.returncode == 2 and "invalid choice" in proc.stderr, proc.stderr)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

suite.finish()
