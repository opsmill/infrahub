# System inventory: search results page

## Covered

- `@infrahub/ui`: `Card`, `CardHeader` (Objects and Parent prefixes cards), `Button`
  (Try again), `Tooltip`, `ScrollArea`, `Breadcrumbs`, `BreadcrumbItem`.
- Shared: `InfiniteTrigger` (`shared/components/utils/infinite-trigger.tsx`, loads the next
  batch when the end of the list is in view, as in the dialog and the object tables),
  `CountBadge` (the dialog's Objects count), `LoadingIndicator`, `Skeleton`, `Icon`,
  `inputStyle` and `focusVisibleStyle` (`shared/components/ui/style`), `Content.Card`.
- Search: `SearchResultNodeContent` (the summary, its skeleton or an error) and
  `SearchResultNodeSummarySkeleton`, shared by the dialog and the page;
  `SearchAnywhereItem` (cmdk item that navigates and closes the dialog);
  `SearchCaseSensitiveToggle`.
- Data: no count request; the Objects header counts the loaded rows.

## Close

- `SearchCaseSensitiveToggle`: right control, but its "off" colour (`text-subtle-muted`)
  measures 2.37:1 against the field, under the 3:1 minimum for controls. Fix the colour; use
  the same toggle inside the dialog field and the page field.
- `SearchAnywhereGroup`: a scrolling group with a heading; it has no place for a row that
  stays at the bottom of the group while the rows scroll. Add a `footer` slot.
- `DataTable` count footer: shows a total for tables only; the search page is a list of
  links, not a table, so the count goes in the card header with `CountBadge`.

## Missing

- A page-sized search field. Built from `inputStyle`, the search icon and the case toggle,
  like the dialog field but taller, so it does not look like the menu's Search button.
- A total count in the search API. `InfrahubSearchAnywhere.count` returns the number of
  rows in the response, not the number of matches; a total needs a `total_count` field,
  left for a separate pull request.
