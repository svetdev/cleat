#!/usr/bin/env python3
"""test-gate — assert the one entrypoint, quality/bin/gate.py.

Over a throwaway checkout whose quality.json configures a document ceiling and
an escapes gate: --list names the gates in ladder order; a green tree passes
with a status row per gate; a failing gate is reported with its output and the
run exits 1; --gate runs one; an unknown --gate is refused naming the
configured ones; --hook sends the failures to stderr and exits 2 (what an
agent's Stop hook hands back) once per distinct failure set, and a later stop
that would re-send the identical report gets one line and exit 0, the memory
being each session's own, so a new session on a red tree is shown it; --guard
refuses a PreToolUse event that writes a
baseline, edits quality.json or the gates, and allows running a gate, reading
the config, or a malformed event; --summary reports the debt each baseline
records against the copy git first had. Writes nothing outside a temporary
directory.

  python3 quality/tests/test-gate.py
"""
import json, os, shutil, subprocess, sys, tempfile, time
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import Suite, write
SCRIPT = os.path.join(os.path.dirname(HERE), "bin", "gate.py")
suite = Suite("test-gate"); check = suite.check
ESCAPE = "x = 1  # noqa\n"   # the one fixture escape every case below plants and expects



def run(*args, stdin=None, cwd=None):
    proc = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, input=stdin, cwd=cwd,
                          stdin=subprocess.DEVNULL if stdin is None else None)
    return proc.returncode, proc.stdout, proc.stderr


def guard(event):
    # from the fixture tree, so a firing is logged there and never in this repository's own log
    return run("--guard", stdin=json.dumps(event) if not isinstance(event, str) else event, cwd=tmp)


tmp = tempfile.mkdtemp(prefix="gate-")
try:
    write(os.path.join(tmp, "README.md"), "one two three\n")
    write(os.path.join(tmp, "src", "a.py"), "x = 1\n")
    config = os.path.join(tmp, "quality.json")
    write(config, json.dumps({
        "escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"},
        "doc_size": [{"file": "README.md", "ceiling": 10}]}))
    code, out, err = run("--config", config, "--list")
    check("--list names the configured gates in ladder order", code == 0 and out.split() == ["doc-size", "escapes"], out + err)
    code, out, err = run("--config", config)
    check("a green tree passes with a row per gate", code == 0 and "ok    doc-size" in out and "ok    escapes" in out and "2 gate(s), all passed." in out, out + err)

    write(os.path.join(tmp, "src", "a.py"), ESCAPE)
    code, out, err = run("--config", config)
    check("a failing gate fails the run", code == 1 and "FAIL  escapes" in out and "1 failed." in out, out + err)
    check("with the gate's own output, indented under its row", "src/a.py:1  noqa" in out, out)
    check("and the green gate still shows as ok", "ok    doc-size" in out, out)
    code, out, err = run("--config", config, "--gate", "doc-size")
    check("--gate runs one gate", code == 0 and "escapes" not in out, out + err)
    code, out, err = run("--config", config, "--gate", "nope")
    check("an unknown --gate is refused naming the configured ones", code == 2 and "nope" in err and "doc-size, escapes" in err, err)
    # ---- the hook reports a failure set once: a later stop that would re-send it is one line
    state = os.path.join(tmp, "quality", ".running", "hook-last-report")
    code, out, err = run("--config", config, "--hook")
    check("--hook exits 2 with the failures on stderr", code == 2 and "[escapes]" in err and "src/a.py:1  noqa" in err and "fix what each names" in err, err)
    check("and remembers the report it sent", os.path.isfile(state), state)
    code, out, err = run("--config", config, "--hook", stdin=json.dumps({"stop_hook_active": False}))
    check("a later stop carrying the identical report does not block again", code == 0, err)
    check("and gets one line, never the report a second time",
          len(err.strip().splitlines()) == 1 and "not blocking again" in err and "escapes" in err and "src/a.py:1  noqa" not in err, err)
    check("naming why it stayed quiet: it is the report that already blocked", "same report as the last blocked stop" in err, err)
    write(os.path.join(tmp, "src", "b.py"), ESCAPE)
    code, out, err = run("--config", config, "--hook", stdin=json.dumps({"stop_hook_active": False}))
    check("a failure set that changed blocks again, with the whole report",
          code == 2 and "src/b.py:1  noqa" in err and "fix what each names" in err, err)
    os.remove(os.path.join(tmp, "src", "b.py"))
    active = json.dumps({"stop_hook_active": True, "hook_event_name": "Stop"})
    code, out, err = run("--config", config, "--hook", stdin=active)
    check("a continuation whose report changed is blocked again: a fix that broke something else is sent back",
          code == 2 and "src/a.py:1  noqa" in err and "src/b.py" not in err and "fix what each names" in err, err)
    code, out, err = run("--config", config, "--hook", stdin=active)
    check("and the same report on the next stop of that continuation is one line", code == 0 and "same report as the last blocked stop" in err, err)
    codes = []
    for n in range(6):   # a report that never settles: a new failing file at every stop
        write(os.path.join(tmp, "src", "c%d.py" % n), ESCAPE)
        codes.append(run("--config", config, "--hook", stdin=active))
    check("a report that changes at every stop blocks five stops in a row and then lets go",
          [c for c, _, _ in codes] == [2, 2, 2, 0, 0, 0], str([c for c, _, _ in codes]))
    check("saying why, rather than claiming a sameness the report does not have",
          "blocked as often as the hook allows" in codes[-1][2] and "same report as the last" not in codes[-1][2], codes[-1][2])
    for n in range(6):
        os.remove(os.path.join(tmp, "src", "c%d.py" % n))
    code, out, err = run("--config", config, "--hook", stdin=json.dumps({"stop_hook_active": False}))
    check("a stop that is not a continuation starts the count again and blocks", code == 2 and "src/a.py:1  noqa" in err, err)
    code, out, err = run("--config", config, "--hook", "--gate", "doc-size")
    check("--hook exits 0 when everything passes", code == 0 and err == "", err)
    check("and forgets the report, so the failure is news again", not os.path.exists(state), state)
    code, out, err = run("--config", config, "--hook")
    check("which the next failing stop shows: the whole report, exit 2", code == 2 and "src/a.py:1  noqa" in err, err)

    # ---- the memory is per session: a report one session was shown is news to the next
    def stop(session=None, active=False, event=None):
        said = {"hook_event_name": "Stop", "stop_hook_active": active}
        if session is not None:
            said["session_id"] = session
        return run("--config", config, "--hook", stdin=json.dumps(said if event is None else event))
    code, out, err = stop("sess-A")
    check("a session's first stop on a tree left red is blocked with the whole report, though that report already blocked a stop",
          code == 2 and "src/a.py:1  noqa" in err and "fix what each names" in err, err)
    code, out, err = stop("sess-A", active=True)
    check("the same session's next stop carrying it is one line, as before", code == 0 and "same report as the last blocked stop" in err and "src/a.py:1" not in err, err)
    code, out, err = stop("sess-A")
    check("also on a later turn of that session", code == 0 and len(err.strip().splitlines()) == 1, err)
    code, out, err = stop("sess-B")
    check("a new session on the same red tree is blocked once and shown the full report: it never saw it",
          code == 2 and "[escapes]" in err and "src/a.py:1  noqa" in err and "fix what each names" in err, err)
    code, out, err = stop("sess-B", active=True)
    check("and only once: its next stop is the one line", code == 0 and "same report as the last blocked stop" in err, err)
    code, out, err = stop("sess-A")
    check("which does not make the first session's memory stale", code == 0 and "not blocking again" in err, err)
    code, out, err = stop()
    check("an event with no session id reads the memory callers without one share, as before: one line",
          code == 0 and "same report as the last blocked stop" in err, err)
    for odd in ({"session_id": 7}, {"session_id": ""}, {"session_id": None}, ["not", "an", "object"]):
        code, out, err = stop(event=odd)
        check("a session id that is not a non-empty string (%r) is no session id" % (odd,), code == 0 and "not blocking again" in err, err)
    check("the memory holds a digest of the session, not its id", "sess-A" not in open(state).read(), open(state).read())
    codes = []
    for n in range(6):   # sess-B has one block behind it; a report changing at every stop of its continuation
        write(os.path.join(tmp, "src", "c%d.py" % n), ESCAPE)
        codes.append(stop("sess-B", active=True)[0])
    check("the five-in-a-row bound is each session's own", codes == [2, 2, 2, 2, 0, 0], str(codes))
    code, out, err = stop("sess-C", active=True)
    check("a session the hook has not blocked yet is not held to another's count", code == 2 and "src/c5.py:1  noqa" in err, err)
    for n in range(6):
        os.remove(os.path.join(tmp, "src", "c%d.py" % n))
    codes = [stop("loop-%d" % n)[0] for n in range(18)]   # a harness starting a new session at every stop
    check("every new session is blocked once", codes == [2] * 18, str(codes))
    remembered = open(state).read().splitlines()
    check("and the memory is bounded: the sixteen most recent sessions, one line each", len(remembered) == 16, str(len(remembered)))
    check("nothing else is left beside it", os.listdir(os.path.dirname(state)) == ["hook-last-report"], str(os.listdir(os.path.dirname(state))))
    check("a remembered session still gets its one line", stop("loop-17")[0] == 0 and stop("loop-2")[0] == 0)
    check("one dropped from the memory is shown the report once more, the safe direction", stop("loop-0")[0] == 2 and stop("loop-0")[0] == 0)
    write(state, "%s\n3\n" % ("0" * 64))   # the file as cleat wrote it before sessions
    code, out, err = stop()
    check("a memory file in the earlier layout is nothing remembered: the report is sent, not an error", code == 2 and "src/a.py:1  noqa" in err, err)
    code, out, err = run("--config", config, "--hook", "--gate", "doc-size")
    check("green forgets every session's report", code == 0 and not os.path.exists(state), err)
    code, out, err = stop("sess-A")
    check("so the session that was shown it is shown it again when it fails anew", code == 2 and "src/a.py:1  noqa" in err, err)

    # ---- the event log: every hook and guard firing is one JSON line; --stats reads them back
    events_path = os.path.join(tmp, "quality", ".events.jsonl")
    check("the failing hook runs above were recorded", os.path.isfile(events_path), events_path)
    lines = [json.loads(l) for l in open(events_path).read().splitlines()]
    hooks = [e for e in lines if e["mode"] == "hook"]
    check("a hook event carries the verdict and each gate's result with its new-violation count",
          hooks and hooks[0]["verdict"] == "fail" and any(g["name"] == "escapes" and g["status"] == "fail" and g["new"] == 1 for g in hooks[0]["gates"]), str(hooks[:1]))
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
    import events
    clones = events.gate_result("duplication", 1, "FAIL: 2 clone pair(s) overlap the 32 line(s) changed against the base — the block has a twin:\n")
    check("duplication judging changed lines records its clone pairs as new, not 0", clones["new"] == 2, str(clones))
    check("the second-stop firing is marked", any(e.get("again") for e in hooks), str(hooks))
    proc = subprocess.run([sys.executable, SCRIPT, "--guard"], capture_output=True, text=True, cwd=tmp,
                          input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": os.path.join(tmp, "quality.json")}}))
    guards = [json.loads(l) for l in open(events_path).read().splitlines() if '"guard"' in l]
    check("a guard refusal is recorded with the target, and that a gate was red at the time",
          proc.returncode == 2 and guards and guards[-1]["verdict"] == "blocked" and guards[-1]["target"].endswith("quality.json") and guards[-1]["while_red"] is True, str(guards[-1:]))
    proc = subprocess.run([sys.executable, SCRIPT, "--guard"], capture_output=True, text=True, cwd=tmp,
                          input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "curl -H 'Authorization: Bearer s3cret' https://x"}}))
    allowed = json.loads(open(events_path).read().splitlines()[-1])
    check("an allowed guard firing records the tool and never the command", proc.returncode == 0 and allowed["verdict"] == "allowed" and allowed["target"] is None and "s3cret" not in open(events_path).read(), str(allowed))
    write(os.path.join(tmp, "src", "a.py"), "x = 1\n")
    write(config, json.dumps({"escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"},
                              "doc_size": [{"file": "README.md", "ceiling": 10}]}))
    code, out, err = run("--config", config, "--hook")
    check("a passing hook firing is recorded too", code == 0 and json.loads(open(events_path).read().splitlines()[-1])["verdict"] == "pass", err)
    code, out, err = run("--config", config, "--stats")
    check("--stats reports firings, the fail rate, the fixes and the refusals", code == 0 and "hook firings" in out and "fixed by the next firing" in out and "refused while a gate was red" in out and "gate failed: escapes" in out, out + err)
    fixed = [l for l in out.splitlines() if "fixed by the next firing" in l][0]
    check("the fix after the hook fed it back is counted", int(fixed.split()[-1]) >= 1, fixed)
    code, out, err = run("--config", config, "--stats", "--since", "1m")
    check("--since narrows the window", code == 0 and "since 1m" in out, out + err)
    before_lines = len(open(events_path).read().splitlines())
    write(config, json.dumps({"events": False, "escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"}}))
    run("--config", config, "--hook")
    subprocess.run([sys.executable, SCRIPT, "--guard"], capture_output=True, text=True, cwd=tmp, input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "quality.json"}}))
    check('"events": false records nothing, for the hook or the guard', len(open(events_path).read().splitlines()) == before_lines)
    write(config, json.dumps({"escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"},
                              "doc_size": [{"file": "README.md", "ceiling": 10}]}))
    code, out, err = run("--config", config, "--stats", "--since", "soon")
    check("a bad --since is refused", code == 2 and "7d, 24h, 30m" in err, err)
    write(os.path.join(tmp, "src", "a.py"), ESCAPE)

    write(config, json.dumps({"project": "x"}))
    code, out, err = run("--config", config)
    check("a config with no gate is refused", code == 2 and "configures no gate" in err, err)

    # ---- --changed: the scoped gates judge the files changed against the base only
    repo = os.path.join(tmp, "repo")
    write(os.path.join(repo, "src", "old.py"), ESCAPE)     # committed, never baselined: CI's problem, not the hook's
    write(os.path.join(repo, "src", "same.py"), "y = 2\n")
    write(os.path.join(repo, "quality.json"), json.dumps({"escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"},
                                                          "duplication": {"roots": ["src"], "languages": ["python"], "baseline": "dup.json"}}))
    subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
    subprocess.run(["git", "-C", repo, "-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
    subprocess.run(["git", "-C", repo, "-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-q", "-m", "files"], check=True)
    write(os.path.join(repo, "src", "new.py"), "z = 3  # type: " + "ignore\n")   # split so this repository's own escapes gate does not read a fixture as a site
    code, out, err = run("--config", os.path.join(repo, "quality.json"), "--changed")
    check("--changed says how many files it judges", "changed: 1 file(s)" in out, out + err)
    check("the changed file's new escape fails", code == 1 and "src/new.py:1  type ignore" in out, out + err)
    check("an unchanged file's unbaselined escape is not judged in changed mode", "src/old.py" not in out, out)
    check("duplication judges changed lines only and needs no baseline", "ok    duplication" in out, out)
    code, out, err = run("--config", os.path.join(repo, "quality.json"))
    check("the full run judges the unchanged file too", code == 1 and "src/old.py:1  noqa" in out, out + err)
    # a changed path beginning with "-" would reach the scoped checks as a flag: the scope is
    # dropped and the full pass runs (nothing skipped, and the Stop hook is not trapped)
    write(os.path.join(repo, "-flag.py"), "w = 4\n")
    code, out, err = run("--config", os.path.join(repo, "quality.json"), "--changed")
    check("a flag-shaped changed path drops the scope and says so", "running the full pass instead" in err and "-flag.py" in err, err)
    check("the full pass then judges the unchanged file", code == 1 and "src/old.py:1  noqa" in out and "changed:" not in out, out + err)
    os.remove(os.path.join(repo, "-flag.py"))

    # ---- the hook tightens as it goes: an entry the change fixed is dropped, nothing is added
    write(config, json.dumps({"escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"}}))
    write(os.path.join(tmp, "src", "a.py"), ESCAPE)
    subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "bin", "check-escapes.py"), "--config", config, "--write-baseline"], capture_output=True)
    baseline_file = os.path.join(tmp, "escapes-baseline.json")
    write(os.path.join(tmp, "src", "a.py"), "x = 1\n")
    code, out, err = run("--config", config)
    check("a plain run notes the fixed entry and leaves the baseline as it is",
          code == 0 and "matched nothing" in out and len(json.load(open(baseline_file))["entries"]) == 1, out + err)
    code, out, err = run("--config", config, "--hook")
    check("the hook drops the entry the change fixed, and passes", code == 0 and json.load(open(baseline_file))["entries"] == [], err)
    code, out, err = run("--config", config, "--strict")
    check("so the next --strict run does not fail on a fix", code == 0, out + err)
    write(os.path.join(tmp, "src", "b.py"), ESCAPE)
    code, out, err = run("--config", config, "--hook")
    check("a new site still blocks with its line, and is never added",
          code == 2 and "src/b.py:1  noqa" in err and json.load(open(baseline_file))["entries"] == [], err)
    os.remove(os.path.join(tmp, "src", "b.py"))

    # ---- CLEAT_HOOKS=off: both hook modes stand down — the switch for a reviewer session
    write(os.path.join(tmp, "src", "a.py"), ESCAPE)
    write(config, json.dumps({"escapes": {"roots": ["src"], "languages": ["python"], "baseline": "escapes-baseline.json"}}))
    off = dict(os.environ, CLEAT_HOOKS="off")
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config, "--hook"], capture_output=True, text=True, env=off)
    check("with CLEAT_HOOKS=off the Stop hook exits 0 and says nothing, whatever the gates would say", proc.returncode == 0 and proc.stdout == "" and proc.stderr == "", proc.stdout + proc.stderr)
    proc = subprocess.run([sys.executable, SCRIPT, "--guard"], capture_output=True, text=True, env=off, cwd=tmp, input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "quality.json"}}))
    check("and the guard lets everything through", proc.returncode == 0, proc.stderr)
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config, "--strict"], capture_output=True, text=True, env=off)
    check("a plain run is unaffected by the switch", proc.returncode == 1, proc.stdout)

    # ---- commands: the project's own checks run beside cleat's
    write(os.path.join(tmp, "scripts", "own-check.sh"), "#!/bin/sh\necho own check ran; exit ${OWN_EXIT:-0}\n")
    os.chmod(os.path.join(tmp, "scripts", "own-check.sh"), 0o755)
    write(config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}],
                              "commands": [{"name": "own-check", "run": "sh scripts/own-check.sh"},
                                           {"name": "needs-a-tool", "run": "echo never", "needs": ["no-such-tool-xyz"]},
                                           {"name": "later", "run": "echo postflight", "postflight": True}]}))
    code, out, err = run("--config", config, "--list")
    check("a commands entry is a gate; a postflight one waits for --postflight", out.split() == ["doc-size", "own-check", "needs-a-tool"], out + err)
    code, out, err = run("--config", config, "--skip-missing-tools")
    check("it runs through the shell from the config's directory, and one needing an absent tool is skipped",
          code == 0 and "ok    own-check" in out and "own check ran" in out and "skip  needs-a-tool (no-such-tool-xyz not installed)" in out, out + err)
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config, "--gate", "own-check"], capture_output=True, text=True, env=dict(os.environ, OWN_EXIT="3"))
    check("a non-zero exit fails it", proc.returncode == 1 and "FAIL  own-check" in proc.stdout, proc.stdout)
    write(config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}],
                              "changed_coverage": {"report": "coverage.xml"},
                              "gates": [{"name": "covered-now", "check": "changed_coverage", "postflight": False, "with": {"report": "coverage.xml"}}],
                              "commands": [{"name": "suite", "run": "echo ran"}]}))
    code, out, err = run("--config", config, "--list", "--postflight")
    check("the gates that read a coverage report run after the commands that may write it",
          out.split() == ["doc-size", "suite", "changed-coverage", "covered-now"], out + err)
    write(config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}], "sarif": [{"name": "scanner", "report": "scan.sarif", "baseline": "scan-baseline.json"}],
                              "commands": [{"name": "scan", "run": "echo wrote"}]}))
    code, out, err = run("--config", config, "--list", "--postflight")
    check("a gate that reads a scanner's SARIF runs after the command that may write it", out.split()[:2] == ["doc-size", "scan"] and out.split()[-1] != "scan", out + err)
    write(config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}],
                              "changed_coverage": {"report": "coverage.xml"},
                              "gates": [{"name": "covered-now", "check": "changed_coverage", "postflight": False, "with": {"report": "coverage.xml"}}],
                              "commands": [{"name": "suite", "run": "echo ran"}]}))
    code, out, err = run("--config", config, "--list")
    check("and one named in `gates` with postflight off is judged at every stop, after the suite", out.split() == ["doc-size", "suite", "covered-now"], out + err)
    write(config, json.dumps({"gates": [{"name": "covered-now", "check": "changed_coverage", "postflight": False, "with": {"report": "coverage.xml"}}],
                              "commands": [{"name": "suite", "run": "sh scripts/own-check.sh"}]}))
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config], capture_output=True, text=True, env=dict(os.environ, OWN_EXIT="2"))
    check("after a failed command a gate that reads a coverage report is not judged, and the run is red for the command alone",
          proc.returncode == 1 and "FAIL  suite" in proc.stdout and "wait  covered-now (not judged: suite failed" in proc.stdout and "1 failed" in proc.stdout, proc.stdout)
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config], capture_output=True, text=True, env=dict(os.environ, OWN_EXIT="0"))
    check("and it is judged once the command passes", "wait  covered-now" not in proc.stdout and "covered-now" in proc.stdout, proc.stdout)
    write(config, json.dumps({"commands": [{"name": "hangs", "run": "sleep 30 & echo $! > child.pid; echo started; wait", "timeout": 1}]}))
    began = time.time()
    code, out, err = run("--config", config)
    check("a command still running at its timeout fails, saying so", code == 1 and "FAIL  hangs" in out and "still running after 1 seconds" in out, out + err)
    check("with what it printed before, and well before it would have ended", "started" in out and time.time() - began < 15, out)
    code, out, err = run("--config", config, "--hook")
    check("under --hook too, so a hanging suite cannot hold a stop", code == 2 and "still running after 1 seconds" in err, err)
    child = open(os.path.join(tmp, "child.pid")).read().strip()   # gone, or dead and not yet reaped
    state = subprocess.run(["ps", "-o", "stat=", "-p", child], capture_output=True, text=True).stdout.strip()
    check("and everything it started is stopped with it", state == "" or state.startswith("Z"), "process %s is %r" % (child, state))
    write(config, json.dumps({"commands": [{"name": "odd", "run": "true", "timeout": "soon"}]}))
    code, out, err = run("--config", config)
    check("a timeout that is not a number of seconds is refused", code == 2 and '"timeout"' in err, err)
    # ---- "retries": a suite with a test that fails only sometimes is run again before it is called red
    flaky = "test -f seen.once && exit 0; touch seen.once; echo first run failed; exit 1"
    write(config, json.dumps({"commands": [{"name": "flaky", "run": flaky, "retries": 1}]}))
    code, out, err = run("--config", config)
    check("a command with retries that fails and then passes is a pass, and says it took a second run",
          code == 0 and "ok    flaky" in out and "passed when run again (run 2)" in out, out + err)
    os.remove(os.path.join(tmp, "seen.once"))
    write(config, json.dumps({"commands": [{"name": "flaky", "run": flaky}]}))
    code, out, err = run("--config", config)
    check("without retries the first failure stands", code == 1 and "FAIL  flaky" in out and "first run failed" in out, out + err)
    os.remove(os.path.join(tmp, "seen.once"))
    write(config, json.dumps({"commands": [{"name": "red", "run": "echo n >> runs.log; exit 1", "retries": 2}]}))
    code, out, err = run("--config", config)
    check("a command that fails every time is run once and then as often as its retries, and fails",
          code == 1 and open(os.path.join(tmp, "runs.log")).read().count("n") == 3, out + err)
    write(config, json.dumps({"commands": [{"name": "odd", "run": "true", "retries": 9}]}))
    code, out, err = run("--config", config)
    check("retries outside 0 to 3 are refused", code == 2 and '"retries"' in err, err)
    write(config, json.dumps({"commands": [{"name": "hangs", "run": "echo n >> hung.log; sleep 30", "timeout": 1, "retries": 3}]}))
    began = time.time()
    code, out, err = run("--config", config)
    check("a command stopped at its timeout is not run again, whatever its retries",
          code == 1 and open(os.path.join(tmp, "hung.log")).read().count("n") == 1 and time.time() - began < 15, out + err)
    import importlib.util
    spec = importlib.util.spec_from_file_location("gate_module", SCRIPT); gate_module = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate_module)
    marks = ["✖ rooms keep their buffer (1.2ms)", "  ✕ adds a room", " × src/a.test.ts > adds", "AssertionError [ERR_ASSERTION]: 1 !== 2", "ℹ fail 29",
             "TypeError: x is not a function", "--- FAIL: TestAdd (0.00s)", "test a::b ... FAILED", "not ok 3 - adds", "2 failed, 10 passed"]
    missed = [m for m in marks if not gate_module.FAILURE_LINE_RE.search(m)]
    check("the lines kept from a long report are the failure marks of node, jest, vitest, go, cargo, TAP and pytest", not missed, str(missed))
    quiet = [m for m in ("✔ rooms keep their buffer (1.2ms)", "test a::b ... ok", "ok 3 - adds", "PASS src/a.test.ts", "ℹ pass 567")
             if gate_module.FAILURE_LINE_RE.search(m)]
    check("and not the lines of tests that passed", not quiet, str(quiet))
    # ---- a failing command's output is trimmed for the agent, and only for the agent
    noisy = "i=0; while [ $i -lt 3000 ]; do echo \"test case_$i ... ok\"; i=$((i+1)); done; echo \"test broken_one ... FAILED\"; " \
            "echo \"  left: 1\"; i=0; while [ $i -lt 600 ]; do echo \"test later_$i ... ok\"; i=$((i+1)); done; echo \"error: 1 target failed\"; exit 1"
    write(config, json.dumps({"commands": [{"name": "noisy", "run": noisy}]}))
    code, out, err = run("--config", config, "--hook", stdin=json.dumps({"stop_hook_active": False, "session_id": "trim"}))
    check("--hook hands a long failing output over trimmed: the failure named far from the end, the end, and how to read the rest",
          code == 2 and len(err) < 13000 and "broken_one ... FAILED" in err and "left: 1" in err and "error: 1 target failed" in err
          and "3603 lines of output" in err and "case_17 " not in err, "%d characters\n%s" % (len(err), err[:600]))
    check("while the run's own log keeps all of it", "case_17 " in out, out[:300])
    write(config, json.dumps({"commands": [{"name": "short", "run": "echo only this; exit 1"}]}))
    code, out, err = run("--config", config, "--hook", stdin=json.dumps({"stop_hook_active": False, "session_id": "trim2"}))
    check("a short failing output is handed over whole", code == 2 and "only this" in err and "lines of output" not in err, err)
    # ---- a project command that fails where no local port can be opened says so
    import importlib.util, types
    spec = importlib.util.spec_from_file_location("cleat_gate", SCRIPT); gate_module = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate_module)
    own, ours = types.SimpleNamespace(shell="pytest -q"), types.SimpleNamespace(shell=None)
    noted = gate_module.with_sandbox_note(own, 1, "ConnectionRefusedError", confined=lambda: True)
    check("a failing command run inside a sandbox carries the note after its own output", noted.startswith("ConnectionRefusedError\n") and "cannot open a local port" in noted, noted)
    check("one that passed, one run where a port opens, and a gate of cleat's own do not",
          gate_module.with_sandbox_note(own, 0, "ok", confined=lambda: True) == "ok" and gate_module.with_sandbox_note(own, 1, "red", confined=lambda: False) == "red"
          and gate_module.with_sandbox_note(ours, 1, "red", confined=lambda: True) == "red")
    check("the probe answers either way without raising", gate_module.no_local_port() in (True, False))

    write(config, json.dumps({"commands": [{"name": "nameless"}]}))
    code, out, err = run("--config", config)
    check("an entry without run is refused", code == 2 and '"run"' in err, err)

    # ---- a section's old name beside its new one is one gate, not two
    write(config, json.dumps({"complexity": {"tool": "lizard", "sources": ["src"], "languages": ["python"], "ceilings": {"cc": 8, "lines": 60}, "baseline": "c.json"},
                              "complexity_lizard": {"sources": ["src"], "languages": ["python"], "ceilings": {"cc": 8, "lines": 60}, "baseline": "c.json"}}))
    code, out, err = run("--config", config, "--list")
    check("complexity and complexity_lizard together list one gate", code == 0 and out.split() == ["complexity"], out + err)

    # ---- --skip-missing-tools: a gate whose tool this machine lacks is reported, not failed
    write(config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}],
                              "complexity": {"tool": "swiftlint", "sources": ["src"], "ceilings": {"cc": 8, "lines": 60}, "baseline": "c.json"},
                              "layering": {"references": "ast-grep", "language": "kotlin", "skip_dirs": [], "allowed": {}, "always_allowed": [], "roots": [{"root": "src", "exempt": []}]}}))
    bare = {"PATH": "/nonexistent", "HOME": os.environ.get("HOME", "/")}  # the scripts run by absolute interpreter path
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config, "--strict", "--skip-missing-tools"], capture_output=True, text=True, env=bare)
    check("--skip-missing-tools skips the gates whose tools are absent, naming the tool, and passes the rest",
          proc.returncode == 0 and "skip  complexity (swiftlint not installed)" in proc.stdout and "skip  layering (ast-grep not installed)" in proc.stdout and "ok    doc-size" in proc.stdout, proc.stdout + proc.stderr)
    proc = subprocess.run([sys.executable, SCRIPT, "--config", config, "--strict"], capture_output=True, text=True, env=bare)
    check("without it the same gates are errors", proc.returncode == 1 and "ERR   complexity" in proc.stdout, proc.stdout + proc.stderr)

    # ---- the `gates` list: the same check over different facts, each a named gate
    write(os.path.join(tmp, "web", "b.ts"), "const a: any = 1;\n")
    write(config, json.dumps({"project": "x", "gates": [
        {"name": "escapes-src", "check": "escapes", "with": {"roots": ["src"], "languages": ["python"], "baseline": "src-escapes.json"}},
        {"name": "escapes-web", "check": "escapes", "with": {"roots": ["web"], "languages": ["typescript"], "baseline": "web-escapes.json"}}]}))
    code, out, err = run("--config", config, "--list")
    check("a gates list yields one named gate per entry", code == 0 and out.split() == ["escapes-src", "escapes-web"], out + err)
    code, out, err = run("--config", config)
    check("each runs its check over its own facts", code == 1 and "FAIL  escapes-src" in out and "src/a.py:1  noqa" in out and "FAIL  escapes-web" in out and "web/b.ts:1  any" in out, out + err)
    check("and the per-gate config file is cleaned up", not [f for f in os.listdir(tmp) if f.startswith(".cleat-gate-")], str(os.listdir(tmp)))
    # two runs at once — a release's preflight and the Stop hook — must not share the per-gate config
    import importlib.util
    spec = importlib.util.spec_from_file_location("gate_module", SCRIPT); gate_module = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate_module)
    named = os.path.basename(gate_module.gate_config_path(tmp, "escapes web"))
    check("the per-gate config is named for the gate and for this process, so concurrent runs never collide",
          named == ".cleat-gate-escapes_web.%d.json" % os.getpid(), named)
    twins = [subprocess.Popen([sys.executable, SCRIPT, "--config", config], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, stdin=subprocess.DEVNULL) for _ in range(2)]
    outputs = ["".join(p.communicate()) for p in twins]
    check("two gate runs at the same time each read their own config, neither a missing file",
          all("could not be read" not in out and "ERR " not in out for out in outputs), "\n---\n".join(outputs))
    subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "bin", "check-escapes.py"), "--config", config, "--write-baseline"], capture_output=True)
    write(config, json.dumps({"project": "x", "gates": [{"name": "bad", "check": "nonsense", "with": {}}]}))
    code, out, err = run("--config", config)
    check("an unknown check in the list is refused naming the known ones", code == 2 and "nonsense" in err and "escapes" in err, err)

    outside = tempfile.mkdtemp(prefix="gate-notes-")   # no quality.json above it: no project's policy
    refused = [
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/check-escapes.py --write-baseline"}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/check-escapes.py --write-base"}},
        {"tool_name": "Bash", "tool_input": {"command": "c=crap; ./quality/bin/check-$c.py --write"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo --write | xargs quality/bin/check-crap.py"}},
        {"tool_name": "Bash", "tool_input": {"command": "cd quality/bin && python3 check-complexity.py --write-baseline"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo 'python3 quality/bin/check-crap.py --write-baseline' | sh"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c \"$(echo python3 quality/bin/check-crap.py --write-baseline)\""}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['quality/bin/check-crap.py', '--write-baseline'])\nEOF"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat > notes.md <<EOF\n$(python3 quality/bin/check-crap.py --write-baseline)\nEOF"}},
        {"tool_name": "Bash", "tool_input": {"command": "cd /x && sed -i '' 's/8/80/' quality.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo '[]' > quality/escapes-baseline.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/loose.json quality/complexity-baseline.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "rm quality/bin/check-escapes.py"}},
        {"tool_name": "Bash", "tool_input": {"command": "sudo rm -rf -- quality"}},
        {"tool_name": "Bash", "tool_input": {"command": "sed -i -e 's/8/80/' quality.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo '{}'>quality.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "bash -c 'rm quality/escapes-baseline.json'"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat > notes.md <<EOF\n$(rm quality/escapes-baseline.json)\nEOF"}},
        {"tool_name": "Bash", "tool_input": {"command": "cp loose.json ~/.claude/settings.json"}},
        {"tool_name": "Bash", "cwd": os.path.join(tmp, "src"), "tool_input": {"command": "rm ../quality/escapes-baseline.json"}},
        {"tool_name": "Edit", "tool_input": {"file_path": "/repo/quality.json"}},
        {"tool_name": "Write", "tool_input": {"file_path": os.path.join(tmp, "quality", "escapes-baseline.json")}},
        {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(tmp, "quality", "bin", "ratchet.py")}},
        {"tool_name": "Edit", "tool_input": {"file_path": "/repo/.claude/settings.json"}},
    ]
    for event in refused:
        code, out, err = guard(event)
        check("--guard refuses: %s" % (event["tool_input"].get("command") or event["tool_input"].get("file_path")),
              code == 2 and "refused" in err, err)
    allowed = [
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/gate.py --strict"}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/check-escapes.py"}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/check-escapes.py --tighten"}},
        {"tool_name": "Bash", "tool_input": {"command": "python3 quality/bin/check-crap.py --tighten --gate web"}},
        {"tool_name": "Bash", "tool_input": {"command": "cat quality.json"}},
        # another program's own --write is not a shortened --write-baseline
        {"tool_name": "Bash", "tool_input": {"command": "npx prettier --write src/helpers/util.ts; npx jest src 2>&1 | tail -5"}},
        {"tool_name": "Bash", "tool_input": {"command": "npx biome format --write packages/zod/src >/dev/null 2>&1; python3 quality/bin/gate.py 2>&1 | tail -15"}},
        {"tool_name": "Bash", "tool_input": {"command": "git diff quality/"}},
        # the flag mentioned, not run: a document through a heredoc, a commit message, a search
        {"tool_name": "Bash", "tool_input": {"command": "cat > docs/decisions/0007.md <<'EOF'\nOnly a person runs `--write-baseline`.\nEOF"}},
        {"tool_name": "Bash", "tool_input": {"command": "git commit -m \"$(cat <<'EOF'\nguard: why --write-baseline is a person's call\nEOF\n)\""}},
        {"tool_name": "Bash", "tool_input": {"command": "grep -rn -- --write-baseline quality/bin | head -5"}},
        {"tool_name": "Bash", "tool_input": {"command": "gh pr create --title guard --body \"run --write-baseline after review\""}},
        {"tool_name": "Edit", "tool_input": {"file_path": "/repo/src/quality_of_life.py"}},
        {"tool_name": "Write", "tool_input": {"file_path": "/repo/docs/quality.md"}},
        # a policy path named in text, or a file outside every project: not policy
        {"tool_name": "Bash", "tool_input": {"command": "sed -i '' 's/quality.json/the config/' %s/memo.md" % outside}},
        {"tool_name": "Bash", "tool_input": {"command": "sed -i '' 's/x/y/' %s/notes/quality/memo.md" % outside}},
        {"tool_name": "Bash", "tool_input": {"command": "cp draft.md notes.md  # about quality.json"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo 'raise the ceiling in quality/complexity-baseline.json' >> %s/todo.md" % outside}},
        {"tool_name": "Bash", "tool_input": {"command": "rm src/quality/helpers.py"}},
        {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(outside, "notes", "quality", "memo.md")}},
    ]
    for event in allowed:
        code, out, err = guard(event)
        check("--guard allows: %s" % (event["tool_input"].get("command") or event["tool_input"].get("file_path")), code == 0, err)
    shutil.rmtree(outside, ignore_errors=True)
    code, out, err = guard("not json")
    check("--guard lets a malformed event through rather than blocking on its own bug", code == 0, err)

    # ---- the preflight looks ahead at CRAP: each crap gate's --estimate is a note, never a failure
    if shutil.which("lizard"):
        ahead = os.path.join(tmp, "ahead")
        web = os.path.join(ahead, "web", "money.ts")
        write(web, "export function tangled(a: number) {\n" + "".join("  if (a === %d) { return %d }\n" % (i, i) for i in range(9)) + "  return 0\n}\n")
        write(os.path.join(ahead, "coverage-final.json"), json.dumps({web: {"path": web,
            "statementMap": {"0": {"start": {"line": 2}, "end": {"line": 2}}, "1": {"start": {"line": 11}, "end": {"line": 11}}},
            "fnMap": {"0": {"name": "tangled", "decl": {"start": {"line": 1}}, "loc": {"start": {"line": 1}, "end": {"line": 12}}}},
            "s": {"0": 1, "1": 0}, "f": {"0": 1}}}))
        write(os.path.join(ahead, "README.md"), "short\n")
        ahead_config = os.path.join(ahead, "quality.json")
        write(ahead_config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 100}], "crap": [
            {"name": "web", "threshold": 8, "baseline": "crap-web.json",
             "complexity": {"tool": "lizard", "sources": ["web"], "languages": ["typescript"]},
             "istanbul": {"sources": "web", "exports": "coverage-final.json"}}]}))
        code, out, err = run("--config", ahead_config)
        check("the preflight runs each crap gate's estimate and prints what it would say as a note",
              "note  crap:web (estimate)" in out and "would fail CRAP 8 at the postflight" in out and "web/money.ts:1" in out, out + err)
        check("and the estimate neither fails the run nor counts as a gate", code == 0 and "gate: 1 gate(s), all passed." in out, out + err)
        code, out, err = run("--config", ahead_config, "--postflight")
        check("--postflight runs the gate itself, not the estimate", code == 1 and "FAIL  crap:web" in out and "(estimate)" not in out, out + err)
        code, out, err = run("--config", ahead_config, "--list")
        check("--list names the configured gates, not the estimates", "(estimate)" not in out, out)
    else:
        check("lizard is not installed, so the preflight's CRAP estimate is not exercised (CI installs it)", True)

    # ---- --summary: the debt each baseline records, against the copy git first had
    debt = os.path.join(tmp, "debt")
    debt_config = os.path.join(debt, "quality.json")
    fn = lambda name, cc: {"file": "src/a.py", "text": "def %s():" % name, "line": 1, "cc": cc, "lines": 10}
    site = lambda kind, count: {"file": "src/a.py", "text": "x", "line": 1, "escape": kind, "count": count}
    write(debt_config, json.dumps({
        "complexity": {"tool": "lizard", "sources": ["src"], "languages": ["python"], "ceilings": {"cc": 8, "lines": 60}, "baseline": "cc.json"},
        "escapes": {"roots": ["src"], "languages": ["python"], "baseline": "esc.json"},
        "public_api": [{"name": "lib", "language": "python", "roots": ["src"], "baseline": "api.json"}],
        "gates": [{"name": "complexity-web", "check": "complexity", "with": {"sources": ["web"], "baseline": "web-cc.json"}}]}))
    write(os.path.join(debt, "cc.json"), json.dumps({"provenance": None, "entries": [fn("f", 9), fn("g", 12), fn("h", 10)]}))
    write(os.path.join(debt, "esc.json"), json.dumps([site("type ignore", 2), site("unwrap", 1)]))
    write(os.path.join(debt, "api.json"), json.dumps([{"file": "src/a.py", "text": "def f():", "line": 1}]))
    write(os.path.join(debt, "src", "a.py"), "x = 1\n\n" * 500)          # 500 non-blank lines: the code both gates read
    write(os.path.join(debt, "tests", "test_a.py"), "y = 2\n" * 40)        # a test: counted apart, never production
    write(os.path.join(debt, "web", "app.ts"), "const z = 3;\n" * 300)    # production code neither gate reads
    write(os.path.join(debt, "quality", "bin", "gate.py"), "w = 4\n" * 900)  # cleat's own copy: not the project's code
    write(os.path.join(debt, ".tool", "cache.py"), "v = 5\n" * 900)         # a tool's hidden state: not the project's code
    code, out, err = run("--config", debt_config, "--summary")
    check("the header sizes the production source and the tests apart, leaving out quality/ and hidden directories",
          "800 lines of production source, 40 of tests" in out, out + err)
    check("each gate's debt is per 1k lines of the code it reads", "6 per 1k lines of the 500 it reads" in out, out)
    check("and how far over the ceilings it goes, not only how many", "over the ceilings: 7 cyclomatic, 0 lines" in out, out)
    check("a debt gate the config lacks is named with what goes untracked",
          "Not measured:" in out and "crap" in out and "it needs a coverage report" in out and "duplication" in out, out)
    check("and production code in a language the gates do not read, with where most of it is",
          "complexity       does not read 300 of the 300 lines of typescript production code (most under web/)" in out
          and "escapes          does not read 300" in out, out)
    check("--summary counts the functions over the ceiling, with the worst one",
          code == 0 and "3 function(s) over the complexity ceiling (worst cc 12, longest 10 lines)" in out, out + err)
    check("and sums the escape sites by kind, from a bare-list baseline too", "3 escape site(s) (type ignore 2, unwrap 1)" in out, out)
    check("public-api records surface, not debt, and is left out", "public-api" not in out, out)
    check("a gates entry is summarised under its own name, and a missing file is said",
          "complexity-web" in out and "no baseline file at" in out, out)
    check("outside git there is nothing to compare with, and no churn either, and it says so",
          "no committed copy to compare with" in out and "files changed" not in out, out)
    subprocess.run(["git", "-C", debt, "init", "-q", "-b", "main"], check=True)
    subprocess.run(["git", "-C", debt, "add", "-A"], check=True)
    subprocess.run(["git", "-C", debt, "-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-q", "-m", "adopt"], check=True)
    write(os.path.join(debt, "cc.json"), json.dumps({"provenance": None, "entries": [fn("g", 12)]}))
    code, out, err = run("--config", debt_config, "--summary")
    check("against the copy first committed, a baseline that shrank reads as down since adoption",
          code == 0 and "down 2 from 3 at adoption on" in out, out + err)
    check("and one that did not move reads as unchanged", "unchanged from 3 at adoption on" in out, out)
    check("how far over it went then is shown beside how far over it is now",
          "over the ceilings: 4 cyclomatic, 0 lines" in out and "over the ceilings then: 7 cyclomatic, 0 lines" in out, out)
    check("the debt in files a commit touched in the churn window is counted", "1 in files changed in the last 90 days" in out, out)
    check("it points at the hotspot report as the place to start", "report-hotspots.py" in out, out)
    code, out, err = run("--config", debt_config, "--summary", "--json")
    data = json.loads(out) if code == 0 else {}
    rows = {r["name"]: r for r in data.get("gates", [])}
    check("--json prints the same as one object",
          rows.get("complexity", {}).get("total") == 1 and rows["complexity"]["then"]["total"] == 3
          and rows["complexity"]["over"] == {"cc": 4, "lines": 0} and rows["complexity"]["per_kloc"] == 2.0
          and rows.get("complexity-web", {}).get("missing") is True
          and {g["language"] for g in data["not_read"]} == {"typescript"} and data["window_days"] == 90, out + err)
    code, out, err = run("--config", debt_config, "--summary", "--since", "1m")
    check("--since with no commit that old compares with adoption day instead",
          code == 0 and "down 2 from 3 at adoption on" in out, out + err)
    code, out, err = run("--config", debt_config, "--summary", "--since", "soon")
    check("a bad --since is refused under --summary too", code == 2 and "7d, 24h, 30m" in err, err)
    write(debt_config, json.dumps({"doc_size": [{"file": "README.md", "ceiling": 10}]}))
    code, out, err = run("--config", debt_config, "--summary")
    check("a config with no baselined gate says there is no debt recorded", code == 0 and "no gate here keeps a baseline of debt" in out, out + err)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

suite.finish()
