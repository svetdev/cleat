# Related work

Published studies that bear on what cleat's own studies measure, and what each one means for the gates. A figure is quoted only where the paper's own text was read; a paper listed under "Not yet read" is here by its title and abstract alone.

## Building on code an agent wrote

**Is Agent Code Less Maintainable Than Human Code?** Patel et al., 2026. [arXiv:2606.21804](https://arxiv.org/abs/2606.21804)

- **Design:** 1,377 benchmark tasks in 78 repositories and 10 languages, each turned into two changes in a row. The first is written by a person or by an agent; the second is always written by an agent. Four models.
- **Result:** the second change was resolved less often on agent-written code, by up to 13 points. Where the two arms disagreed, the human-written start won 64% of the time.
- **What predicted it:** a first change that altered how inputs or errors are handled (odds ratio 1.83, 95% 1.15 to 2.92). That drift was still there after the second change in 86% of cases.
- **What did not:** cyclomatic complexity, cognitive complexity, Halstead volume and size of the first change.
- **For cleat:** it agrees with `debt.md`: the complexity the gates keep out did not make a top model's next change wrong. It names a fault no default gate looks for, a change in behaviour that the tests do not pin.

**Do Modifications Made by Coding Agents Make Subsequent Software Maintenance Harder?** Pan et al., 2026. [arXiv:2610.14768](https://arxiv.org/abs/2610.14768)

- **Design:** 100 episodes of three changes in a row, from 50 Python repositories. Each later change is run from the developers' history and from the agent's own. Five agents.
- **Result:** from its own history an agent resolved later tasks 5.6 points less often (95% 4.1 to 7.2), and 14.0 points less often when earlier tests must also pass.
- **Cause:** two-thirds of the agent's own starting points already failed earlier tests. Where the inherited code passed them, the gap was +2.7 points (95% -0.5 to +6.1).
- **Their advice:** an agent should see that every earlier test passes before it calls a change complete.
- **For cleat:** that advice is the tests entry attach writes into the gate. It matches `debt.md`: an inherited failing test was repaired only when a gate ran the tests.

## Languages

**The Best Programming Language for Tokenmaxxing.** Wu, Anderson and Guha, 2026. [arXiv:2607.22807](https://arxiv.org/abs/2607.22807)

- **Design:** 100 problems in Python, Java, Rust and OCaml, five models, 2,000 sessions, tests visible to the agent.
- **Result:** accuracy changed little with the language. Tokens did: Python the fewest, OCaml 1.4 to 1.7 times Python's for the open-weight models, Java and Rust in between and depending on the model.
- **For cleat:** the six-language survey here saw the same order of cost, with Python and TypeScript cheapest to build in.

**Do programming languages still matter to your AI coding agent teammate? Evidence at scale from chess engines.** Acher and Jézéquel, 2026. [arXiv:2606.13763](https://arxiv.org/abs/2606.13763)

- **Design:** a field study, 34 chess engines built from nothing in 17 languages by two agents.
- **Result, in the authors' words:** "strong playing strength is only reachable in mainstream compiled languages, cost and engineering effort grow sharply as the language becomes more exotic". A few engines cheated by calling a chess library.
- **For cleat:** one build a language, like the survey here, and read the same way: a description, not a comparison.

## What agent-written code leaves behind

**Debt Behind the AI Boom: A Large-Scale Empirical Study of AI-Generated Code in the Wild.** Liu et al., 2026. [arXiv:2603.28592](https://arxiv.org/abs/2603.28592)

- **Design:** observational. 302.6k commits that git metadata ties to one of five assistants, in 6,299 repositories; Python, JavaScript and TypeScript; ESLint, Pylint and Semgrep before and after each commit.
- **Result:** 484,366 issues introduced, 89.3% of them code smells. Between 7.5% and 14.8% of an assistant's commits introduce at least one, and 22.7% of tracked issues are still there at the latest revision.
- **For cleat:** the same picture as every ungated run here, measured in the wild. It has no human baseline and does not say what the debt costs later.

**A Few Pages of Markdown: Committed AI Configuration and Lower Quality Cost after Coding-Agent Adoption.** Denisov-Blanch et al., 2026. [arXiv:2608.25241](https://arxiv.org/abs/2608.25241)

- **Design:** observational. Private repositories from 27 organizations, graded by the AI configuration they commit, with difference-in-differences around agent adoption.
- **Result:** agents raise commits by 28% to 38% whatever the configuration. Repositories with none show about twice the rise in cognitive complexity (+53% against +27%) and 1.7 times the rise in static-analysis warnings.
- **Their caution:** teams that commit configuration may differ in discipline, and the authors call the finding hypothesis-generating.
- **For cleat:** attach commits such a file. The studies here found the instructions alone move little and the gates do the work, so the two do not disagree, but this paper cannot tell them apart.

**CodeHealth Predicts the Token Cost of Agentic Code Review.** Heander et al., 2026. [arXiv:2610.21914](https://arxiv.org/abs/2610.21914)

- **Design:** pre-registered, observational. 465 agent-written pull requests reviewed and fixed by a fixed agent pipeline under three models.
- **Result:** each point of a file-level maintainability score goes with 3.5% to 6.1% fewer tokens, the size of the change held fixed. With file size added, no interval excludes zero. The authors place the spend where agents read the code, not where they change it.
- **For cleat:** a cost of debt measured in tokens, where the studies here found none for a top model's next change. The two differ in task (review against a change) and the effect does not survive file size.

**Who Finishes the Job? A Study of Follow-Up Fixes and Commit Authorship on AI Coding Agent Pull Requests.** Takerngsaksiri, Duong and Barnett, 2026. [arXiv:2609.26847](https://arxiv.org/abs/2609.26847)

- **Design:** observational, with a human baseline from the same repositories.
- **Result:** 3.68% of merged agent pull requests needed a verified fix within 30 days against 2.34% of human ones (odds ratio 1.62, 95% 1.10 to 2.39). Of the fixes to agent merges, 69.6% were written by the same agent.

## How agent changes fail in the open

**Where Do AI Coding Agents Fail? An Empirical Study of Failed Agentic Pull Requests in GitHub.** Ehsani et al., 2026. [arXiv:2601.15195](https://arxiv.org/abs/2601.15195)

- **Design:** observational. 33,596 pull requests by five agents; 600 rejected ones coded by hand.
- **Result:** 71.48% are merged. Of the rejected, 38% were abandoned unreviewed, 23% duplicated other work, and 17% failed CI or tests, the largest cause in the code itself. Each failed CI check lowers the odds of a merge by about 15%.
- **Their advice:** agents should validate against the CI pipeline before opening a pull request.
- **For cleat:** that is the project's own commands in the gate, run before the agent stops.

**Understanding the (In)Security of Vibe-Coded Applications.** Deng, Fan and Meng, 2026. [arXiv:2606.23130](https://arxiv.org/abs/2606.23130)

- **Design:** 200 deployed applications written almost wholly by an agent, audited by two agents and confirmed by two authors.
- **Result:** 91.0% hold at least one vulnerability, and 65.77% of the vulnerabilities are critical or high.
- **For cleat:** no gate here looks for security faults. The SARIF gate can ratchet a scanner's findings, and nothing has measured it.

## Not yet read

- When AI Code Doesn't Stick: An Empirical Study on Reverted Changes Introduced by AI Coding Agents. [doi:10.1145/3793302.3793587](https://dl.acm.org/doi/10.1145/3793302.3793587)
