# tasks-data-table

phase: 3 — Build in the real page (no prototype)
round: 1
base: dp-20261201-surface-background-flows-infp-624 (PR #11823, 39396a4f30); the change builds on that PR, not on develop
branch: ple-design/tasks-data-table
pr: none
live: the real Tasks page on the frontend dev server, port 8000, forwarding the API to the PR stack on port 8004
status: waiting for the user to try the page
notes: 2 open
- Workflow and Branch filters match the exact value, but their tags read "contains", like the object list's attribute filters.
- At 1440 px the columns are wider than the card, so the table scrolls sideways.
last: Tasks list on DataTable with infinite scroll, Filter picker, column filter menus and editable tags; Task Overview description; docs, changelog and spec notes
next: the user tries the page; then the phase 4 review (emil-ui-polish, emil-surfaces, break-ui, emil-ui-review, emil-prep-for-prod)
blocked on: the PR stack's Neo4j container was killed for lack of Docker memory; the object and proposed change Tasks tabs are not checked in the browser yet
