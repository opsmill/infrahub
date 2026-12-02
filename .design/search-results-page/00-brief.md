# Brief: search results page (PR 11774, second round)

Sources:

- Pull request: https://github.com/opsmill/infrahub/pull/11774
- Design proposal of 2 November 2026, "3. Infinite scroll and search page":
  https://claude.ai/artifact/5ym6ifSMPLumJvTC6YYrcW
- Review comments from the frontend lead on the PR, 2 December 2026 (copied below).

## Answers

- **Done looks like**: a user types a search in the search dialog, opens "View all results",
  and lands on a page whose search field holds the same text and case setting. The page
  shows how many objects match and loads more as the user scrolls, like the other Infrahub
  lists.
- **Who**: a network engineer who searched from the dialog (Ctrl+K or the menu's Search
  button) and needs more than the matches the dialog shows, for example to open several of
  them in new tabs.
- **Riskiest assumption**: the total count stays fast enough on large databases to show it
  next to the first results. The count runs as its own request so that a slow count never
  delays the list.
- **Out of scope**: the "Go to" and "Documentation" cards on the right of the proposal's
  search page; filters by kind; sorting other than best match first.

## Review comments this round answers

1. Pagination is not like the other pages, which load more as the user scrolls, and it
   does not match the legacy pagination component.
2. The case-sensitive button is not consistent with the app, sits far from the search
   text, and is hard to see.
3. The page does not show the search text in a search field, which is confusing.
4. "View all" belongs inside the Objects results of the dialog, not in its own section.
5. There is no total count of the results.
6. Code changes from the first review
   (`.git/reviewing-code/wvd-search-all-results-page.md` in the main checkout).

## Skipped passes

- Product framing (`emil-product-thinking`) skipped: the problem and the options are
  already written in the 2 November proposal.
- `grilling-ideas` skipped: the direction is settled by a written source, the proposal's
  option 3 without the cards on the right, chosen by the frontend lead in the PR review.
- Phase 2 (explore) skipped: the user picked the direction from the proposal's existing
  options, so no new prototype was built. The PR code is the revision being refined.
