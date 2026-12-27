#!/usr/bin/env python3
"""test-attach — assert quality/bin/attach.py over a throwaway project.

A git repository with Python and TypeScript sources carrying a few escapes, a
tests/ tree with a fixed sleep, a README and a CLAUDE.md: --dry-run writes
nothing and says what it would; attach --into copies quality/ there, writes a
quality.json naming the languages, the documents with ceilings, the test tree
with today's sleep count as the ceiling, and the escapes baseline; the gates
then pass under --strict; the Stop and PreToolUse hooks are in
.claude/settings.json, merged with what was there; the agent block is appended
to CLAUDE.md once; the workflow and CODEOWNERS exist, the latter naming the
origin's owner with --ci and nothing under .github without; attaching again changes nothing; --refresh replaces the
template's files and keeps the project's; --add merges the gates a config
lacks and writes their baselines; and a new escape then fails the gates in
hook mode. Test hygiene and changed-line coverage are written only with
`--with`, and a --force that drops a gate says so. A project that configures
ruff gets its lint and format as a `commands` gate over the changed files —
new findings only, through a stand-in `ruff` on the PATH, so nothing is
installed — and a project that configures none gets none. Writes nothing
outside a temporary directory.

  python3 quality/tests/test-attach.py
"""
import json, os, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import Suite, write, stub_ruff, path_without
SCRIPT = os.path.join(os.path.dirname(HERE), "bin", "attach.py")
suite = Suite("test-attach"); check = suite.check



def read(path):
    with open(path) as handle:
        return handle.read()


def run(*args, env=None):
    proc = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout + proc.stderr


def gate(root, *args, env=None, stdin=None):
    proc = subprocess.run([sys.executable, os.path.join(root, "quality", "bin", "gate.py"), *args],
                          capture_output=True, text=True, cwd=root, env=env, input=stdin, stdin=subprocess.DEVNULL if stdin is None else None)
    return proc.returncode, proc.stdout, proc.stderr


def commit(root):
    subprocess.run(["git", "-C", root, "add", "-A"], check=True)
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x"], check=True)


tmp = tempfile.mkdtemp(prefix="attach-")
try:
    root = os.path.join(tmp, "proj")
    write(os.path.join(root, "src", "app.py"), "import os\n\nx = os.getcwd()  # type: ignore\n")
    write(os.path.join(root, "web", "index.ts"), "const a: any = 1;\n")
    write(os.path.join(root, "web", "util.js"), "// eslint-disable\nexport const b = 1;\n")
    write(os.path.join(root, "tests", "test_app.py"), "import time\n\ndef test_x():\n    time.sleep(1)\n")
    write(os.path.join(root, "node_modules", "dep", "index.ts"), "const z: any = 1;\n")
    write(os.path.join(root, "README.md"), " ".join(["word"] * 120) + "\n")
    write(os.path.join(root, "CLAUDE.md"), "# Project\n\nBe careful.\n")
    write(os.path.join(root, ".claude", "settings.json"), json.dumps({"permissions": {"allow": ["Bash(ls:*)"]}}))
    subprocess.run(["git", "-C", root, "init", "-q"], check=True)
    subprocess.run(["git", "-C", root, "remote", "add", "origin", "git@github.com:acme-org/proj.git"], check=True)

    code, out = run("--into", root, "--dry-run")
    check("--dry-run succeeds and says what it would write", code == 0 and "would attach" in out and "quality.json" in out, out)
    check("--dry-run writes nothing", not os.path.exists(os.path.join(root, "quality.json")) and not os.path.isdir(os.path.join(root, "quality")), out)

    code, out = run("--into", root)
    check("attach succeeds", code == 0, out)
    check("by default nothing is written under .github, and the next steps are local", not os.path.exists(os.path.join(root, ".github")) and "Run python3 quality/bin/gate.py" in out and "attach.py --ci" in out, out)
    code, out_first = run("--into", root, "--ci")
    check("--ci adds the workflow and CODEOWNERS on top", code == 0 and os.path.isfile(os.path.join(root, ".github", "CODEOWNERS")), out_first)
    check("quality/ is copied into the project", os.path.isfile(os.path.join(root, "quality", "bin", "gate.py")) and os.path.isfile(os.path.join(root, "quality", "README.md")), out)
    check("without the template's own plan or baselines", not os.path.exists(os.path.join(root, "quality", "REFACTOR.md"))
          and "quality/bin" not in read(os.path.join(root, "quality", "escapes-baseline.json")), out)
    config = json.load(open(os.path.join(root, "quality.json")))
    check("the languages are detected by file count, node_modules ignored", config["escapes"]["languages"] == ["python", "javascript", "typescript"], str(config.get("escapes")))
    check("the agent's documents get ceilings with a little room, and the README none", {d["file"]: d["ceiling"] for d in config["doc_size"]} == {"CLAUDE.md": 200}, str(config.get("doc_size")))
    check("test hygiene is not written unless asked for", "hygiene" not in config and "hygiene" not in out.split("gates:")[1].splitlines()[0], out)
    check("the escapes baseline is written", os.path.isfile(os.path.join(root, "quality", "escapes-baseline.json")), out)
    check("duplication is attached with its density baseline", "duplication" in config and os.path.isfile(os.path.join(root, "quality", "duplication-baseline.json")), out)
    check("changed-line coverage is not written unless asked for", "changed_coverage" not in config and "coverage" not in out, out)
    check("tests are left out of duplication, and in escapes only a skipped test counts there",
          "*/tests/*" in config["duplication"].get("exclude", []) and "*.test.*" in config["escapes"].get("tests", []), str(config))
    if shutil.which("lizard"):
        check("a baselined function is allowed a little growth", config.get("complexity", {}).get("growth") == {"share": 0.1, "cc": 1, "lines": 5}, str(config.get("complexity")))
        check("and it leaves the tests out: the test tree by name and the files named as tests",
              "*/tests/*" in config.get("complexity", {}).get("exclude", []) and "*.test.*" in config.get("complexity", {}).get("exclude", []), str(config.get("complexity")))
        check("with lizard installed the complexity ratchet is attached", "complexity" in config and os.path.isfile(os.path.join(root, "quality", "complexity-baseline.json")), out)
    else:
        check("without lizard the note says how to reach tier 1", "pip install lizard" in out, out)

    code, gout, gerr = gate(root, "--strict")
    check("the gates pass on day one, under --strict", code == 0 and "all passed" in gout, gout + gerr)

    settings = json.load(open(os.path.join(root, ".claude", "settings.json")))
    check("the existing settings are kept", settings["permissions"]["allow"] == ["Bash(ls:*)"], str(settings))
    stop = json.dumps(settings["hooks"].get("Stop"))
    pre = json.dumps(settings["hooks"].get("PreToolUse"))
    stop_cmd = " ".join(h["command"] for e in settings["hooks"].get("Stop", []) for h in e.get("hooks", []))
    check("the Stop hook runs the gates in hook mode, with the script anchored on the project top level",
          'gate.py" --hook' in stop_cmd and "CLAUDE_PROJECT_DIR" in stop_cmd and "rev-parse --show-toplevel" in stop_cmd, stop_cmd)
    check("the run registry, the event log and the per-gate temp config are gitignored", all(e in read(os.path.join(root, ".gitignore")) for e in ("quality/.running/", "quality/.events.jsonl", ".cleat-gate-*.json")), read(os.path.join(root, ".gitignore")))
    pre_cmd = " ".join(h["command"] for e in settings["hooks"].get("PreToolUse", []) for h in e.get("hooks", []))
    check("the PreToolUse guard is wired for the tools that change files, anchored the same way",
          'gate.py" --guard' in pre_cmd and "CLAUDE_PROJECT_DIR" in pre_cmd and "Bash" in pre and "Edit" in pre, pre_cmd)
    claude_md = read(os.path.join(root, "CLAUDE.md"))
    check("the agent block is appended to CLAUDE.md, after what was there", claude_md.startswith("# Project") and "## Quality gates (cleat)" in claude_md and "--write-baseline" in claude_md, claude_md)
    check("the workflow runs the gates under --strict", "gate.py --strict" in read(os.path.join(root, ".github", "workflows", "cleat.yml")))
    codeowners = read(os.path.join(root, ".github", "CODEOWNERS"))
    check("CODEOWNERS names the origin's owner over the control plane", "@acme-org" in codeowners and "/quality.json" in codeowners and "/quality/" in codeowners, codeowners)

    # a project that wired cleat's hooks its own way (a guard in front, another path spelling) keeps them: nothing is added twice
    own = json.load(open(os.path.join(root, ".claude", "settings.json")))
    own["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "[ -n \"$REVIEWER\" ] && exit 0; python3 \"$(git rev-parse --show-toplevel)/quality/bin/gate.py\" --hook"}]}]
    write(os.path.join(root, ".claude", "settings.json"), json.dumps(own))
    code, out = run("--into", root)
    after_hooks = json.load(open(os.path.join(root, ".claude", "settings.json")))["hooks"]
    check("a hand-edited cleat hook is recognised by what it runs, not its exact text, and not duplicated",
          code == 0 and len(after_hooks["Stop"]) == 1 and "REVIEWER" in json.dumps(after_hooks["Stop"]) and len(after_hooks["PreToolUse"]) == 1, json.dumps(after_hooks))
    before = {p: read(os.path.join(root, p)) for p in ("quality.json", "CLAUDE.md", ".claude/settings.json", ".github/CODEOWNERS")}
    code, out = run("--into", root)
    after = {p: read(os.path.join(root, p)) for p in before}
    check("attaching again changes nothing", code == 0 and before == after and "kept" in out, out)
    check("and the agent block is not appended twice", after["CLAUDE.md"].count("## Quality gates (cleat)") == 1)
    check("the block says to do the whole task first, once, and asks for no small change",
          after["CLAUDE.md"].count("Do the whole task first") == 1 and "least" not in after["CLAUDE.md"], after["CLAUDE.md"][-600:])
    # a project that wrapped the hooks (a PATH prefix, an existence guard) has them wired all the same
    settings_path = os.path.join(root, ".claude", "settings.json")
    wrapped = json.load(open(settings_path))
    prefix = "PATH=\"$HOME/.local/bin:$PATH\"; if [ -f quality/bin/gate.py ]; then python3 quality/bin/gate.py %s; fi"
    anchored = "cd \"$CLAUDE_PROJECT_DIR\" && python3 $(git rev-parse --show-toplevel)/quality/bin/gate.py --hook --changed"
    wrapped["hooks"] = {"Stop": [{"hooks": [{"type": "command", "command": anchored}]}],
                        "PreToolUse": [{"matcher": "Bash|Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": prefix % "--guard"}]}]}
    write(settings_path, json.dumps(wrapped))
    code, out = run("--into", root)
    check("a wrapped hook, or one anchored through an unquoted subshell, that already runs gate.py counts as wired, not appended again",
          code == 0 and "hooks already wired" in out and json.load(open(settings_path))["hooks"] == wrapped["hooks"], out)
    check("and attach names the command it trusted", "then python3 quality/bin/gate.py --guard" in out, out)
    # a command that only MENTIONS the gate, or a guard scoped to the wrong tools, is not wired
    neutered = json.load(open(settings_path))
    neutered["hooks"] = {"Stop": [{"hooks": [{"type": "command", "command": "true || python3 quality/bin/gate.py --hook --changed"}]},
                                  {"hooks": [{"type": "command", "command": "# python3 quality/bin/gate.py --hook --changed"}]},
                                  {"hooks": [{"type": "command", "command": "echo $(python3 quality/bin/gate.py --hook)"}]}],
                         "PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": "python3 quality/bin/gate.py --guard"}]},
                                        {"matcher": "Bash|Edit|Write", "hooks": [{"type": "command", "command": "echo gate.py --guard"}]}]}
    write(settings_path, json.dumps(neutered))
    code, out = run("--into", root)
    fixed = json.load(open(settings_path))["hooks"]
    check("a short-circuited, commented or subshell-swallowed Stop command and a mis-scoped or echoed guard get a real hook appended",
          code == 0 and "hooks added" in out and len(fixed["Stop"]) == 4 and len(fixed["PreToolUse"]) == 3, out + json.dumps(fixed))
    write(settings_path, json.dumps(wrapped))

    # ---- --refresh: the template's files replaced, the project's kept
    vendored_gate = os.path.join(root, "quality", "bin", "gate.py")
    write(vendored_gate, "# an older copy\n")
    write(os.path.join(root, "quality", "bin", "check-complexity.sh"), "#!/bin/bash\n# the template's old SwiftLint gate\n")
    write(os.path.join(root, "quality", "bin", "check-features-map.py"), "#!/usr/bin/env python3\n# Not part of cleat's template: this name is wired into the tree.\n")
    write(os.path.join(root, "quality", "bin", "check-mine.py"), "# the project's own check, beside cleat's\n")
    write(os.path.join(root, "quality", "notes.md"), "the project's own notes\n")
    os.remove(os.path.join(root, "quality", "reference.json"))   # a copy vendored before the summary had a sample
    code, out = run("--into", root, "--refresh")
    check("--refresh brings the reference sample the summary compares with",
          os.path.isfile(os.path.join(root, "quality", "reference.json")), out)
    check("--refresh does not promise green: the newer checks may read more than the baselines hold",
          "Every gate is green today" not in out and "may read more" in out, out)
    check("--refresh replaces the template's files", code == 0 and "refreshed" in out and read(vendored_gate) == read(os.path.join(os.path.dirname(HERE), "bin", "gate.py")), out)
    check("and drops a retired template file", not os.path.exists(os.path.join(root, "quality", "bin", "check-complexity.sh")) and "dropped what the template retired: check-complexity.sh" in out, out)
    check("but keeps a retired name the project marked as its own, and the project's own script", os.path.isfile(os.path.join(root, "quality", "bin", "check-features-map.py")) and os.path.isfile(os.path.join(root, "quality", "bin", "check-mine.py")) and "kept the project's own: check-features-map.py, check-mine.py" in out, out)
    check("and keeps the baselines, the config and the project's own files",
          os.path.isfile(os.path.join(root, "quality", "escapes-baseline.json")) and os.path.isfile(os.path.join(root, "quality", "notes.md"))
          and read(os.path.join(root, "quality.json")) == before["quality.json"], out)

    # ---- --refresh refuses while a gate or suite is running from the copy; a stale pid does not count
    running_dir = os.path.join(root, "quality", ".running")
    write(os.path.join(running_dir, str(os.getpid())), "gate.py\n")
    code, out = run("--into", root, "--refresh")
    check("--refresh refuses while a registered process is alive, naming it", code == 2 and "in use" in out and "gate.py (pid %d)" % os.getpid() in out, out)
    os.remove(os.path.join(running_dir, str(os.getpid())))
    write(os.path.join(running_dir, "999999"), "stale\n")
    code, out = run("--into", root, "--refresh")
    check("a pid that is gone is stale: cleared, and the refresh proceeds", code == 0 and "refreshed" in out and not os.path.exists(os.path.join(running_dir, "999999")), out)

    # ---- --refresh migrates a retired SwiftLint-native complexity section
    kept = json.load(open(os.path.join(root, "quality.json")))
    retired = dict(kept); retired["complexity"] = {"cwd": "ios", "config": ".swiftlint.yml", "baseline": ".swiftlint-baseline.json", "sources": ["App", "Core"]}
    write(os.path.join(root, "quality.json"), json.dumps(retired, indent=2) + "\n")
    code, out = run("--into", root, "--refresh")
    migrated = json.load(open(os.path.join(root, "quality.json")))
    check("--refresh rewrites the retired shape as tool: swiftlint over the same sources, and says the baseline must be written",
          code == 0 and migrated["complexity"]["tool"] == "swiftlint" and migrated["complexity"]["sources"] == ["ios/App", "ios/Core"] and "write the new one" in out, out + str(migrated.get("complexity")))
    retired["complexity_lizard"] = kept["complexity"] if "complexity" in kept else {"sources": ["."], "languages": ["python"], "ceilings": {"cc": 8, "lines": 60}, "baseline": "quality/complexity-baseline.json"}
    write(os.path.join(root, "quality.json"), json.dumps(retired, indent=2) + "\n")
    code, out = run("--into", root, "--refresh")
    migrated = json.load(open(os.path.join(root, "quality.json")))
    check("with a complexity_lizard beside it, --refresh keeps that one under the new name and drops the retired section",
          code == 0 and migrated["complexity"].get("tool") == "lizard" and "complexity_lizard" not in migrated and "under its new name" in out, out)
    write(os.path.join(root, "quality.json"), json.dumps(kept, indent=2) + "\n")

    # ---- --add: missing gates merged into an existing config, the rest untouched
    trimmed = json.load(open(os.path.join(root, "quality.json")))
    del trimmed["duplication"]; del trimmed["escapes"]
    trimmed["doc_size"][0]["ceiling"] = 999
    write(os.path.join(root, "quality.json"), json.dumps(trimmed, indent=2) + "\n")
    os.remove(os.path.join(root, "quality", "duplication-baseline.json"))
    code, out = run("--into", root, "--add", "--dry-run")
    check("--add --dry-run says what it would add and writes nothing", code == 0 and "added: escapes, duplication" in out and "duplication" not in json.load(open(os.path.join(root, "quality.json"))), out)
    code, out = run("--into", root, "--add")
    added = json.load(open(os.path.join(root, "quality.json")))
    check("--add merges the missing gates", code == 0 and "escapes" in added and "duplication" in added, out)
    check("and writes their baselines", os.path.isfile(os.path.join(root, "quality", "duplication-baseline.json")), out)
    check("and leaves an existing section exactly as it was", added["doc_size"][0]["ceiling"] == 999, str(added["doc_size"]))
    code, out = run("--into", root, "--add")
    check("--add with nothing missing changes nothing", code == 0 and "every gate attach would add is already there" in out, out)
    code, out = run("--into", root, "--add", "--with", "test-hygiene")
    asked = json.load(open(os.path.join(root, "quality.json")))
    check("--with test-hygiene writes it: the test tree is found and today's sleep count is the ceiling",
          code == 0 and "added: hygiene" in out and asked["hygiene"]["roots"] == ["tests"] and asked["hygiene"]["habits"]["fixed sleeps"]["ceiling"] == 1, out + str(asked.get("hygiene")))
    code, out = run("--into", root, "--force", "--no-tests")
    check("a --force that drops a gate the old config had says so, and how to ask for it again",
          code == 0 and "hygiene" not in json.load(open(os.path.join(root, "quality.json"))) and "no longer run" in out and "--with test-hygiene" in out, out)
    code, out = run("--into", root, "--refresh")
    check("--refresh leaves the gates a project has as they are", code == 0 and "hygiene" not in json.load(open(os.path.join(root, "quality.json"))) and "no longer run" not in out, out)
    subprocess.run([sys.executable, os.path.join(root, "quality", "bin", "check-escapes.py"), "--write-baseline"], capture_output=True, cwd=root)

    write(os.path.join(root, "src", "app.py"), "import os\n\nx = os.getcwd()  # type: ignore\ny = 1  # noqa\n")
    code, gout, gerr = gate(root, "--hook")
    check("a new escape then fails the gates in hook mode, with the site on stderr", code == 2 and "src/app.py:4  noqa" in gerr, gout + gerr)

    # ---- the agent block is counted toward its document's ceiling, so attach's edit cannot trip attach's gate
    tight = os.path.join(tmp, "tight")
    write(os.path.join(tight, "src", "a.py"), "x = 1\n")
    write(os.path.join(tight, "CLAUDE.md"), " ".join(["word"] * 180) + "\n")
    subprocess.run(["git", "-C", tight, "init", "-q"], check=True)
    code, out = run("--into", tight)
    tight_config = json.load(open(os.path.join(tight, "quality.json")))
    ceiling = next(d["ceiling"] for d in tight_config["doc_size"] if d["file"] == "CLAUDE.md")
    words = len(read(os.path.join(tight, "CLAUDE.md")).split())
    check("a fresh config's ceiling for the agent's document counts the block attach appends", code == 0 and ceiling >= words > 200, "ceiling %s, words %s" % (ceiling, words))
    code, gout, gerr = gate(tight, "--strict")
    check("so day one is green on a document that was near its ceiling", code == 0, gout + gerr)
    existing = os.path.join(tmp, "existing")
    write(os.path.join(existing, "src", "a.py"), "x = 1\n")
    write(os.path.join(existing, "CLAUDE.md"), " ".join(["word"] * 190) + "\n")
    write(os.path.join(existing, "quality.json"), json.dumps({"project": "existing", "doc_size": [{"file": "CLAUDE.md", "ceiling": 200}]}))
    subprocess.run(["git", "-C", existing, "init", "-q"], check=True)
    code, out = run("--into", existing)
    raised = json.load(open(os.path.join(existing, "quality.json")))["doc_size"][0]["ceiling"]
    check("an existing config's ceiling is raised by the block's words in the same write, and the report says so",
          code == 0 and raised > 200 and "ceiling raised by" in out, out)
    code, gout, gerr = gate(existing, "--strict")
    check("and that project's gate is green too", code == 0, gout + gerr)

    # ---- a generated Xcode project gets a manifests gate over the test roots
    ios = os.path.join(tmp, "ios")
    write(os.path.join(ios, "App.xcodeproj", "project.pbxproj"), "// !$*UTF8*$!\n\t\tA1 /* StoreTests.swift */ = {path = StoreTests.swift;};\n")
    write(os.path.join(ios, "AppTests", "StoreTests.swift"), "final class StoreTests {}\n")
    write(os.path.join(ios, "App", "Thing.swift"), "struct Thing {}\n")
    subprocess.run(["git", "-C", ios, "init", "-q"], check=True)
    code, out = run("--into", ios)
    ios_config = json.load(open(os.path.join(ios, "quality.json")))
    check("an .xcodeproj beside a *Tests root gets a manifests gate", code == 0 and ios_config.get("manifests") == [{"file": "App.xcodeproj/project.pbxproj", "roots": ["AppTests"], "extensions": [".swift"]}], str(ios_config.get("manifests")))
    code, gout, gerr = gate(ios, "--strict", "--skip-missing-tools")
    check("and it is green on day one", code == 0, gout + gerr)

    # ---- a project that does not name every test file: the unnamed are exempt, a root it does not list is left out
    partial = os.path.join(tmp, "ios-partial")
    write(os.path.join(partial, "App.xcodeproj", "project.pbxproj"), "// !$*UTF8*$!\n\t\tA1 /* ATests.swift */ = {};\n\t\tA2 /* BTests.swift */ = {};\n\t\tA3 /* CTests.swift */ = {};\n")
    for name in ("ATests", "BTests", "CTests", "Forgotten"):
        write(os.path.join(partial, "AppTests", name + ".swift"), "final class %s {}\n" % name)
    for name in ("One", "Two", "Three"):
        write(os.path.join(partial, "PackageTests", name + ".swift"), "final class %s {}\n" % name)
    write(os.path.join(partial, "App", "Thing.swift"), "struct Thing {}\n")
    subprocess.run(["git", "-C", partial, "init", "-q"], check=True)
    code, out = run("--into", partial)
    entry = (json.load(open(os.path.join(partial, "quality.json"))).get("manifests") or [{}])[0]
    check("a test file the project does not name on day one is exempt, with the reason", list(entry.get("exempt", {})) == ["AppTests/Forgotten.swift"], str(entry))
    check("and a root the project lists none of is not held to it", entry.get("roots") == ["AppTests"], str(entry))
    code, gout, gerr = gate(partial, "--strict", "--skip-missing-tools")
    check("so the gate is green on day one", code == 0, gout + gerr)

    # ---- CLAUDE.md as a link to AGENTS.md: the block lands in both names, and both ceilings hold it
    linked = os.path.join(tmp, "linked")
    write(os.path.join(linked, "AGENTS.md"), "word " * 340 + "\n")
    os.symlink("AGENTS.md", os.path.join(linked, "CLAUDE.md"))
    os.symlink("AGENTS.md", os.path.join(linked, "GEMINI.md"))
    write(os.path.join(linked, "src", "a.py"), "x = 1\n")
    subprocess.run(["git", "-C", linked, "init", "-q"], check=True)
    code, out = run("--into", linked)
    ceilings = {e["file"]: e["ceiling"] for e in json.load(open(os.path.join(linked, "quality.json"))).get("doc_size", [])}
    check("every name of the linked document gets a ceiling that holds the block", len(set(ceilings.values())) == 1 and min(ceilings.values()) > 500, str(ceilings))
    code, gout, gerr = gate(linked, "--strict", "--skip-missing-tools")
    check("and the gate is green on day one", code == 0, gout + gerr)

    # ---- Kotlin source sets are test trees: jvmTest, commonTest, androidTest
    kmp = os.path.join(tmp, "kmp")
    write(os.path.join(kmp, "lib", "src", "commonMain", "kotlin", "A.kt"), "fun a() = 1\n")
    write(os.path.join(kmp, "lib", "src", "commonTest", "kotlin", "ATest.kt"), "fun t() = 1\n")
    write(os.path.join(kmp, "lib", "src", "androidTest", "kotlin", "B.kt"), "fun b() = 1\n")
    subprocess.run(["git", "-C", kmp, "init", "-q"], check=True)
    code, out = run("--into", kmp)
    excluded = json.load(open(os.path.join(kmp, "quality.json"))).get("duplication", {}).get("exclude", [])
    check("a Kotlin test source set is found and left out of the production gates", "*/commonTest/*" in excluded and "*/androidTest/*" in excluded, str(excluded))
    write(os.path.join(kmp, "lib", "src", "iosMain", "kotlin", "A.ios.kt"), "fun a2() = 1\n")
    code, out = run("--into", kmp, "--force")
    dup = json.load(open(os.path.join(kmp, "quality.json"))).get("duplication", {})
    check("two source sets side by side are named as variants, and build manifests are left out of duplication",
          dup.get("variants") == ["*Main"] and "*.gradle.kts" in dup.get("exclude", []) and "Package@swift-*.swift" in dup.get("exclude", []), str(dup))

    # ---- the closing lines: the ruleset command filled in, and the identity advice
    check("attach ends with the gh ruleset command for this repository's origin, naming the check",
          "gh api -X POST repos/acme-org/proj/rulesets" in out_first and '"context": "gates"' in out_first and "require_code_owner_review" in out_first, out_first)
    check("and says the agent needs its own identity", "own GitHub identity" in out_first, out_first)

    # ---- --git-hooks: a pre-push hook, once, and never over someone else's
    code, out = run("--into", root, "--git-hooks")
    hook = os.path.join(root, ".git", "hooks", "pre-push")
    check("--git-hooks writes an executable pre-push hook that runs the gates", code == 0 and os.access(hook, os.X_OK) and "gate.py" in read(hook), out)
    code, out = run("--into", root, "--git-hooks")
    check("and keeps it on a second run", "kept (already cleat's)" in out, out)
    write(hook, "#!/bin/sh\necho mine\n")
    code, out = run("--into", root, "--git-hooks")
    check("a hook of someone else's is kept, with the line to add", read(hook) == "#!/bin/sh\necho mine\n" and "add `python3 quality/bin/gate.py`" in out, out)

    # ---- the project's own tests: found at the root, run once, attached only when green today
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
    import attach
    found = os.path.join(tmp, "found")
    write(os.path.join(found, "package.json"), json.dumps({"scripts": {"test": "vitest run"}}))
    write(os.path.join(found, "pnpm-lock.yaml"), "lockfileVersion: '9.0'\n")
    check("a package.json test script runs through the lockfile's manager", attach.test_command(found) == ("pnpm test", "pnpm"), str(attach.test_command(found)))
    write(os.path.join(found, "package.json"), json.dumps({"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}}))
    write(os.path.join(found, "Cargo.toml"), "[package]\nname = \"x\"\n")
    check("npm's placeholder script is no test command; Cargo.toml beside it is", attach.test_command(found) == ("cargo test --no-fail-fast", "cargo"), str(attach.test_command(found)))
    check("a tree that says nothing about its tests gets none", attach.test_command(root) is None, str(attach.test_command(root)))
    def told(name, files):
        where = os.path.join(tmp, "told-" + name)
        for rel, text in files.items(): write(os.path.join(where, rel), text)
        return attach.test_command(where)
    check("a Gradle build runs through its own wrapper when it carries one", told("gradlew", {"build.gradle.kts": "", "gradlew": "#!/bin/sh\n"}) == ("./gradlew test", "java")
          and told("gradle", {"settings.gradle": ""}) == ("gradle test", "gradle"))
    check("a Maven build likewise", told("mvnw", {"pom.xml": "<project/>", "mvnw": "#!/bin/sh\n"}) == ("./mvnw -q test", "java") and told("mvn", {"pom.xml": "<project/>"}) == ("mvn -q test", "mvn"))
    check("a .NET solution or project at the root is tested with dotnet", told("sln", {"App.slnx": "<Solution/>"}) == ("dotnet test", "dotnet") and told("csproj", {"App.csproj": "<Project/>"}) == ("dotnet test", "dotnet"))
    check("Composer's test script, else PHPUnit by its config", told("composer", {"composer.json": json.dumps({"scripts": {"test": "phpunit"}})}) == ("composer test", "composer")
          and told("phpunit", {"composer.json": "{}", "phpunit.xml.dist": "<phpunit/>"}) == ("vendor/bin/phpunit", "php"))
    check("a Gemfile beside spec/ is RSpec; a Gemfile alone says nothing", told("rspec", {"Gemfile": "", "spec/a_spec.rb": ""}) == ("bundle exec rspec", "bundle") and told("gem", {"Gemfile": ""}) is None)
    check("pytest runs through the project's own virtual environment when it has one", told("venv", {"pytest.ini": "[pytest]\n", ".venv/bin/python": ""}) == (".venv/bin/python -m pytest -q", "python3")
          and told("novenv", {"pytest.ini": "[pytest]\n"}) == ("python3 -m pytest -q", "python3"))
    mixed = os.path.join(tmp, "mixed")
    for rel in ("src/a.c", "src/a.h", "src/b.cpp", "src/C.cs", "src/d.php"): write(os.path.join(mixed, rel), "int f(void) { return 0; }\n")
    code, out = run("--into", mixed, "--no-tests")
    conf = json.load(open(os.path.join(mixed, "quality.json")))
    check("C, C++, C# and PHP are recognised, and C and C++ go to lizard under one name", code == 0 and set(conf["escapes"]["languages"]) >= {"c", "cpp", "csharp", "php"}
          and (not shutil.which("lizard") or sorted(conf["complexity"]["languages"]) == ["cpp", "csharp", "php"]), out + json.dumps(conf)[:600])
    if shutil.which("npm"):
        green = os.path.join(tmp, "green")
        write(os.path.join(green, "package.json"), json.dumps({"name": "green", "scripts": {"test": "test -f passing"}}))
        write(os.path.join(green, "passing"), "")
        subprocess.run(["git", "-C", green, "init", "-q"], check=True)
        code, out = run("--into", green, "--dry-run")
        check("--dry-run says it would run the tests, and runs nothing", code == 0 and "would run `npm test` once" in out, out)
        code, out = run("--into", green)
        green_config = json.load(open(os.path.join(green, "quality.json")))
        check("tests that pass today are attached as a commands entry",
              code == 0 and green_config.get("commands") == [{"name": "tests", "run": "npm test", "needs": ["npm"], "retries": 1}] and "passed in" in out,
              out + str(green_config.get("commands")))
        code, gout, gerr = gate(green, "--strict")
        check("and the gate is green on day one", code == 0 and "tests" in gout, gout + gerr)
        os.remove(os.path.join(green, "passing"))
        code, gout, gerr = gate(green, "--strict")
        check("a change that breaks a test then fails the gate", code == 1 and "FAIL  tests" in gout, gout + gerr)
        red = os.path.join(tmp, "red")
        write(os.path.join(red, "package.json"), json.dumps({"name": "red", "scripts": {"test": "exit 1"}}))
        subprocess.run(["git", "-C", red, "init", "-q"], check=True)
        code, out = run("--into", red)
        check("tests red on day one are not attached, and attach says how to add them once green",
              code == 0 and "commands" not in json.load(open(os.path.join(red, "quality.json"))) and "fail today" in out, out)
        skipped = os.path.join(tmp, "skipped")
        write(os.path.join(skipped, "package.json"), json.dumps({"name": "skipped", "scripts": {"test": "test -f passing"}}))
        subprocess.run(["git", "-C", skipped, "init", "-q"], check=True)
        code, out = run("--into", skipped, "--no-tests")
        check("--no-tests neither runs nor attaches them", code == 0 and "commands" not in json.load(open(os.path.join(skipped, "quality.json"))) and "--no-tests" in out, out)
    if shutil.which("cargo"):
        # a workspace red as a whole is attached with the members that pass alone; `cargo` is stood in for by a script
        space = os.path.join(tmp, "space")
        write(os.path.join(space, "Cargo.toml"), "[workspace]\nmembers = [\"api\", \"worker\"]\n")
        fake = os.path.join(tmp, "fakebin", "cargo")
        write(fake, "#!/bin/sh\ncase \"$*\" in\n  metadata*) echo '{\"packages\": [{\"name\": \"api\"}, {\"name\": \"worker\"}]}';;\n"
                    "  *'-p worker'*) exit 101;;\n  *'-p api'*) exit 0;;\n  *) exit 101;;\nesac\n")
        os.chmod(fake, 0o755)
        subprocess.run(["git", "-C", space, "init", "-q"], check=True)
        before = os.environ["PATH"]
        os.environ["PATH"] = os.path.dirname(fake) + os.pathsep + before
        try:
            code, out = run("--into", space)
        finally:
            os.environ["PATH"] = before
        commands = json.load(open(os.path.join(space, "quality.json"))).get("commands") or []
        check("a Cargo workspace whose tests fail in one member is attached with the members that pass, and attach names the one left out",
              code == 0 and [c["run"] for c in commands if c["name"] == "tests"] == ["cargo test --no-fail-fast -p api"]
              and "fail today as a whole" in out and "worker" in out, out + str(commands))
    else:
        print("  skip  the tests gate end to end: npm is not installed")

    # ---- a checked-in build of the source is not production code: no gate reads it
    built = os.path.join(tmp, "built")
    body = "export function f%d(a: number) {\n  const b = a + %d\n  if (b > %d) {\n    return b\n  }\n  const c = b - a\n  return c + %d\n}\n"
    for n in range(6):
        write(os.path.join(built, "src", "m%d.ts" % n), "import { x } from './x'\n" + body % (n, n, n, n))
        write(os.path.join(built, "deno_dist", "m%d.ts" % n), "import { x } from './x.ts'\n" + body % (n, n, n, n))
        write(os.path.join(built, "lib", "m%d.ts" % n), "import { x } from './x'\n" + body % (n, n, n, n))
    for n in range(3):   # files that only re-export: the build rewrites every line of them, and it is a copy all the same
        write(os.path.join(built, "src", "index%d.ts" % n), "export * from './m%d'\n" % n)
        write(os.path.join(built, "deno_dist", "index%d.ts" % n), "export * from './m%d.ts'\n" % n)
        write(os.path.join(built, "lib", "index%d.ts" % n), "export * from './m%d'\n" % n)
    write(os.path.join(built, "lcov.info"), "TN:\nSF:src/m0.ts\nDA:1,1\nend_of_record\n")
    subprocess.run(["git", "-C", built, "init", "-q"], check=True)
    code, out = run("--into", built, "--no-tests", "--dry-run")
    check("a coverage report lying in the tree does not attach changed-line coverage; the note says how to ask",
          code == 0 and "changed_coverage" not in out.split("gates:")[1].splitlines()[0] and "--with changed-coverage" in out, out)
    fresh = os.path.join(tmp, "fresh-baselines")
    write(os.path.join(fresh, "pyproject.toml"), "[project]\nname = 'fresh'\n")
    write(os.path.join(fresh, "src", "hand.py"), "def f():\n    return 1  # no" + "qa\n")
    write(os.path.join(fresh, "src", "made.py"), "# @gener" + "ated by a tool\nimport os  # no" + "qa\n")
    subprocess.run(["git", "-C", fresh, "init", "-q"], check=True)
    code, out = run("--into", fresh, "--no-tests")
    strict = gate(fresh, "--strict")
    check("the baselines attach writes match the tree exactly: a generated file's sites are not recorded and then left unread",
          code == 0 and strict[0] == 0 and "matched nothing" not in strict[1], out + strict[1] + strict[2])
    code, out = run("--into", built, "--no-tests", "--with", "changed-coverage")
    made = json.load(open(os.path.join(built, "quality.json")))
    check("a directory named as a build that mirrors another is left out of every gate that walks the tree",
          code == 0 and all("deno_dist" in made[k]["skip_dirs"] for k in ("escapes", "duplication", "exclusions")), json.dumps(made)[:600])
    check("and out of complexity and changed-line coverage, where there are any",
          "deno_dist/*" in made["changed_coverage"]["exclude"] and ("complexity" not in made or "*/deno_dist/*" in made["complexity"]["exclude"]), json.dumps(made)[:600])
    check("saying so, and what to undo if it is written by hand", "deno_dist/ is a copy of src/" in out and "written by hand" in out, out)
    check("a mirror whose names do not say which is built is left in, with a note for a person",
          "lib" not in made["escapes"]["skip_dirs"] and "lib/ and src/ hold the same files" in out, out)
    check("which leaves no clone to accept on day one between the source and its build",
          not any("deno_dist" in json.dumps(e) for e in json.load(open(os.path.join(built, "quality", "duplication-baseline.json"))).get("entries", [])), "")

    # ---- the project's own linter and formatter: wired when the project configures one and it runs, new findings only
    check("a [tool.ruff.lint] table is lint, a [tool.ruff.format] table is format", attach.toml_tables("[project]\nname = 'x'\n[tool.ruff.lint]\nselect = ['F']\n[tool.ruff.format]\n", "tool.ruff").keys() == {"lint", "format"})
    rules_of = {}
    for name, files in (("neither", {"pyproject.toml": "[tool.black]\nline-length = 100\n[tool.flake8]\nselect = 'E'\n"}),
                        ("format only", {"pyproject.toml": "[tool.ruff]\nline-length = 100\n[tool.ruff.format]\nquote-style = 'single'\n"}),
                        ("bare config", {"pyproject.toml": "[tool.ruff]\nline-length = 100\n"}),
                        ("legacy select", {"ruff.toml": "select = ['E', 'F']\n[format]\n"}),
                        ("hooks", {".pre-commit-config.yaml": "repos:\n  - repo: x\n    hooks:\n      - id: ruff\n      - id: ruff-format\n"}),
                        ("format hook", {".pre-commit-config.yaml": "repos:\n  - repo: x\n    hooks:\n      - id: ruff-format\n"})):
        where = os.path.join(tmp, "rules", name.replace(" ", "-"))
        for rel, text in files.items():
            write(os.path.join(where, rel), text)
        rules_of[name] = attach.ruff_rules(where)
    check("what the project wrote decides: no ruff table is neither; a format table alone is format only; a ruff config that says nothing of format is lint; hooks count",
          rules_of == {"neither": (False, False), "format only": (False, True), "bare config": (True, False), "legacy select": (True, True),
                       "hooks": (True, True), "format hook": (False, True)}, str(rules_of))

    stub_dir = stub_ruff(os.path.join(tmp, "stub-bin"))
    bare_path = path_without("ruff")
    without = dict(os.environ, PATH=bare_path)
    with_ruff = dict(os.environ, PATH=stub_dir + os.pathsep + bare_path)
    linted = os.path.join(tmp, "linted")
    write(os.path.join(linted, "pyproject.toml"), "[tool.ruff.lint]\nselect = ['F']\n\n[tool.ruff.format]\n")
    write(os.path.join(linted, "src", "a.py"), "import unused_a\nx=1\n")
    subprocess.run(["git", "-C", linted, "init", "-q"], check=True)
    commit(linted)
    code, out = run("--into", linted, "--no-tests", env=without)
    check("ruff configured but not installed: nothing is attached and nothing installed; the note says why",
          code == 0 and "commands" not in json.load(open(os.path.join(linted, "quality.json"))) and "ruff is not installed here" in out, out)
    code, out = run("--into", linted, "--add", "--no-project-rules", "--no-tests", env=with_ruff)
    check("--no-project-rules: ruff configured and installed, and still no linter entry is written, with a note saying so",
          code == 0 and "commands" not in json.load(open(os.path.join(linted, "quality.json"))) and "--no-project-rules: the project's own linter" in out, out)
    before_add = read(os.path.join(linted, "quality.json"))
    code, out = run("--into", linted, "--no-project-rules", env=with_ruff)
    check("and a kept config gets no nudge to wire it", code == 0 and "no gate runs it" not in out, out)
    code, out = run("--into", linted, "--refresh", "--no-tests", env=with_ruff)
    check("an attached project is not changed by a later attach or --refresh: the linter no gate runs is a note naming --add",
          code == 0 and read(os.path.join(linted, "quality.json")) == before_add and "no gate runs it" in out and "--add" in out, out)
    code, out = run("--into", linted, "--add", "--dry-run", env=with_ruff)
    check("--dry-run says it would attach the project's ruff, and writes nothing", code == 0 and "would attach the project's own ruff" in out and read(os.path.join(linted, "quality.json")) == before_add, out)
    code, out = run("--into", linted, "--add", env=with_ruff)
    wired = json.load(open(os.path.join(linted, "quality.json"))).get("commands")
    check("--add wires the project's ruff lint and format as one commands entry, needing ruff on the PATH",
          code == 0 and wired == [{"name": "project-rules", "run": "python3 quality/bin/project-rules.py ruff-check ruff-format", "needs": ["ruff"]}]
          and "commands: project-rules" in out, out + str(wired))
    code, out = run("--into", linted, "--add", env=with_ruff)
    check("and a second --add does not wire it twice", code == 0 and len(json.load(open(os.path.join(linted, "quality.json")))["commands"]) == 1 and "already there" in out, out)
    commit(linted)
    code, gout, gerr = gate(linted, "--strict", env=with_ruff)
    check("day one is green though the tree carries a lint finding and an unformatted file", code == 0 and "ok    project-rules" in gout, gout + gerr)
    write(os.path.join(linted, "src", "a.py"), "import unused_a\nx=1\ny = 2\n")
    code, gout, gerr = gate(linted, "--strict", env=with_ruff)
    check("a change to a file that already broke both rules is not held to them", code == 0, gout + gerr)
    # the study run of 2026-11-24: refused once for another gate, the fix leaves a file unformatted, and the agent stops again
    agent_doc = read(os.path.join(linted, "CLAUDE.md"))
    write(os.path.join(linted, "CLAUDE.md"), agent_doc + "word " * 400)
    code, gout, gerr = gate(linted, "--hook", env=with_ruff)
    first_block = code == 2 and "[doc-size]" in gerr and "[project-rules]" not in gerr
    write(os.path.join(linted, "CLAUDE.md"), agent_doc)
    write(os.path.join(linted, "src", "b.py"), "z=3\n")
    code, gout, gerr = gate(linted, "--hook", env=with_ruff, stdin=json.dumps({"stop_hook_active": True}))
    check("a stop already continuing from a refusal by another gate is refused again when the fix left a file unformatted",
          first_block and code == 2 and "[project-rules]" in gerr and "not formatted  src/b.py" in gerr, gout + gerr)
    write(os.path.join(linted, "src", "a.py"), "import unused_a\nx=1\ny = 2\nimport unused_b\n")
    write(os.path.join(linted, "quality", "tests", "mine.py"), "import unused_c\nq=1\n")
    code, gout, gerr = gate(linted, "--hook", env=with_ruff)
    check("a finding the change adds fails the Stop hook, named by file, line and rule; a new file must be formatted; quality/ is not the project's code",
          code == 2 and "[project-rules]" in gerr and "new lint       src/a.py:1  F401" in gerr and "not formatted  src/b.py" in gerr
          and "2 place(s)" in gerr and "mine.py" not in gerr, gout + gerr)
    code, gout, gerr = gate(linted, "--skip-missing-tools", env=without)
    check("where ruff is not installed --skip-missing-tools reports the gate as skipped", code == 0 and "skip  project-rules (ruff not installed)" in gout, gout + gerr)
    code, gout, gerr = gate(linted, env=without)
    check("and without that flag a gate that cannot run ruff fails saying so, it does not pass", code == 1 and "ruff is not installed" in gout, gout + gerr)
    code, gout, gerr = gate(linted, env=dict(with_ruff, STUB_RUFF_BROKEN="1"))
    check("a ruff that cannot finish is a failure too", code == 1 and "were not judged" in gout, gout + gerr)
    os.rename(os.path.join(linted, "src", "a.py"), os.path.join(linted, "src", "moved.py"))
    os.remove(os.path.join(linted, "src", "b.py"))
    write(os.path.join(linted, "src", "moved.py"), "import unused_a\nx=1\ny = 2\n")
    code, gout, gerr = gate(linted, env=with_ruff)
    check("a file that moved is compared with the file it was", code == 0, gout + gerr)
    code, out = run("--into", linted, "--ci", env=with_ruff)
    check("--ci puts ruff on the runner beside the gate that needs it", code == 0 and "ruff" in read(os.path.join(linted, ".github", "workflows", "cleat.yml")), out)

    in_venv = os.path.join(tmp, "in-venv")
    write(os.path.join(in_venv, "ruff.toml"), "[lint]\nselect = ['F']\n")
    write(os.path.join(in_venv, "app.py"), "x = 1\n")
    stub_ruff(os.path.join(in_venv, ".venv", "bin"))
    subprocess.run(["git", "-C", in_venv, "init", "-q"], check=True)
    code, out = run("--into", in_venv, "--no-tests", env=without)
    check("a ruff in the project's own .venv is the one used, lint alone where no format is configured, in a repository with no commit yet",
          code == 0 and json.load(open(os.path.join(in_venv, "quality.json"))).get("commands") == [{"name": "project-rules", "run": "python3 quality/bin/project-rules.py ruff-check"}], out)
    write(os.path.join(in_venv, "app.py"), "x = 1\nimport unused_d\n")
    code, gout, gerr = gate(in_venv, env=without)
    check("and its gate fails on new lint", code == 1 and "app.py:2  F401" in gout and ".venv/bin/ruff check FILE" in gout, gout + gerr)

    unlinted = os.path.join(tmp, "unlinted")
    write(os.path.join(unlinted, "app.py"), "import unused_e\n")
    write(os.path.join(unlinted, "pyproject.toml"), "[project]\nname = 'x'\n[tool.black]\nline-length = 100\n")
    write(os.path.join(unlinted, "package.json"), json.dumps({"scripts": {"lint": "touch ran-lint", "validate": "touch ran-validate"}}))
    write(os.path.join(unlinted, "Makefile"), "build:\n\ttrue\ncheck: build\n\ttouch ran-check\nvalidate:\n\ttrue\n")
    subprocess.run(["git", "-C", unlinted, "init", "-q"], check=True)
    code, out = run("--into", unlinted, "--no-tests", env=with_ruff)
    check("a project that configures no ruff gets no ruff, installed or not",
          code == 0 and "commands" not in json.load(open(os.path.join(unlinted, "quality.json"))) and "ruff" not in out, out)
    check("a package.json lint script is not run by attach: a note with the entry to add, no gate",
          not os.path.exists(os.path.join(unlinted, "ran-lint")) and "`lint` script" in out and '"run": "npm run lint"' in out, out)
    check("a validate script and a Makefile check target are noted the same way, the script winning over a target of its name",
          not os.path.exists(os.path.join(unlinted, "ran-validate")) and not os.path.exists(os.path.join(unlinted, "ran-check"))
          and '"run": "npm run validate"' in out and '"run": "make check"' in out and "make validate" not in out, out)

    broken = os.path.join(tmp, "broken-ruff")
    write(os.path.join(broken, "ruff.toml"), "[lint]\n")
    write(os.path.join(broken, "app.py"), "x = 1\n")
    subprocess.run(["git", "-C", broken, "init", "-q"], check=True)
    code, out = run("--into", broken, "--no-tests", env=dict(with_ruff, STUB_RUFF_BROKEN="1"))
    check("a ruff that cannot judge a file on the day of attach is not wired in",
          code == 0 and "commands" not in json.load(open(os.path.join(broken, "quality.json"))) and "could not judge a file" in out, out)

    if shutil.which("cargo") and subprocess.run(["cargo", "fmt", "--version"], capture_output=True).returncode == 0:
        crate = os.path.join(tmp, "crate")
        write(os.path.join(crate, "Cargo.toml"), "[package]\nname = \"crate-x\"\nversion = \"0.1.0\"\nedition = \"2021\"\n")
        write(os.path.join(crate, "src", "main.rs"), "fn main() {}\n")
        subprocess.run(["git", "-C", crate, "init", "-q"], check=True)
        code, out = run("--into", crate, "--no-tests")
        check("a crate with no rustfmt.toml gets no format gate", code == 0 and "commands" not in json.load(open(os.path.join(crate, "quality.json"))), out)
        write(os.path.join(crate, "rustfmt.toml"), "max_width = 100\n")
        code, out = run("--into", crate, "--no-tests", "--add")
        check("a rustfmt.toml alone attaches nothing: the note says how to ask for the gate",
              code == 0 and "commands" not in json.load(open(os.path.join(crate, "quality.json"))) and "--with rust-format" in out, out)
        code, out = run("--into", crate, "--no-tests", "--add", "--with", "rust-format")
        check("--with rust-format: a crate that keeps a rustfmt.toml and passes it today gets cargo fmt --check as a gate, and attach leaves no file of cargo's behind",
              code == 0 and json.load(open(os.path.join(crate, "quality.json"))).get("commands") == [{"name": "rust-format", "run": "cargo fmt --all --check", "needs": ["cargo"]}]
              and not os.path.exists(os.path.join(crate, "Cargo.lock")) and not os.path.exists(os.path.join(crate, "target")), out)
        write(os.path.join(crate, "src", "main.rs"), "fn main() {    let _x   =  1; }\n")
        code, gout, gerr = gate(crate)
        check("and a change that breaks the formatting fails it", code == 1 and "FAIL  rust-format" in gout, gout + gerr)
        code, out = run("--into", crate, "--no-tests", "--force", "--with", "rust-format")
        check("a crate not formatted on the day of attach gets a note, not a gate that is red from the start",
              code == 0 and "commands" not in json.load(open(os.path.join(crate, "quality.json"))) and "does not pass today" in out, out)
    else:
        print("  skip  the rustfmt gate end to end: cargo fmt is not installed")

    code, out = run("--into", os.path.join(tmp, "missing"))
    check("a directory that does not exist is refused", code == 2, out)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

suite.finish()
