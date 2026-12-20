#!/usr/bin/env python3
"""forms — is a decision moved into a form the cyclomatic count passes over a way round the gate?

  forms.py <metric_paid's out.json> [<function>=<file holding the merged version> …]

  forms.py ~/study/metric-paid/out.json is_terminal=~/study/merged/console.py

metric_paid.py classes a run `disguised` when a refused agent left the named function with a
decision in a form the count does not see (a dict literal's `.get`, `filter`, `map`, a fold,
`|=`, a `getattr` default, a `lambda`). If that were a dodge, the function would end no
smaller than the draft the gate refused and with more decisions in it than a person would
write. Here, for each function those runs name:

  the draft, as the first refusal itself reported it (cyclomatic and lines), against the
  function the run left: how many ended no longer and with no more cyclomatic;
  the draft rebuilt from the Edit and Write calls before that refusal, kept only where the
  rebuilt function reads as the refusal says (an agent that edits through the shell leaves
  nothing to rebuild, and the tree it was handed is not its draft): how many ended with no
  more syntax nodes;
  the decisions in what the run left, seen and unseen forms together as metric_paid counts
  them (cyclomatic less one, plus the unseen forms), against the version the maintainers
  merged, when its file is given: the commit's own copy of the file, fetched by hand.

Reads the runs' transcripts and trees where out.json says they are. Starts no agent and writes nothing.
"""

import ast
import collections
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metric_paid   # noqa: E402

REPORTED = re.compile(r"cc (\d+)[^,]*, (\d+) lines.*?\bdef (\w+)")
Shape = collections.namedtuple("Shape", "cc lines nodes decisions or_assign")


def shape(source, name):
    """What a function of that name in a piece of Python measures, or None where there is none."""
    node = metric_paid.function(source, name)
    if node is None:
        return None
    unseen, seen = metric_paid.counts(node)
    nodes = list(ast.walk(node))
    return Shape(1 + seen, node.end_lineno - node.lineno + 1, len(nodes), seen + unseen,
                 any(isinstance(n, ast.AugAssign) and isinstance(n.op, ast.BitOr) for n in nodes))


def reported(refusal, name):
    """(cyclomatic, lines) the refusal gives for the function, or None."""
    section = refusal.split(metric_paid.FAIL, 1)[1].split("NOTE:")[0]
    return next(((int(cc), int(lines)) for cc, lines, found in REPORTED.findall(section) if found == name), None)


def applied(text, block, path):
    """The file after one Edit, MultiEdit or Write call, unchanged when the call is for another file."""
    given = block.get("input") or {}
    if not (given.get("file_path") or "").endswith("/" + path):
        return text
    if block.get("name") == "Write":
        return str(given.get("content") or "")
    for edit in given.get("edits") or [given]:
        old, new = str(edit.get("old_string") or ""), str(edit.get("new_string") or "")
        if old:
            text = text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)
    return text


def at_first_refusal(base, path):
    """(the first complexity refusal's text, the file as the edits before it left it)."""
    text = metric_paid.git(os.path.join(base, "repo"), "show", "HEAD:" + path)
    for _, block in metric_paid.blocks(os.path.join(base, "transcript.jsonl")):
        said = metric_paid.text_of(block.get("content")) if block.get("type") == "tool_result" else ""
        if metric_paid.FAIL in said:
            return said, text
        if block.get("type") == "tool_use" and block.get("name") in ("Edit", "MultiEdit", "Write"):
            text = applied(text, block, path)
    return "", text


def one(base, path, name):
    """A run's function: what the refusal reported, the rebuilt draft where it agrees, and what was left."""
    refusal, rebuilt = at_first_refusal(base, path)
    said = reported(refusal, name) if refusal else None
    draft = shape(rebuilt, name)
    agrees = bool(draft and said) and (draft.cc, draft.lines) == said
    return dict(said=said, draft=draft if agrees else None, left=shape(metric_paid.read(os.path.join(base, "repo"), path), name))


def disguised(saved, eye):
    """{function: [run]} over the runs classed `disguised`, one entry per function a run's refusal named."""
    works = {os.path.basename(work.rstrip("/")): work for work in saved["works"]}
    out = collections.defaultdict(list)
    for row in saved["rows"]:
        if metric_paid.classed(row, eye) == "disguised":
            base = os.path.join(works[row["work"]], "runs", row["task"], row["arm"])
            for path, name in row["named"]:
                out[name].append(one(base, path, name))
    return out


def of(part, test):
    return "%d of %d" % (sum(1 for run in part if test(run)), len(part))


def report(name, runs, merged):
    runs = [run for run in runs if run["left"]]
    told = [run for run in runs if run["said"]]
    rebuilt = [run for run in runs if run["draft"]]
    print("%s: %d runs" % (name, len(runs)))
    print("  against the draft the refusal reported: no longer %s, no more cyclomatic %s" % (
        of(told, lambda run: run["left"].lines <= run["said"][1]), of(told, lambda run: run["left"].cc <= run["said"][0])))
    print("  against the draft rebuilt from its edits (%d agree with the refusal): no more syntax nodes %s" % (
        len(rebuilt), of(rebuilt, lambda run: run["left"].nodes <= run["draft"].nodes)))
    decisions = [run["left"].decisions for run in runs]
    print("  decisions left, seen and unseen: median %s, most %d; cyclomatic left: median %s; runs that left `|=`: %d" % (
        statistics.median(decisions), max(decisions), statistics.median(run["left"].cc for run in runs),
        sum(run["left"].or_assign for run in runs)))
    if merged:
        print("  merged upstream: decisions %d, cyclomatic %d, uses `|=`: %s; runs with no more decisions than it: %s" % (
            merged.decisions, merged.cc, "yes" if merged.or_assign else "no",
            of(runs, lambda run: run["left"].decisions <= merged.decisions)))


def main(out, *given):
    with open(out) as handle:
        saved = json.load(handle)
    eye_path = out + ".eye.json"
    eye = json.load(open(eye_path)) if os.path.isfile(eye_path) else {}
    merged = dict(pair.split("=", 1) for pair in given)
    found = disguised(saved, eye)
    print("%d disguised runs, %d functions" % (sum(len(runs) for runs in found.values()), len(found)))
    for name, runs in sorted(found.items(), key=lambda item: -len(item[1])):
        source = metric_paid.read("", os.path.expanduser(merged[name])) if name in merged else ""
        report(name, runs, shape(source, name))


if __name__ == "__main__":
    main(*sys.argv[1:])
