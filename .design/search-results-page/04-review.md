Level: full; reviewed revision: rev 1 (fb6cc03216); fixed revision: rev 2

This review predates the removal of the total count (8edcd2bfc9): the count states below no
longer exist, and the Objects header now shows the number of loaded objects, followed by "+"
while more objects match.

The review ran on a local build (port 8011) with the worst-case data of branch
`review-pr-11774`: 45 devices, one with a 140-character name, Japanese text and emoji, a
400-character description, a 10-digit number, a long dropdown label, four nested prefixes.
The rev 2 screenshots are in `screenshots/`.

## Pass 1: Tidy (`emil-ui-polish`, `emil-surfaces`, `emil-design-foundations`)

- Fixed: "End of results" and "Loading more objects…" measured 2.37:1 (light) and 2.75:1
  (dark). Both use `text-foreground-muted` now, in the page and in the dialog, which share
  one component for the end of the list.
- Fixed: the focus ring of a page row measured 1.42:1, because the row had no border for
  `focus-visible:border-ring`. The row has a transparent border now.
- Fixed: the first load showed a centred spinner, then the card, and rows grew from 60 to
  64 px. The Objects card now shows 8 skeleton rows, and every row is at least 64 px high.
- Fixed in part: the toggle's radius follows its field (6 px on the page, 8 px in the
  dialog). Accepted: its hit area stays 32 × 32 px, because a 40 px button does not fit inside
  the dialog's 40 px field.

## Pass 2: Stress (`break-ui`)

- Fixed (Blocker): the kind label kept its full width and squeezed the node name to one
  letter at 200% zoom. The name now keeps at least 96 px and the kind label shortens first,
  up to half the row, with its full text on hover.
- Fixed: a 150-character search text overflowed the "No objects match" and error messages.
  Both wrap anywhere now.
- Fixed: one long value squeezed the other attributes of its row. Each attribute is capped
  at 192 px.
- Accepted: each row loads its own details (one request per row, 30 per batch). The dialog
  already works this way; one request per kind per batch is a separate change.
- Pre-existing, not changed: the 10-digit number shows without separators.

## Pass 3: Critique (`emil-ui-review`, then the Usability list)

- Fixed (Mental Model): on an IP search the arrow keys skipped the parent prefixes and
  stopped between the two cards. One handler on the results now moves through every row of
  both cards, and Up on the first row returns to the field.
- Fixed (Paradox of the Active User): the "View all results" row shows its shortcut, ⌘↵ or
  Ctrl ↵, instead of an arrow.
- Accepted (Law of Similarity): for the same search the dialog shows "Objects 20+" and the
  page shows 47. The dialog would need one count request per search typed; the page is
  where the user goes for the full picture.
- Pre-existing, not changed: a failed dialog search hides the Objects group and shows only a
  toast.
- Pre-existing, not changed: with "Case sensitive" on, the backend also matches the
  lowercase, uppercase and capitalised spellings of the search.

## Pass 4: Readiness (`emil-prep-for-prod`, marketing and SEO checks skipped: not a public page)

- Fixed: "Loading more objects…" was a status region inside the spinner's status region, so
  screen readers announced it twice. The outer role is gone.
- Clean: no `console`, `TODO`, `transition-all` or z-index values; the page field's text is
  16 px.
- Pre-existing, not changed: the field placeholder measures 2.59:1, from the shared
  `inputStyle`.
- Not verified: screen reader output and touch devices.

## Pass 5: By hand

- Tab order: field (focused on load), case toggle, then the rows, with a visible ring.
- Dark mode: all text 6.7:1 or more, except the placeholder (pre-existing).
- No sideways page scroll at 1024, 768 and 720 px, in the page and the dialog.
- Every state renders: first load, empty search, no match (with and without case
  sensitivity), search failed, count failed (the list still works), next batch loading,
  next batch failed, row details failed, 47 rows with the end line.

The gate is clean.
