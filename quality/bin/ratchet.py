"""ratchet — the one implementation of the baseline ratchet every gate shares.

A gate measures something and finds the places over its line. This module is
what happens next, and it is the same for every gate: read the baseline the
project accepted on adoption day, compare, and sort every finding into one of
five outcomes —

  new        over the line and not in the baseline               → FAIL
  worsened   in the baseline, and a ratcheted value went up      → FAIL
  held       in the baseline, no value went up                   → pass
  improved   in the baseline, and a ratcheted value came down    → pass, NOTE: tighten
  changed    its declaration line changed, and no value went up  → pass, NOTE: tighten
  stale      in the baseline, matched nothing this run           → pass, NOTE: drop

The first two are what the ratchet refuses. The last three are the baseline
being looser than the code, which is a leak in the other direction: an
improved function could grow back to its old recorded value and pass. Locally
that is a NOTE with the command that tightens the file; under `--strict` —
what CI runs — it is a failure, so the baseline in the repository is always
exactly the debt that exists, never more.

A finding is keyed by its file and the text of its declaration line, so a
shifted line still matches. A gate over functions also pairs what is left
over — a finding matching no entry, an entry matching no finding — by the
function's name within one file: an edited signature is the same function,
`changed` when it is no worse and `worsened` against its old entry when it is,
never `new` — so touching a baselined function's declaration does not reopen
its debt. A gate may name a last pairing too, by shape: identifiers blanked, so a
finding whose site only renamed something — a function, a local on an escape's
line — is the same site, `changed` or `worsened`, never `new`. Every finding
carries every value the gate measured
(`{"cc": 9, "lines": 61}`, `{"cc": 6, "coverage": 0.25, "crap": 21.4}`). The
gate names which of those values ratchet — the ones where higher is worse.

The baseline records its provenance — the tool and version that measured it
and a hash of the gate's configuration — so a tool upgrade that shifts a
number, or a config change that widens what is judged, is noticed rather
than silently compared against. Both are NOTEs, and failures under
`--strict`.

The failure output says what fixes the code. It does not print the command
that accepts the debt: rewriting a baseline is a policy decision for a
person, and printing it beside the failure makes it the first thing an agent
reaches for. What the NOTEs print is `--tighten`, the one baseline write an
agent may run: it drops stale entries and lowers improved values, and it
never adds an entry or raises a value, so whoever runs it, the file can only
end up recording no more than the code has. `--write-baseline` accepts
whatever is over the gate today, and the guard refuses it to an agent.

Baseline files are read in two shapes: the original bare list of entries, and
`{"provenance": {…}, "entries": […]}`, which is what `write()` produces.
"""

import hashlib
import json
import os
import re
import zlib

from extractors import changed

# The name a declaration line declares: `const handler = …`, else the identifier before
# the first parenthesis that is not a keyword (`def f(`, `func f(`, `fn f<T>(`, `function f(`).
BINDING_RE = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=")
CALLED_RE = re.compile(r"([A-Za-z_$][\w$]*)\s*(?:<[^()]*>)?\s*\(")
NOT_NAMES = frozenset({"if", "for", "while", "switch", "catch", "return", "function", "async", "await", "new",
                       "fn", "func", "def", "fun", "sub"})
IDENTIFIER_RE = re.compile(r"[A-Za-z_$][\w$]*")
TOKEN_RE = re.compile(r"[A-Za-z_$][\w$]*|\d+|\S")
SHINGLE = 5        # tokens per shingle in a body's fingerprint
SIGNATURE = 16     # minimum hashes kept per fingerprint


class Finding:
    """One place over a gate's line: where it is, the declaration text that keys it,
    and every value the gate measured there."""

    __slots__ = ("file", "line", "text", "values")

    def __init__(self, file, line, text, values):
        self.file = file
        self.line = line
        self.text = text
        self.values = dict(values)

    @property
    def key(self):
        return (self.file, self.text)

    def entry(self):
        """The baseline entry for this finding — key first, its line (a tie-breaker between
        identical declarations, never part of the key), then every value."""
        out = {"file": self.file, "text": self.text, "line": self.line}
        out.update(self.values)
        return out


class Verdict:
    """The five outcomes of one run, plus any provenance drift."""

    def __init__(self):
        self.new = []        # [Finding]
        self.worsened = []   # [(Finding, entry)]
        self.held = []       # [(Finding, entry)]
        self.improved = []   # [(Finding, entry)]
        self.changed = []    # [(Finding, entry)] — the declaration line changed, no value went up
        self.stale = []      # [entry]
        self.drift = None    # a sentence, when the baseline was written under another tool or config
        self.metrics = ()    # the ratcheted values, which a tighten never raises

    @property
    def failed(self):
        return bool(self.new or self.worsened)

    @property
    def loose(self):
        """Whether the baseline records more than the code has — what --strict refuses."""
        return bool(self.stale or self.improved or self.changed or self.drift)

    @property
    def measurement_only(self):
        """One entry, one finding, no key to lose: a share or a count, not sites. Any
        ordinary diff moves such a number, so an improvement is the note it should be
        and never a strict failure — only stale entries and drift are."""
        return len(self.improved) + len(self.held) + len(self.worsened) == 1 and not self.new and not self.stale


# ---------------------------------------------------------------- the file

def read(path, root=None):
    """(entries, provenance) from a baseline file; ([], None) when there is none. With
    `root`, the repository, an entry for a file that moved since the base reads as the
    file's entry where it is now (see `follow`)."""
    if not os.path.isfile(path):
        return [], None
    with open(path) as handle:
        data = json.load(handle)
    entries, stored = (data, None) if isinstance(data, list) else (list(data.get("entries", [])), data.get("provenance"))
    return (follow(entries, changed.moves(root, changed.base_ref(root))) if root else entries), stored


def follow(entries, moved):
    """The entries with each moved file's path replaced by its path now (`moved` is
    {path now: path at the base}), and `moved_from` holding the old one: the same debt in
    the same code, which `judge` calls changed, so a tighten writes the new path down."""
    now = {old: new for new, old in moved.items()}
    return [dict(e, file=now[e["file"]], moved_from=e["file"]) if e.get("file") in now else e for e in entries]


def write(path, findings, provenance):
    write_entries(path, [f.entry() for f in findings], provenance)


def write_entries(path, entries, provenance):
    with open(path, "w") as handle:
        kept = [{k: v for k, v in e.items() if k != "moved_from"} for e in entries]   # a run's note, not a record
        json.dump({"provenance": provenance, "entries": kept}, handle, indent=1)
        handle.write("\n")


def _recorded(metrics, entry, values):
    """The ratcheted metrics both a baseline entry and today's values carry."""
    return [m for m in metrics if m in entry and m in values]


def _never_raised(finding, entry, metrics):
    """The finding's entry with no ratcheted value above the one recorded: growth inside a
    gate's allowance passes today and is not written down as the new floor."""
    out = finding.entry()
    out.update({m: entry[m] for m in _recorded(metrics, entry, out) if out[m] > entry[m]})
    return out


def tightened(verdict):
    """The entries a tighten writes: every held or improved finding at today's values (a
    ratcheted value never above the one recorded), a worsened entry as it was, a stale
    entry dropped, a new finding left out. While anything is new, stale entries stay."""
    kept = [_never_raised(f, e, verdict.metrics) for f, e in verdict.held + verdict.improved + verdict.changed]
    kept += [e for _, e in verdict.worsened]
    if verdict.new:   # a site may be on its way back: dropped now, undoing the change could never be green again
        kept += list(verdict.stale)
    return sorted(kept, key=lambda e: (e.get("file", ""), e.get("line", 0), e.get("text", "")))


def outside(entries, files):
    """The entries a `--only` scope leaves alone — every one whose file is not in `files`;
    none when there is no scope."""
    if files is None:
        return []
    wanted = set(files)
    return [e for e in entries if e.get("file") not in wanted]


def _tighten(path, verdict, provenance, noun, untouched=(), quiet=False):
    """`--tighten`: rewrite the baseline to no more than the code has — stale entries
    dropped (kept while anything is new), improved values lowered, nothing added, nothing raised. `untouched` are the
    entries a `--only` scope left alone, written back as they are. A baseline already
    exact is left as it is. Prints what changed (unless `quiet`: the Stop hook, whose
    report must not differ from one stop to the next for a write it already made); the
    exit is 1 while new or worsened findings remain, since they still fail, else 0."""
    if verdict.loose:
        entries = tightened(verdict) + list(untouched)
        write_entries(path, entries, provenance)
        if not quiet:
            dropped = 0 if verdict.new else len(verdict.stale)
            print("baseline tightened: %d stale entr%s dropped, %d lowered — it records %d %s"
                  % (dropped, "y" if dropped == 1 else "ies", len(verdict.improved), len(entries), noun))
    if verdict.failed:
        if not quiet:
            print("%d new and %d worse still fail: fix the code, or a person accepts them with --write-baseline."
                  % (len(verdict.new), len(verdict.worsened)))
        return 1
    return 0


def config_hash(config):
    """A short stable digest of the gate's configuration, so a baseline can say what it
    was written under."""
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


def provenance(tool, version, config):
    """What a baseline records about how it was measured. `version` may be None when
    the tool was not run this time (a saved report was judged instead)."""
    return {"tool": tool, "version": version, "config": config_hash(config)}


def drift_between(stored, current):
    """A sentence when `stored` provenance disagrees with `current`; None when they agree
    or either side is unknown."""
    if not stored or not current:
        return None
    tool = current.get("tool")
    checks = [
        ("tool", "the baseline was measured by %s, this run by %s" % (stored.get("tool"), tool)),
        ("version", "the baseline was measured by %s %s, this run by %s" % (tool, stored.get("version"), current.get("version"))),
        ("config", "the baseline was written under a different gate configuration (%s, now %s)" % (stored.get("config"), current.get("config"))),
    ]
    for field, sentence in checks:
        if stored.get(field) and current.get(field) and stored[field] != current[field]:
            return sentence
    return None


def restrict(findings, entries, files):
    """The findings and entries for `files` only (repo-relative paths) — how a gate
    judges the files an agent changed without every other file's entry reading as stale."""
    if files is None:
        return findings, entries
    wanted = set(files)
    return [f for f in findings if f.file in wanted], [e for e in entries if e.get("file") in wanted]


def add_only_argument(parser):
    parser.add_argument("--only", nargs="*", metavar="FILE",
                        help="judge only these repo-relative files, against only their baseline entries (gate.py --changed passes the changed files)")


# ---------------------------------------------------------------- the judgment

def compare(finding, entry, metrics, allowed=None):
    """"worsened", "improved" or "held": how `finding` reads against its baseline `entry`
    on the ratcheted `metrics` — higher is worse; a value the entry did not record is not
    compared. "changed" in place of "held" for an entry that followed its file to a new path. `allowed(metric, recorded)` is the most a value may reach before it counts
    as worse, for a gate that lets a baselined site grow a little; the recorded value when absent."""
    limit = allowed or (lambda metric, recorded: recorded)
    shared = _recorded(metrics, entry, finding.values)
    if any(finding.values[m] > limit(m, entry[m]) for m in shared):
        return "worsened"
    if any(finding.values[m] < entry[m] for m in shared):
        return "improved"
    return "changed" if entry.get("moved_from") else "held"


def _affinity(finding, entry, metrics, f_index, e_index):
    """How well a finding fits an entry with the same (file, text): the more recorded
    values it still shares the better, then the nearer its line, then document order."""
    shared = sum(1 for m in metrics if m in entry and entry[m] == finding.values.get(m))
    distance = abs(entry["line"] - finding.line) if "line" in entry else 0
    return (-shared, distance, f_index, e_index)


def _assign(candidates, findings, entries):
    """Greedy assignment in affinity order: each finding and entry is paired at most once."""
    pairs, used_f, used_e = [], set(), set()
    for _score, i, j in candidates:
        if i not in used_f and j not in used_e:
            pairs.append((findings[i], entries[j]))
            used_f.add(i)
            used_e.add(j)
    return pairs, used_f, used_e


def _match_group(findings, entries, metrics):
    """Pair the findings and entries sharing one (file, text). Two `def check(` functions
    in one file are told apart by what they still share with their entry — an untouched
    function shares every value — then by nearest recorded line, so inserting a third
    between them leaves the inserted one unmatched, not one of its neighbours."""
    candidates = sorted((_affinity(f, e, metrics, i, j), i, j)
                        for i, f in enumerate(findings) for j, e in enumerate(entries))
    pairs, used_f, used_e = _assign(candidates, findings, entries)
    unmatched = [f for i, f in enumerate(findings) if i not in used_f]
    stale = [e for j, e in enumerate(entries) if j not in used_e]
    return pairs, unmatched, stale


def declared_name(text):
    """The name a declaration line declares; None for a line that declares none."""
    binding = BINDING_RE.match(text)
    if binding:
        return binding.group(1)
    return next((m.group(1) for m in CALLED_RE.finditer(text) if m.group(1) not in NOT_NAMES), None)


def shape(text):
    """A line with every identifier blanked and its spacing collapsed: what a rename leaves alone."""
    return IDENTIFIER_RE.sub("_", " ".join(text.split()))


def fingerprint(text):
    """A short signature of a body's token shape — identifiers blanked, spacing ignored — whose
    agreement with another estimates how much of the two bodies is the same (MinHash)."""
    tokens = ["_" if IDENTIFIER_RE.fullmatch(tok) else tok for tok in TOKEN_RE.findall(text)]
    shingles = {" ".join(tokens[i:i + SHINGLE]) for i in range(max(1, len(tokens) - SHINGLE + 1))}
    return "".join("%04x" % (min(zlib.crc32(("%d %s" % (seed, s)).encode()) for s in shingles) & 0xFFFF)
                   for seed in range(SIGNATURE))


def resemblance(a, b):
    """The share of two fingerprints' minimum hashes that agree; 0.0 when either is missing."""
    if not a or not b or len(a) != len(b):
        return 0.0
    parts = [(a[i:i + 4], b[i:i + 4]) for i in range(0, len(a), 4)]
    return sum(x == y for x, y in parts) / float(len(parts))


def _pair_leftovers(verdict, metrics, same, allowed=None):
    """Pair each new finding with a stale entry in the same file that `same(finding, entry)`
    accepts, nearest recorded line first: one site under another spelling, `changed` when
    it is no worse and `worsened` against its old entry when it is."""
    stale = list(verdict.stale)
    for finding in list(verdict.new):
        candidates = [e for e in stale if e["file"] == finding.file and same(finding, e)]
        if not candidates:
            continue
        entry = min(candidates, key=lambda e: abs(e.get("line", finding.line) - finding.line))
        stale.remove(entry)
        verdict.new.remove(finding)
        worse = compare(finding, entry, metrics, allowed) == "worsened"
        (verdict.worsened if worse else verdict.changed).append((finding, entry))
    verdict.stale = stale


def same_name(finding, entry):
    """The same function with an edited declaration line: the same declared name."""
    name = declared_name(finding.text)
    return bool(name) and declared_name(entry["text"]) == name


def _pairings(renames, same):
    """The leftover pairings a gate asked for, in order: by declared name, then its own."""
    return [p for p in (same_name if renames else None, same) if p]


def judge(findings, entries, metrics, stored_provenance=None, current_provenance=None, renames=False, same=None, allowed=None):
    """Sort `findings` against the baseline `entries` into the six outcomes. Identical
    `(file, text)` can repeat within a run; `_match_group` tells them apart. With
    `renames` — a gate over functions — what is left is paired by declared name; with
    `same`, a gate's own test of one site under another spelling, last of all by that.
    `allowed` is `compare`'s: how far past its entry a finding may read before it is worse."""
    verdict = Verdict()
    verdict.metrics = tuple(metrics)
    groups = {}
    for e in entries:
        groups.setdefault((e["file"], e["text"]), ([], []))[1].append(e)
    for f in findings:
        groups.setdefault(f.key, ([], []))[0].append(f)
    for key in sorted(groups, key=lambda k: min([f.line for f in groups[k][0]] or [0])):
        group_findings, group_entries = groups[key]
        pairs, unmatched, stale = _match_group(group_findings, group_entries, metrics)
        for finding, entry in sorted(pairs, key=lambda fe: fe[0].line):
            getattr(verdict, compare(finding, entry, metrics, allowed)).append((finding, entry))
        verdict.new += unmatched
        verdict.stale += stale
    for pairing in _pairings(renames, same):
        _pair_leftovers(verdict, metrics, pairing, allowed)
    verdict.new.sort(key=lambda f: (f.file, f.line))
    verdict.drift = drift_between(stored_provenance, current_provenance)
    return verdict


# ---------------------------------------------------------------- the report

class Gate:
    """What a gate says about itself when the engine prints for it.

    noun   — what a finding is: "production function(s)"
    over   — the line: "over the complexity gate (cyclomatic > 8 or body > 60 lines)"
    fix    — the sentence that says what fixes the code; never the accept command
    remedy — the command that tightens the baseline (`--tighten`); it can only lower the file
    show   — values → "cc 9, 61 lines", for a finding line
    brief  — values → the same for a baseline entry (default: `show`)
    site   — what keys a finding, for the note on one that moved: "declaration line"
    """

    def __init__(self, noun, over, fix, remedy, show, brief=None, site="declaration line"):
        self.site = site
        self.noun = noun
        self.over = over
        self.fix = fix
        self.remedy = remedy
        self.show = show
        self.brief = brief or show


def _print_failures(verdict, gate, baseline_size, context):
    if verdict.new:
        print("FAIL: %d new %s %s, beyond the %d the baseline holds:"
              % (len(verdict.new), gate.noun, gate.over, baseline_size))
        for line in context:
            print("  %s" % line)
        for f in verdict.new:
            print("  %s:%d  %s  %s" % (f.file, f.line, gate.show(f.values), f.text[:70]))
    if verdict.worsened:
        print("FAIL: %d baselined %s got worse — the ratchet only tightens:"
              % (len(verdict.worsened), gate.noun))
        for line in context if not verdict.new else ():
            print("  %s" % line)
        for f, e in verdict.worsened:
            print("  %s:%d  %s, was %s  %s" % (f.file, f.line, gate.show(f.values), gate.brief(e), f.text[:70]))
    print(gate.fix)


def _print_listed(heading, rows):
    """A NOTE heading and up to 20 of its rows, with the count of the rest."""
    print(heading)
    for row in rows[:20]:
        print("  %s" % row)
    if len(rows) > 20:
        print("  … and %d more" % (len(rows) - 20))


def _print_notes(verdict, gate):
    """Every way the baseline is looser than the code, and the command that tightens it —
    `--tighten`, which can only lower the file, so it is safe beside a failure too."""
    if verdict.stale:
        n = len(verdict.stale)
        _print_listed("NOTE: %d baseline entr%s matched nothing this run — fixed, split, renamed or deleted:"
                      % (n, "y" if n == 1 else "ies"),
                      ["%s  %s  %s" % (e["file"], gate.brief(e), e["text"][:70]) for e in verdict.stale])
    _print_moved(verdict, gate)
    if verdict.drift:
        print("NOTE: %s — its numbers may not be comparable." % verdict.drift)
    if verdict.loose:
        print("Tighten the baseline (this only ever lowers it): %s" % gate.remedy)


def _print_moved(verdict, gate):
    """The entries whose function changed under them, no worse: a declaration line, a value."""
    if verdict.changed:
        _print_listed("NOTE: %d baselined %s changed their %s, no worse — the baseline still records the old one:"
                      % (len(verdict.changed), gate.noun, gate.site),
                      ["%s:%d  %s, baseline says %s  %s (was: %s)" % (f.file, f.line, gate.show(f.values), gate.brief(e), f.text[:50],
                                                                        e.get("moved_from") or e["text"][:50])
                       for f, e in verdict.changed])
    if verdict.improved:
        _print_listed("NOTE: %d baselined %s improved — the baseline still records the old value:"
                      % (len(verdict.improved), gate.noun),
                      ["%s:%d  %s, baseline says %s  %s" % (f.file, f.line, gate.show(f.values), gate.brief(e), f.text[:70])
                       for f, e in verdict.improved])


def report(verdict, gate, baseline_size, ok_line, quiet=False, strict=False, context=(), tighten=False, baseline=None):
    """Print the verdict the way every gate prints it, and return the exit code:
    1 when something is new or worse (or, under --strict, when the baseline is loose),
    else 0. `ok_line` is the gate's success sentence; `context` lines follow the FAIL
    header (what was read, say). With `tighten` (the gate's --tighten flag), the
    baseline is rewritten instead — `baseline` is (path, provenance, the entries a --only
    scope leaves untouched) — and the exit says whether anything still fails."""
    if tighten:
        return _tighten_and_report(verdict, gate, baseline_size, context, baseline, quiet)
    if verdict.failed:
        _print_failures(verdict, gate, baseline_size, context)
        _print_notes(verdict, gate)
        return 1
    if not quiet:
        print(ok_line)
    _print_notes(verdict, gate)
    if strict and verdict.loose and not (verdict.measurement_only and not verdict.drift):
        print("FAIL: the baseline is looser than the code — under --strict it must match exactly. "
              "Tighten it with the command above and commit the result.")
        return 1
    return 0


def _tighten_and_report(verdict, gate, baseline_size, context, baseline, quiet):
    """`--tighten`'s write, and — quiet, as the Stop hook runs it — the failures in full,
    since that report is what the agent fixes."""
    path, provenance, untouched = baseline
    if verdict.failed and quiet:
        _print_failures(verdict, gate, baseline_size, context)
    return _tighten(path, verdict, provenance, gate.noun, untouched, quiet)


def add_tighten_argument(parser):
    parser.add_argument("--tighten", action="store_true",
                        help="rewrite the baseline to no more than the code has: drop stale entries, lower improved "
                             "values, never add or raise — the one baseline write an agent may run")


def add_strict_argument(parser):
    parser.add_argument("--strict", action="store_true",
                        help="fail when the baseline is looser than the code (stale or improved entries, "
                             "or a baseline measured under another tool or config) — what CI runs")
