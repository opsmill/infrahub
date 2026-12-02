# artifact-check-retry

phase: 3 — Refine
round: 1
base: feat/retry-failed-artifacts-backend (opsmill/infrahub#11724, merged in at 017662de5a)
branch: ple-design/artifact-check-retry
pr: — (not opened: waiting for the user's go-ahead to push and open the draft design PR)
live: /_proto/artifact-check-retry?dj.variant=split&dj.rev=6 (lead direction since 2026-12-02); split rev 4 and rev 5, inline rev 5 and rev 6, failures-first rev 3 stay reachable
preview: — (needs the design PR with the cd/preview label)
status: awaiting feedback since 2026-12-02
notes: 0 open · 0 addressed · 0 declined · 0 deferred
gathered: user messages in the session, 2026-12-02 (go with split; categories; summary of every failure; Run all and Retry failed at every scope; tab renamed CI Pipeline)
last: split rev 6: a Retry button on each failed check of the detail panel again, Run again on hover on passed checks; menus elsewhere unchanged from rev 5. The canvas https://claude.ai/artifact/Mnbfp3jXS6rvGMKHRoDv3M still shows rev 5 (version 17)
next: The user reviews split rev 6 and decides whether the pie charts follow the categories, where the pytest repository tests go, whether long categories get a Show all link, how phase 1 looks in this direction, whether to update IFC-3667, and whether the canvas gets rev 6.
blocked on: the user's feedback on split rev 6; approval to propose the input change to the author of #11724; approval to push and open the draft PR
