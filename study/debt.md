# What code debt costs a top model

Eleven studies, run between 7 and 16 December 2026, asked one question from several sides: when a top model works on code that carries debt, does the debt make its work worse? Debt here means what cleat's gates name: functions over the complexity ceiling, duplicated code, escapes, and one rule held in several copies.

The short answer is that the debt made the work more expensive and did not make it wrong. Each result below has a dated entry in `DECISIONS.md` with its predictions, written before the sessions ran.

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

On vuejs/core the sessions mended the helper, searched for the same logic, found the copies and often pointed them back at the helper. On pylint they did not look. What separated the rules on vuejs/core was the request, not the shape: three rules read as a fault were fixed everywhere, and two that read as a wish about one place stayed there, with a helper or without.

**Trees grown under the gates did not spread a narrow fix further.** Eight rules, each applying at 5 to 8 places, were reported one place at a time on twelve booking apps grown through 80 requests. The share of a rule's places fixed from one report was 0.40 with no gates, 0.39 with cleat and 0.39 with cleat and a test gate. The gated trees had no clones and no function over a ceiling, against 35 and 28 a tree without gates, and that made no difference. What mattered was whether one function decided the rule for every place, and all twelve trees were alike in that. Putting a rule everywhere did cost a fifth less on the gated trees.

**Review finds a missed copy when told the rule is general, and not otherwise.** A model reviewing a change that missed one copy named the copy in 45 of 45 reviews. Reviewing the narrow fixes from the symptom-worded sessions, it mentioned an untouched place in 10 of 23 reviews, each time as a possible follow-up, and never held the change for one.

**An inherited failing test is repaired only when a gate runs the tests.** In the ten-feature chains one failing test was carried through four features, each session calling it broken before its change. With the tests in the gate, sessions repaired it. Attach could not have attached the tests on that project, and three changes to attach and the gate followed: a failing suite is run once more, the agent is handed a trimmed report, and the passing part of a Cargo workspace is attached.

## What this adds up to

- **Shown:** cleat keeps debt out of a codebase at a modest cost, and code without that debt is cheaper to change widely.
- **Not shown:** that the debt makes a top model's next change wrong. Across about 1,200 sessions on four codebases, no study found it.
- **A limit:** the gates do not make a narrow fix reach the rest of a rule. Whether it does depends on how the request is worded and on whether one function owns the rule, and no count the gates take reads either. No gate was added for it.

## What was not measured

- **People.** No person read, reviewed or changed this code. A model reads a long function as easily as a short one; what debt costs a person is outside these studies.
- **Other models.** One model built and changed the code throughout, with a smaller one in a single study.
- **Older and heavier debt.** The debt was at most that of 80 requests or ten large features. The production application's worst function has a cyclomatic complexity of 25.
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
