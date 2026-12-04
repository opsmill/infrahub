# tasks-data-table

phase: 3 — Build in the real page (no prototype)
round: 1
base: dp-20261201-surface-background-flows-infp-624 (PR #11823, 39396a4f30); the change builds on that PR, not on develop
branch: ple-design/tasks-data-table
pr: none
live: the real Tasks page on the frontend dev server, port 8000, forwarding the API to the PR stack on port 8004
status: review fixes applied, waiting for the user
notes: 4 open
- Workflow, Branch, State and Type tags read "contains", but the task request matches the exact value (shared label).
- The object and proposed change Tasks tabs no longer show a filtered count; the shared DataTable count footer assumes a trailing actions column.
- Only the title opens a task; the old table linked every cell.
- At 1440 px the columns are wider than the card, so the table scrolls sideways.
last: reviewing-code round on 19223acfd4, fixes applied (editing the Workflow filter no longer drops the Type filter, duplicate rows, error and empty messages, cleanup, docs, specs, changelog)
next: the user tries the page; then the phase 4 review (emil-ui-polish, emil-surfaces, break-ui, emil-ui-review, emil-prep-for-prod)
blocked on: —
