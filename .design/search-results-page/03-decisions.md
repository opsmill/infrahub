# Decisions (rev 2 and the code review that followed it)

Direction: option 3 of the 2 November proposal, without the cards on the right (`02-directions.md`).

## Search dialog

- "View all results for “<search>”" is the last row of the Objects group, under a top
  border, and stays in view while the rows scroll. It shows only while more objects exist
  than the dialog has loaded, as in the proposal: once every match is listed, the page
  adds nothing.
- Cmd+Enter (macOS) or Ctrl+Enter in the dialog's search field opens the page, whatever row
  is selected, and the "View all results" row shows that shortcut. Enter still opens the
  selected row.
- A row can be selected while its details load. Before, the loading rows were disabled, so
  the dialog selected "View all results for “…”" first and Enter opened the page instead of the
  best match.
- No motion on the row: it is reached with the keyboard many times a day.

## Search page

- Header: the title "Search", then a search field filled with the search text. The field
  is 44 px high with 16 px text, so it reads as the page's input, not as the menu's Search
  button.
- The case-sensitive toggle sits inside the search field on the right, in the dialog and on
  the page, the same component in both. Its "off" colour changes from `text-subtle-muted`
  (2.37:1) to `text-foreground-muted`.
- The case setting of the page lives in its address, and the dialog keeps its own stored
  setting. "View all results" copies the dialog's setting into the address. Changing it on
  the page does not change the dialog: copying address state into a store is forbidden by
  `dev/guidelines/frontend/page-architecture.md`.
- One "Objects" card with the number of loaded rows in its header, followed by "+" while
  more rows match ("30+", then "60+"). The exact number shows once the last batch is
  loaded. The search API has no total count yet; a `total_count` field goes in a separate
  pull request, once the GraphQL schema change is agreed and its cost on large databases is
  capped.
- The rows load 30 at a time as the user scrolls (`SEARCH_RESULTS_BATCH_SIZE = 30`), like
  the object lists. "Loading more objects…" shows at the end of the list while the next
  batch loads; "End of results · N objects" shows after the last batch when more than one
  batch was loaded.
- When an IP address is searched, a "Parent prefixes" card lists the prefixes that contain
  it, above the objects.
- Typing in the field searches again after 300 ms (`SEARCH_RESULTS_DEBOUNCE_MS = 300`) and
  rewrites the address instead of adding a history entry per keystroke. The previous
  results stay, dimmed, until the new ones arrive.
- Each row is a link, also while its details load and when they fail, so it can be opened
  in a new tab. Down Arrow in the field moves to the first row; Up and Down move between
  rows; Up on the first row returns to the field.
- The attributes of a row sit side by side and shorten with an ellipsis; the full value
  shows on hover. The seven equal columns of the first version are gone, because they cut
  most values at 768 px and put a different attribute in the same column on rows of
  different kinds.
- False and 0 show as values, not as "-".

## Rejected

- The close button of the proposal's page header: the page is a route like every other
  Infrahub page, so the breadcrumb, the menu and the browser's Back button leave it.
- Previous and Next buttons, and the page number in the address: replaced by loading more
  rows as the user scrolls, as the frontend lead asked. The cost: Back from a result
  returns to the top of the results, not to the row the user opened.
- Changing `InfrahubSearchAnywhere.count` to the total: the backend tests rely on it being
  the number of rows returned, so the total needs a new field, `total_count`.
- A `total_count` field in this pull request: it is a GraphQL schema change that needs
  agreement first, and counting every match of a broad search on a large database has no
  upper limit yet.

## Knobs

| Knob | Value |
|---|---|
| Rows per batch on the page | 30 |
| Debounce of the page's search field | 300 ms |
| Attributes per row | At most 7, fewer when the name or label is among the first 7 columns; at most 6 plus the IP namespace for IP prefixes and addresses |
