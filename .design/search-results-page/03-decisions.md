# Decisions, rev 1 (implemented in the PR code)

Direction: option 3 of the 2 November proposal, without the cards on the right (`02-directions.md`).

## Search dialog

- "View all results for “<search>”" is the last row of the Objects group, under a top
  border, and stays in view while the rows scroll. It shows only while more objects exist
  than the dialog has loaded, as in the proposal: once every match is listed, the page
  adds nothing.
- Cmd+Enter (macOS) or Ctrl+Enter opens the page from anywhere in the dialog, whatever row
  is selected. Enter still opens the selected row.
- A row can be selected while its details load. Before, the loading rows were disabled, so
  the dialog selected "Show all results" first and Enter opened the page instead of the
  best match.
- No motion on the row's arrow: the row is reached with the keyboard many times a day.

## Search page

- Header: the title "Search", then a search field filled with the search text. The field
  is 44 px high with 16 px text, so it reads as the page's input, not as the menu's Search
  button.
- The case-sensitive toggle sits inside the search field on the right, in the dialog and on
  the page, the same component in both. Its "off" colour changes from `text-subtle-muted`
  (2.37:1) to `text-foreground-muted`.
- Changing the case setting on the page also changes the setting the dialog opens with,
  so the two never disagree.
- One "Objects" card with the total number of matches in its header. The count is its own
  request, so a slow count never delays the rows.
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
  the number of rows returned, so the total is a new field, `total_count`.

## Knobs

| Knob | Value |
|---|---|
| Rows per batch on the page | 30 |
| Debounce of the page's search field | 300 ms |
| Attributes per row | 7, 6 plus the IP namespace for IP prefixes and addresses |
