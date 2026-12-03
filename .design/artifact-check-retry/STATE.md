# artifact-check-retry

phase: 5 — Hand off
round: 1
base: feat/retry-failed-artifacts-backend (opsmill/infrahub#11724, merged in at 017662de5a)
branch: ple-design/artifact-check-retry (design); ple-artifact-check-retry (implementation, worktree ~/.claude-worktrees/infrahub-artifact-check-retry)
pr: — (not opened: no approval to push; the user asked to implement directly on 2026-12-02)
live: /_proto/artifact-check-retry?dj.variant=split&dj.rev=8 (chosen direction, reviewed, 2026-12-02); split rev 4 to rev 7, inline rev 5 and rev 6, failures-first rev 3 stay reachable
preview: — (needs the design PR with the cd/preview label)
status: handed off
notes: 0 open · 0 addressed · 0 declined · 0 deferred
gathered: user messages in the session, 2026-12-02 (go with split; categories; summary of every failure; Run all and Retry failed at every scope; tab renamed CI Pipeline)
last: implementation of split rev 8 on ple-artifact-check-retry; prototype removed there; differences in 03-decisions.md
next: finish reviewing-code (fix round 1), commit the fixes; then wait for #11724 and #11735 to merge, rebase onto develop, and ask before pushing
blocked on: #11724 and #11735 to merge (the user's answer of 2026-12-02); approval to push and open the PR
