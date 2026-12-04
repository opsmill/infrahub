# Brief: Tasks list on the shared data table

Source: the owner's request of 2026-12-04, after trying PR #11823 at bc29b60f35 locally:
"convert the old tasks table to use the new data table + all the columns and filters actions for
what is available so when enabling filters it's consistent, right now we have new filters + old
filters at the same time"; "a subtitle in the task overview page so there is no layout change
between the task and the scheduled tasks pages"; "the least amount of changing but changing enough
so it works and it's consistent"; "keep everything that is currently available in the new table
with infinite pagination".

- **Done looks like**: on the Tasks tab, every filter, the drill-down limits of a scheduled flow
  included, shows as one tag in one row and is set from a column menu or the Filter picker; the
  list loads more rows as the operator scrolls; switching between the Tasks and Scheduled flows
  tabs does not move the tabs.
- **Who**: an operator checking background work. Just before, they selected a scheduled flow on
  the Scheduled flows tab, or opened Tasks from the menu or an object. (assumed)
- **Riskiest assumption**: that the filters the task API takes (branch, state, workflow type,
  workflow, expected start, search, related node) are enough, since the column menus can offer
  only those. (assumed)
- **Out of scope**: sorting (the API orders by start time only), new columns, the Scheduled flows
  table, the task details page, the tasks cards on branch and proposed change pages.

Skipped:
- Product framing (`emil-product-thinking`): skipped, the owner asked for this change after using
  the screen.
- Grilling (`grilling-ideas`): skipped, the request names the result, the scope and the constraint
  ("least amount of changing"). The two answers marked (assumed) need the owner's confirmation.
- Prototype (phase 2): skipped at the owner's request ("without prototype"); the change is made in
  the real Tasks page, on top of PR #11823.
