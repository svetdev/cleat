# What code debt costs a top model

Eleven studies, run between 7 and 16 December 2026, asked one question from several sides: when a top model works on code that carries debt, does the debt make its work worse? Debt here means what cleat's gates name: functions over the complexity ceiling, duplicated code, escapes, and one rule held in several copies.

The short answer is that the debt made the work more expensive and did not make it wrong. Each result below has a dated entry in `DECISIONS.md` with its predictions, written before the sessions ran.

Nine more studies, between 19 and 24 December, took the question to tasks hard enough for the model to fail, and asked the other half of it: what cleat itself does to a hard change. They are below, after the first eleven, and the claim at the end is drawn from all of them.

## What was found

**The gates keep debt out, for about an eighth more.** On a production Rust and TypeScript application of about 170,000 lines, ten features were built in a row, four chains with cleat and four with it removed. Every feature passed its hidden test in both arms and no step broke an earlier feature. The gates named debt after none of the 40 steps with cleat and after all 40 without. A step cost 1.12 times as much with cleat.

**Debt left in a tree did not make the next change wrong.** Three studies looked for the cost of that debt and found none.

- Four further features on each end state, with no gates: 16 of 16 passed on trees grown with cleat and 16 of 16 on trees grown without, at the same cost.
- Six changes aimed through the functions the gates had named: 24 of 24 made whole in each arm, nothing broken.
- Real fixes through pylint's most complex functions, with those functions' tests removed or kept: a test that passed before failed in 0 of 51 runs.

**Told that a rule is general, the model found every copy.** One rule of pylint was held in one helper or in 2, 4 or 8 copies made by hand. Asked to change it as a general rule, sessions reached 219 of 222 places. The same held on vuejs/core, 15 of 15 runs with one helper and 15 of 15 with copies. Copies cost about twice the work on both repositories.

**A bug report that names one place is where the results disagree.** A request worded as a symptom at one place was the only case where code shape changed the outcome, and it did so on one repository of two.

| repository | one helper: every site fixed | copies: every site fixed |
|---|---|---|
| pylint | 7 of 15 runs | 0 of 15 runs |
| vuejs/core | 9 of 15 runs | 9 of 15 runs |

On vuejs/core the sessions mended the helper, searched for the same logic, found the copies and often pointed them back at the helper. On pylint every session searched too, but for the helper's callers or within the named check; a copy does not call the helper, and nine of fifteen sessions never had one on screen, while the six that did left it. What separated the rules on vuejs/core was the request, not the shape: three rules read as a fault were fixed everywhere, and two that read as a wish about one place stayed there, with a helper or without. Rewording pylint's reports as behaviour, without the message's name, changed one rule of five: 7 of 15 runs with one helper and 3 of 15 with copies.

**Trees grown under the gates did not spread a narrow fix further.** Eight rules, each applying at 5 to 8 places, were reported one place at a time on twelve booking apps grown through 80 requests. The share of a rule's places fixed from one report was 0.40 with no gates, 0.39 with cleat and 0.39 with cleat and a test gate. The gated trees had no clones and no function over a ceiling, against 35 and 28 a tree without gates, and that made no difference. What mattered was whether one function decided the rule for every place, and all twelve trees were alike in that. Putting a rule everywhere did cost a fifth less on the gated trees.

**Review finds a missed copy when told the rule is general, and not otherwise.** A model reviewing a change that missed one copy named the copy in 45 of 45 reviews. Reviewing the narrow fixes from the symptom-worded sessions, it mentioned an untouched place in 10 of 23 reviews, each time as a possible follow-up, and never held the change for one.

**An inherited failing test is repaired only when a gate runs the tests.** In the ten-feature chains one failing test was carried through four features, each session calling it broken before its change. With the tests in the gate, sessions repaired it. Attach could not have attached the tests on that project, and three changes to attach and the gate followed: a failing suite is run once more, the agent is handed a trimmed report, and the passing part of a Cargo workspace is attached.

**Off the ceiling, the gates cost a pass on one kind of task.** Twelve tasks from real repositories that the model often fails were run with cleat and without, 12 runs each. Without cleat 111 of 144 runs were right, with cleat 93. Nearly all of the gap is one task, 12 of 12 against 0 of 12: every session with cleat wrote a four-line fix for the one case the report shows and most said what it left out, where every session without wrote about twenty lines covering the rest. The function is over the complexity ceiling and held in the baseline, but widening what the baseline allows changed nothing, 0 of 8 again: the narrow fix comes from the paragraph attach writes for the agent, not from a gate. Without that task the arms are 99 and 93 of 132.

**A gate that runs the tests gets an inherited failing test repaired, where one mend is right.** On the booking apps, a failing test committed by someone else was repaired in 0 of 24 runs without the tests in the gate and 8 of 12 with them; the four left were a test whose mend meant choosing what the app should allow. No test was removed or weakened in 68 sessions. On ten hard tasks the same gate changed nothing, 33 of 60 runs right without it and 34 with: the wrong runs pass every test in the tree.

**The short document over ten features left the tree as clean and wrote more code.** On the production application, three chains with the document attach then wrote and three with the short one: every feature passed its hidden test in all 60 steps, no step broke an earlier feature, the gates named debt after none, and no stop was blocked. A step cost the same. The short document's steps added 1.45 times the production lines; what the extra lines are was not read.

**With the short document, cleat against no cleat on 25 hard tasks: no debt, a quarter more cost, and no gain in right answers.** Six runs a cell, 300 sessions. A change was right in 92 of 150 runs with cleat and 101 of 150 without, 6 points fewer with a 95% interval of 14 fewer to 1 more. Eleven tasks went against cleat, four for it, ten neither way. Read run by run, the two widest gaps show no fix cut short: on one, the wrong runs put a new function in an existing module where the hidden tests look in a new one the task does not name. Run again from the commit that made the short document attach's own, cleat was right in 93 of 150, so 185 of 300 in all against 101 of 150. One task is still a narrow fix under cleat, right in 4 of 12 runs against 5 of 6: the short document halved that loss and did not end it. Every run with cleat ended with the gates green; 83 of 150 without ended with debt the gates would name. Cleat's runs cost 1.25 times as much and wrote the same production code.

**Tidying the function a hard fix goes through did not help the fix.** Eleven of the hard tasks have their fix inside a function over the ceiling, up to a cyclomatic complexity of 40. Each was run on the tree as upstream had it and on the same tree with that function brought under the ceiling first, with no cleat in either: 49 of 66 right as it was, 46 of 66 tidied, at the same cost. Ten tasks moved by at most one run. On the eleventh the tidied function is a table where the original was a chain of ifs; four of six sessions added two entries to the table and stopped, and that task went from 6 of 6 to 2 of 6.

**A project's own rules in the gate were mostly silent, and the ones that spoke had an artefact to keep in step.** Read from the ten-feature chains already run: in 11 of 100 gated steps a session saw one of the application's own rules fail (a migration check, API compatibility, API documents) and every chain ended clean. Layering, module fences and seven other rules never failed. Without the gate one chain of four carried a refused migration to its end and two ended with a generated document out of date.

## What this adds up to

The claim these studies support is narrower than the one cleat set out with, and firmer.

- **Shown: cleat keeps debt out.** In every study that measured it, on a production application and on 25 open-source tasks, a tree changed under the gates ended with nothing for them to name, and the same work without them left debt in half the changes or more. A top model meets the gate when it is there and does not keep to it unasked.
- **Shown: what the project itself checks gets mended.** An inherited failing test, a refused migration, a generated document out of date: each was left behind without a gate and mended with one.
- **Shown: it costs an eighth to a quarter more a change,** an eighth on long features and a quarter on short hard tasks, with the same production code written.
- **Shown: code without that debt is cheaper to change widely.** Putting a rule everywhere cost a fifth less on trees grown under the gates, and about half as much with one helper as with eight copies.
- **Not shown: that cleat makes a change come out right more often.** On hard tasks it was right 6 points less often than no cleat, with no gain inside the interval's reach worth claiming. A tests gate did not change it either.
- **Not shown: that the debt makes a top model's next change wrong.** Across the studies of 7 to 16 December, about 1,200 sessions on four codebases, none found it; old debt in the function a hard fix goes through did not show it either, and removing that debt once made the fix worse.
- **A cost, now removed from attach:** told of the gates beforehand and asked to keep a change small, a session attempts less. On twelve tasks the model often fails, sessions under the same gates without the paragraph attach writes were right in 74 of 96 runs against 57 of 96 with it, left the gates as green, and cost 1.23 times as much. Four tasks carry the gain. A shorter paragraph that tells of the gate and asks for no small change was right as often as none, 54 and 52 of 72 against 44, and was blocked as seldom as the full one. On thirteen further hard tasks, chosen without sight of either, it was right in 39 of 78 runs against 28 of 78. Attach writes the shorter one since 24 December.
- **A limit:** the gates do not make a narrow fix reach the rest of a rule. Whether it does depends on how the request is worded and on whether one function owns the rule, and no count the gates take reads either. No gate was added for it.

## What was not measured

- **People.** No person read, reviewed or changed this code. A model reads a long function as easily as a short one; what debt costs a person is outside these studies.
- **Other models.** One model built and changed the code throughout, with a smaller one in a single study.
- **Debt spread through an old codebase.** The grown debt was at most that of 80 requests or ten large features. The one study of older debt tidied a single function in the path of a fix, up to a cyclomatic complexity of 40; a codebase heavy with debt everywhere was not built or found.
- **What the cleaner tree is worth.** The studies show the tree stays clean and that a model does not need it clean. Whether it is worth a quarter more a change rests on things outside them: the people who read the code, and changes wider than any tried here.
- **Which repository is typical.** On the narrow bug report, pylint and vuejs/core disagree, with five rules each and copies made by hand.

## The studies

| study | codebase | sessions | result | `DECISIONS.md` |
|---|---|---|---|---|
| Ten features in a row, with cleat and without | production application | 80 | debt after 0 of 40 steps against 40 of 40; nothing else differs | 2026-12-08 |
| Four more features on each end state | production application | 64 | no difference | 2026-12-08 |
| Six changes aimed at the debt | production application | 48 | no difference | 2026-12-09 |
| The tests in the gate | production application | 3 | a failing test is repaired only then | 2026-12-14 |
| Fixes through the heaviest functions | pylint | 51 | nothing broke | 2026-12-14 |
| A rule in 1, 2, 4 or 8 copies, asked for as general | pylint | 60 | every copy found; twice the cost at eight | 2026-12-14 |
| The same, reported as a symptom | pylint | 60 | one helper spread the fix in 7 of 15, copies in 0 | 2026-12-14 |
| Review of a change missing one copy | pylint | 65 | found in 45 of 45 | 2026-12-14 |
| Bug reports on apps grown with and without gates | booking app, twelve trees | 707 | no difference between arms | 2026-12-15 |
| Review of the narrow fixes | pylint | 30 | untouched places mentioned in 10 of 23, never required | 2026-12-15 |
| The symptom study on a second repository | vuejs/core | 60 | copies did no worse: 9 of 15 each | 2026-12-16 |
| Cleat on and off, twelve hard tasks | open-source repositories | 288 | right in 93 of 144 with cleat against 111; one task carries it | 2026-12-19 |
| An inherited failing test, with and without the tests in the gate | booking app | 68 | repaired in 8 of 12 against 0 of 24 | 2026-12-19 |
| The document attach wrote, kept and removed | open-source repositories | 192 | 57 of 96 right with it against 74 without | 2026-12-20 |
| A short document on thirteen new hard tasks | open-source repositories | 156 | 39 of 78 right against 28 for the full one | 2026-12-20 |
| A tests gate on ten hard tasks | open-source repositories | 120 | no difference: 34 of 60 against 33 | 2026-12-20 |
| The short document over ten features | production application | 60 | as clean, same cost, 1.45 times the code | 2026-12-22 |
| Short document against no cleat, 25 hard tasks | open-source repositories | 300 | 92 of 150 right against 101; green in 150 against 67 | 2026-12-24 |
| The committed attach on the same tasks | open-source repositories | 150 | 93 of 150 right; green in 150 | 2026-12-24 |
| A long function tidied before the fix | open-source repositories | 132 | no gain: 46 of 66 against 49 | 2026-12-24 |
| The project's own rules in the gate | production application | none new | failed in 11 of 100 gated steps, always mended | 2026-12-24 |
