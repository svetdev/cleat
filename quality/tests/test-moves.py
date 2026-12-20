#!/usr/bin/env python3
"""test-moves — assert that a file which only moved is not judged as new code.

Over a throwaway repository with one file holding an escape site and a block copied
from a second file: after the file moves to another folder, uncommitted, `changed.moves`
pairs the new path with the old one; its changed lines are none, or only the line edited
on the way; the escapes gate passes under `--only` with a note naming where the file was,
and `--tighten` writes the entry at the new path with none left at the old; the
duplication gate's changed-lines judgment does not call the block a new copy; and a
file that is new, not moved, is still changed in full and still fails both. Writes
nothing outside a temporary directory.

  python3 quality/tests/test-moves.py
"""
import json, os, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import Suite, write
BIN = os.path.join(os.path.dirname(HERE), "bin")
sys.path.insert(0, BIN)
from extractors import changed

suite = Suite("test-moves"); check = suite.check


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


def run(script, config, *args):
    proc = subprocess.run([sys.executable, os.path.join(BIN, script), "--config", config, *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


BLOCK = "\n".join("    total = total + item.price * item.count  # step %d" % i for i in range(8)) + "\n"
BODY = "import os\n\nhere = os.getcwd()  # type: " + "ignore\n\n\ndef total_a(items):\n    total = 0\n" + BLOCK + "    return total\n"

tmp = tempfile.mkdtemp(prefix="moves-")
try:
    repo = os.path.join(tmp, "repo")
    write(os.path.join(repo, "src", "old", "a.py"), BODY)
    write(os.path.join(repo, "src", "b.py"), "def total_b(items):\n    total = 0\n" + BLOCK + "    return total\n")
    config = os.path.join(repo, "quality.json")
    write(config, json.dumps({
        "escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"},
        "duplication": {"roots": ["src"], "languages": ["python"], "baseline": "duplication-baseline.json"}}))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "T")
    run("check-escapes.py", config, "--write-baseline")
    run("check-duplication.py", config, "--write-baseline")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")

    os.makedirs(os.path.join(repo, "src", "new"))
    os.rename(os.path.join(repo, "src", "old", "a.py"), os.path.join(repo, "src", "new", "a.py"))
    check("an untracked file that reads like a deleted one came from it", changed.moves(repo, "HEAD") == {"src/new/a.py": "src/old/a.py"}, str(changed.moves(repo, "HEAD")))
    lines = changed.changed_lines(repo, "HEAD")
    check("a file that only moved is listed with no changed line", lines == {"src/new/a.py": set()}, str(lines))

    code, out = run("check-escapes.py", config, "--only", "src/new/a.py")
    check("its escape site is the baseline's, not a new one", code == 0 and "FAIL" not in out and "(was: src/old/a.py)" in out, out)
    code, out = run("check-escapes.py", config, "--only", "src/new/a.py", "--strict")
    check("the baseline still names the old path, which --strict refuses", code == 1 and "looser than the code" in out, out)
    code, out = run("check-duplication.py", config, "--changed-only")
    check("the block it carried is not a new copy", code == 0 and "the block has a twin" not in out, out)

    write(os.path.join(repo, "src", "new", "a.py"), BODY.replace("    return total\n", "    return total + 0\n"))
    lines = changed.changed_lines(repo, "HEAD")
    check("a line edited on the way is the one changed line", lines == {"src/new/a.py": {16}}, str(lines))

    code, out = run("check-escapes.py", config, "--only", "src/new/a.py", "--tighten")
    files = [e["file"] for e in json.load(open(os.path.join(repo, "escapes-baseline.json")))["entries"]]
    check("--tighten writes the entry where the file is now", code == 0 and files == ["src/new/a.py"], out + str(files))

    git(repo, "checkout", "-q", "--", "src/old/a.py", "escapes-baseline.json")
    shutil.rmtree(os.path.join(repo, "src", "new"))
    write(os.path.join(repo, "src", "c.py"), BODY.replace("total_a", "total_c"))
    lines = changed.changed_lines(repo, "HEAD")
    check("a new file beside the one it copies is changed in full", changed.moves(repo, "HEAD") == {} and len(lines.get("src/c.py", ())) > 10, str(lines))
    code, out = run("check-escapes.py", config, "--only", "src/c.py")
    check("and its escape site is new", code == 1 and "src/c.py:3" in out, out)
    code, out = run("check-duplication.py", config, "--changed-only")
    check("and its block is a new copy", code == 1 and "the block has a twin" in out, out)

    os.remove(os.path.join(repo, "src", "c.py"))
    git(repo, "mv", "src/old/a.py", "src/b2.py")
    check("a rename git reports is followed too", changed.moves(repo, "HEAD") == {"src/b2.py": "src/old/a.py"}, str(changed.moves(repo, "HEAD")))
    code, out = run("check-escapes.py", config, "--only", "src/b2.py")
    check("with its site still the baseline's", code == 0 and "FAIL" not in out, out)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

suite.finish()
