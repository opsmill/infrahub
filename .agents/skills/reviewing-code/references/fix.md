# Phase 3: Fix and review the fixes

Show the classified list and wait for approval. When the user's request already asks to go on
past the review (for example "review, then run pre-ci"), apply the Fix findings without waiting
and list each Ask as a question in the report, as PR mode does.

For each approved finding, change only the lines it cites and the lines that must change with
them. Run the lint and test commands of the touched area's `AGENTS.md`, and record each command
with the end of its output, as `opsmill-product-verifying-changes` asks. Do not commit. Note each
rejected finding, with the user's reason, for Phase 4.

Rerun a browser-mode Vitest or Playwright timeout in a file the fixes did not touch once before
counting it as a failure, because load from other agents can cause it. Report both runs.

After each round, review the fixes:

- **Scope.** Revert or delete each path in `git diff HEAD --name-only` or
  `git ls-files --others --exclude-standard` that the manifest does not list, unless an approved
  Ask covers it.
- **Each fix.** A reviewer that did not write the fixes gets the classified list, `git diff HEAD`,
  the new untracked files and the `fix` and `test` evasions of the `anti-gaming.md` file of
  `opsmill-product-judging-changes`. It fails a fix that resolves nothing, resolves part of its
  finding, changes more than the finding needs, or weakens, skips or silences a test or raises a
  timeout or retry count.
- **Checks.** Run `code-review` with `high <path> ...` on the fixed files, the Rules check on
  `git diff HEAD`, the Design check when a fix moves code between files, and the Claims check when
  a fix touches docs, a changelog, a guideline or the pull request description.
- **Removed exceptions.** When a fix removes an exception from a rule, check that the rule holds
  for the code already shipped; otherwise narrow the rule or propose a cleanup task.

Stop when no P1 or P2 remains except declined or deferred ones, or after three rounds.

When an approved fix reverses a behaviour or decision written elsewhere, list under "Records to
update" each record that states the old one, with the sentence to change: the Jira ticket in the
branch name or pull request title (read with the Atlassian tools, or else give its key), the pull
request description, the `changelog/` fragments, and `dev/specs/<feature>/`. Do not edit Jira or
GitHub.
