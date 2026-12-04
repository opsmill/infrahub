# Inventory

## Covered

- `DataTable` (`shared/components/table/data-table.tsx`) with `getRowId` for rows that are not
  nodes, `semanticTable`, `skeletonShowSelection={false}` and `renderEmpty`.
- `InfiniteScroll` (`shared/components/utils/infinite-scroll.tsx`) with an infinite query, as the
  branch list (`entities/branches/ui/branches-table/branches-table.tsx`) and the object list do.
- `TableColumnHeader` (`entities/nodes/object/ui/object-table/cells/table-column-header.tsx`): the
  column menu with "Filter"; given no `schema` it offers neither sort nor hide; `isDisabled` gives
  the plain header for a column the API cannot filter.
- `FilterPicker`, `ActiveFilterTags`, `FilterSearchInput` and `filterConditions` narrowing, as the
  repository branches card does (`entities/repository/ui/repository-branches-card/`).
- Field schemas for fields that are not schema attributes: `BRANCH_FIELD_SCHEMAS`
  (`entities/branches/ui/branches-table/branch-field-schemas.ts`).
- `metadata-date` filter definition: the date filter form writes `<name>__after` and
  `<name>__before`, which the period filters already use.
- `Dropdown` attribute kind: the filter input lists the choices and the tag shows the choice label.
- `Content.CardTitle` `description`, as the Scheduled flows tab has.
- `RefreshButton`, `NoDataFound`, `ErrorScreen`, `RetryNotice`, `TableCell`, `Link`, `DateDisplay`,
  `InlineDisplay`, `Id`.

## Close

- `TableColumnHeader` takes an `AttributeSchema`: the task fields get field schemas, as the branch
  list's fields do.
- `ActiveFilterTags` shows only filters with a definition: the related-node filter (`node__value`,
  from the object "tasks" link) needs one so it shows as a tag.

## Missing

- An infinite query for the task list: `useGetTaskList` reads the page-global `pagination`
  parameter. One `infiniteQueryOptions` with `offset` as the page parameter, as
  `get-branches.query.ts` does.

No component is built from scratch.
