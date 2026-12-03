# Phase 5: Report

Restore files set aside in Phase 0 with `git stash apply <sha>`, then drop that entry
(`git stash list --format='%gd %H'` gives its reference).

Leave out empty sections. A finding line is
``- <check>: `file:line`: <finding> (<source path:line>; P1/P2/P3)``.

```markdown
## Review: <branch or pull request URL> (base: <base>, from <argument | pull request | closest of stable/develop>)

Scope: <branch | PR mode>, <committed only | with uncommitted>; left out: <globs>; set aside: <paths>
Requirement from: <spec path | ticket or issue | pull request description | the user | none found>
Read: <skill files>; <rules, AGENTS.md and articles, per reviewer>; not read: <paths>
P1: <n> | P2: <n> | P3: <n>; fixed: <n>, declined: <n>, deferred: <n>, asked: <n>, rounds: <n>
Ask First changes: <list | none>
Checks after the fixes: <each command, with the end of its output>
Skills not installed: <list | none>

### Questions for you
- <finding line>; the fix would contradict <quote or commit>, or <the decision and its missing reason>

### Fixed
### Findings to fix (PR mode: not applied)
### Declined (paste into the pull request description)
- <finding line>: <reason>
### Deferred
### Pre-existing
### Records to update
- <record> <link or path>: "<old sentence>" becomes "<new sentence>"
### Decisions
| Decision | `file:line` | Alternative the codebase uses | Reason written in |
|---|---|---|---|
### Advisory (P3)
### Out of scope
### Rejected by you
- <finding line>: <reason>
### Proposed improvements
- <Rules and index | Articles | This skill>: `<target>`: <change> (<what shows the need>; <new | proposed in n runs>)
```

In PR mode, list each Fix under "Findings to fix (PR mode: not applied)" instead of "Fixed".

When the user asks for a prompt that another agent will follow to make these fixes, the prompt:

- lists the files to read before the code: the rule and the article that each finding cites
- asks for a test of each state or branch that a fix adds, and for the same fix in every copy of
  the pattern in the change
- asks the agent to update the docs, changelog fragments and `dev/specs/` files that the fixes make
  untrue, as the "Always Do" list of `AGENTS.md` requires; it never tells the agent to leave them
  unchanged

Save it to `$(git rev-parse --git-common-dir)/reviewing-code/<name>.md`, replacing any earlier
one, where `<name>` is the branch with each `/` replaced by `-`, or `pr-<n>` in PR mode. It is in
`.git`, so it is never committed and every worktree reads it. In PR mode, remove the temporary
worktree when one was created: `git worktree remove --force <scratchpad>/pr-<n>`.

Then follow "After the report" in `references/improve.md`.
