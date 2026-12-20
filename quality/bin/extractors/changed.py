"""changed — which lines the working tree changed against a base, from git.

`base_ref()` picks what to diff against: an explicit ref, else the pull
request's base when CI says so (`GITHUB_BASE_REF`), else the merge-base with
the default branch, else HEAD — so on the default branch with nothing pushed
"changed" means uncommitted. `changed_lines()` reads `git diff -U0` from that
base to the working tree, plus every line of every untracked file, as
{repo-relative path: set of line numbers}. A file that only moved changed no line:
`moves()` pairs each path with the one it came from, a rename git reports or an
untracked file that reads like one the working tree deleted, and a moved file's
changed lines are those that differ from where it was. `worktrees()` names the other
checkouts of the same repository, which a report written in one of them names.
"""

import difflib
import os
import re
import subprocess

SIMILAR = 0.5      # git's own threshold for calling two files one file that moved
PAIRS_MAX = 400    # untracked x deleted pairs compared by content when the file names differ
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class ChangedError(Exception):
    """git could not be read; the message says why."""


def _git(repo, *args):
    proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return proc.returncode, proc.stdout


def _exists(repo, ref):
    return _git(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0] == 0


def base_ref(repo, explicit=None):
    """The ref to diff against — see the module docstring for the order."""
    if explicit:
        return explicit
    pr_base = os.environ.get("GITHUB_BASE_REF")
    if pr_base and _exists(repo, "origin/" + pr_base):
        return "origin/" + pr_base
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if _exists(repo, candidate):
            code, base = _git(repo, "merge-base", candidate, "HEAD")
            if code == 0 and base.strip():
                return base.strip()
    return "HEAD"


def _parse_diff(out):
    changed = {}
    current = None
    for line in out.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            current = None if name == "/dev/null" else (name[2:] if name.startswith("b/") else name)
            continue
        match = HUNK_RE.match(line)
        if match and current is not None:
            start, count = int(match.group(1)), int(match.group(2) or 1)
            changed.setdefault(current, set()).update(range(start, start + count))
    return changed


def _untracked_names(repo):
    _, out = _git(repo, "ls-files", "--others", "--exclude-standard")
    return [name for name in out.splitlines() if os.path.isfile(os.path.join(repo, name))]


def _read(repo, name):
    with open(os.path.join(repo, name), errors="replace") as handle:
        return handle.read()


def _at(repo, base, path):
    """The file's text at the base; None when the base has no such file."""
    proc = subprocess.run(["git", "-C", repo, "show", "%s:%s" % (base, path)], capture_output=True)
    return proc.stdout.decode(errors="replace") if proc.returncode == 0 else None


def _status(repo, base):
    """({new path: old path} for the renames git reports, [the paths the working tree deleted])."""
    code, out = _git(repo, "diff", "-M", "--name-status", "--no-color", "--no-ext-diff", base, "--")
    renamed, deleted = {}, []
    for line in out.splitlines() if code == 0 else ():
        parts = line.split("\t")
        if parts[0].startswith("R") and len(parts) == 3:
            renamed[parts[2]] = parts[1]
        elif parts[0] == "D" and len(parts) == 2:
            deleted.append(parts[1])
    return renamed, deleted


def _likeness(old, new):
    """The share of two texts' lines that agree, 0.0 when it cannot reach SIMILAR."""
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines())
    return matcher.ratio() if matcher.quick_ratio() >= SIMILAR else 0.0


def _came_from(text, name, deleted, old_text, wide):
    """The deleted path an untracked file reads like: one of the same file name first, any
    of them when `wide` allows the comparisons. None when nothing is alike enough."""
    pool = [d for d in deleted if os.path.basename(d) == os.path.basename(name)] or (deleted if wide else [])
    scored = [(_likeness(old_text(d), text), d) for d in pool]
    score, path = max(scored, default=(0.0, None))
    return path if score >= SIMILAR else None


def moves(repo, base):
    """{path now: path at the base} for every file that moved: the renames git reports, and
    each untracked file that reads like a file the working tree deleted (the same file name
    and at least half its lines; any name when the pairs to compare are few)."""
    moved, deleted = _status(repo, base)
    names = _untracked_names(repo) if deleted else []
    cache = {}

    def old_text(path):
        if path not in cache:
            cache[path] = _at(repo, base, path) or ""
        return cache[path]

    wide = len(names) * len(deleted) <= PAIRS_MAX
    for name in names:
        origin = _came_from(_read(repo, name), name, [d for d in deleted if d not in moved.values()], old_text, wide)
        if origin:
            moved[name] = origin
    return moved


def _edited(old, new):
    """The lines of `new` that `old` did not have."""
    lines = set()
    for tag, _, _, start, end in difflib.SequenceMatcher(None, old.splitlines(), new.splitlines()).get_opcodes():
        if tag in ("replace", "insert"):
            lines.update(range(start + 1, end + 1))
    return lines


def _untracked(repo, base, changed, moved):
    for name in _untracked_names(repo):
        text = _read(repo, name)
        old = _at(repo, base, moved[name]) if name in moved else None
        whole = range(1, text.count("\n") + 2)
        changed.setdefault(name, set()).update(whole if old is None else _edited(old, text))
    return changed


def changed_lines(repo, base):
    """{repo-relative path: {line, …}} for every line added or changed between `base`
    and the working tree. An untracked file is included in full, unless it moved here from
    a path the base had: then only the lines that differ, and the file is listed even with none."""
    code, out = _git(repo, "diff", "-M", "-U0", "--no-color", "--no-ext-diff", base, "--")
    if code != 0:
        code, out = _git(repo, "diff", "-M", "-U0", "--no-color", "--no-ext-diff", "--")
    if code != 0:
        raise ChangedError("git diff failed in %s" % repo)
    return _untracked(repo, base, _parse_diff(out), moves(repo, base))


def worktrees(repo):
    """(this checkout's top level, [the repository's other worktrees]) as realpaths; ("", [])
    outside git. A report written in the main checkout names its paths, not this one's."""
    code, top = _git(repo, "rev-parse", "--show-toplevel")
    if code != 0 or not top.strip():
        return "", []
    top = os.path.realpath(top.strip())
    _, out = _git(repo, "worktree", "list", "--porcelain")
    listed = [os.path.realpath(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]
    return top, [path for path in listed if path != top]
