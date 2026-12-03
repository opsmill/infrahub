# Phase 4: Propose improvements

Read the log, `$(git rev-parse --git-common-dir)/reviewing-code/proposals.md`, when it exists.
Drop a proposal rejected before unless this run gives a new reason, quoting the earlier decision
and its date. For one proposed before, say in how many runs.

Propose, under "Proposed improvements" in the report:

- **Rules and index:**
  - a "Not violations" line, for a finding declined because the rule did not name an accepted
    pattern; for debt, a cleanup task instead
  - a rule line in `.agents/rules/`, for what a pull request reviewer caught that no rule states
  - a `paths:` glob or a rule file, for a changed area no rule covers
  - a better "load before" line in an `AGENTS.md`, for an article a reviewer had to find alone
  - a narrower rule line, for a finding the user rejected because of the rule; quote the reason

  A new article in `dev/knowledge/`, `dev/guidelines/` or `dev/guides/` needs an `AGENTS.md`
  line, or `repo-context.py --check-index` fails in CI.
- **Articles:** a correction for each article statement the code contradicts (`path:line`, the
  new sentence and the `file:line` that shows it), and an addition for a fact a reviewer had to
  find in the code that the next change in that area needs too.
- **This skill**, naming the step, when a reviewer missed a listed file twice or lacked one it
  needed; every finding of one check was declined or rejected; the user rejected a finding for a
  reason the skill could have checked; the user corrected the scope, a classification or a fix;
  or a compare found a miss no rule or document change would prevent.

## After the report

Ask the user which proposals to apply; in PR mode, log them as pending without asking. Apply the
approved ones, run `python3 .agents/scripts/repo-context.py --check-index`, and do not commit.
Append one line per proposal to the log:

```text
<date> | <branch> | <target path> | <proposal> | <applied | rejected: reason | pending>
```
