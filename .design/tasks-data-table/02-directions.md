# Direction

No prototype (the owner asked for none). One direction, made in the real Tasks page.

## Chosen: the repository branches card pattern on the Tasks list

- Toolbar: refresh, search, the Filter picker; one row of filter tags under it.
- `DataTable` in `InfiniteScroll`, the current columns, a column menu with "Filter" on the columns
  the API filters (Branch, State, Workflow, Type).
- The URL filter names stay (`branch__value`, `state__value`, `workflow__value`,
  `workflow_type__value`, `expected_start__after`, `expected_start__before`, `node__value`, the
  search), so the Scheduled flows drill-down and the object "tasks" link keep working.

## Rejected

- Keeping the old table and the filter sheet, with tags only for the drill-down limits: two ways to
  set filters, and the counter "Filters: N" counted filters that only the tags showed. This is what
  the owner tried and rejected.
- The `@infrahub/ui` `Table` with `TableLoadMoreItem`: it loads more rows on scroll, but it has no
  column menu, so filters would stay in a separate form.
- Page-based `PagedTableCard`: the owner asked for infinite pagination; page numbers also made the
  list stay on a page past its end when a filter changed (bug B2 of the PR's manual checks).
