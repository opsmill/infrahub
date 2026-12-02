Level: full; reviewed revision: 2f005c8d18 (develop merged in); fixed revision: the commit that adds this review

Review 1 (rev 1, fb6cc03216) ran before the total count was removed; read it with
`git show 5e03b67418:.design/search-results-page/04-review.md`. Its fixes still hold: the
contrast of the end line, the row focus ring, the loading rows, the kind label that shortens
before the name, the wrapping of long search texts, the 192 px cap on an attribute, the arrow
keys across both cards and the ⌘↵ shortcut on the "View all results" row.

Review 2 ran on a local build (port 8011) with the worst-case data of branch
`review-pr-11774`: 45 devices, one with a 140-character name, Japanese text and emoji, a
400-character description, a 10-digit number, a long dropdown label, four nested prefixes.

## Pass 1: Tidy (`emil-ui-polish`, `emil-surfaces`)

`emil-design-foundations` was not invoked: only one finding was about spacing or hierarchy, below the three that call for it.

- Fixed: loaded rows were 66 px and the loading rows 64 px, so the list moved 16 px by the
  8th row. The attribute line has a fixed height of 28 px, and the loading rows match it:
  every row is 66 px on the page and 64 px in the dialog, loading or loaded.
- Accepted: the case-sensitive button has an 8 px radius inside a 12 px field, and sits 7 px
  from the right edge of the page field and 8 px from its top. The square button and its
  place in the dialog came with the last commits of #11774; keeping them keeps the dialog
  the same as on develop.

## Pass 2: Stress (`break-ui`, with the seeded data)

- Fixed: at 768 px every attribute shrank at once, so "Active" showed as "A…" and the
  10-digit number was cut. Each attribute keeps its width, up to 192 px, and the attributes
  that do not fit move to a second line that the row hides.
- Held: the 140-character name, Japanese text and emoji, 150-character searches, a long
  search text in the "View all results" row, and the 4 parent prefixes of an IP search.

## Pass 3: Critique (`emil-ui-review`, then the Usability list)

- Deferred, also on develop (Doherty Threshold): after a search text is pasted into the
  dialog, no row is selected, and Enter does nothing until Down Arrow is pressed. A
  documentation row that loads first also stays selected when the object rows appear above
  it. cmdk selects the first row only while nothing is selected; the fix controls the
  selected row of the dialog and goes in a separate change.
- Accepted, also on develop (Fitts's Law): the case-sensitive button is 28 × 28 px. Its size
  came with #11774.
- Passed: Familiar, Few choices, Grouping, Little to remember, Infrahub does the work,
  Feedback.

## Pass 4: Readiness (`emil-prep-for-prod`, marketing and SEO checks skipped: not a public page)

- Fixed: "Could not load more objects." was outside any live region. The end of the list is
  now one polite live region that stays in the page and holds the loading, the failure and
  the end of the results, with the spinner's own status hidden. It uses `aria-live` rather
  than a status role, which the dialog's listbox may not contain.
- Also on develop, not changed: the dialog's "Loading..." uses three dots; the field
  placeholder measures 2.59:1 (light) and 2.29:1 (dark), from the shared `inputStyle`.
- Not verified: screen reader output and touch devices.

## Pass 5: By hand

- Tab order: sidebar, header, field, case-sensitive button, then the rows, with a visible
  ring.
- Dark mode: all text 6.7:1 or more, except the placeholder.
- No sideways page scroll at 1024, 768 and 720 px, in the page and the dialog.
- Every state renders: first load, empty search, no match (with and without case
  sensitivity), search failed, next batch loading, next batch failed, row details failed,
  previous rows dimmed while a new search loads, 47 rows with the end line.

The gate is clean.
