Full review of split rev 7 (`split/rev-07.tsx`), fixes in split rev 8 (`split/rev-08.tsx`), 2026-12-02.

# Review of "List and detail", rev 7

The passes ran on the running prototype, with every dataset of the *Data* knob, at 1024, 1280 and 1440 px, at 200% zoom, and in both themes. The skills ran with the Skill tool, each in its own subagent:

| Pass | Skills and lists |
| --- | --- |
| 1. Tidy | `emil-ui-polish`, `emil-surfaces`, then `emil-design-foundations` (four findings about spacing), the *Tidy* list |
| 2. Stress | `break-ui`, on the datasets of the *Data* knob, with no toggle added |
| 3. Critique | `emil-ui-review`, then the *Usability* list |
| 4. Readiness | `emil-prep-for-prod` (`audit`), without its marketing and SEO checks because the view is product UI, then the *Readiness* list |
| 5. By hand | tab order, focus ring, dark mode, narrow window, every state |

Several passes found the same problem. Each problem is listed once, with the passes that found it.

## Fixed in rev 8

- **The links failed contrast** (tidy T1, critique C2, stress 9, readiness A). "Show the full message" and "Show all" used `text-custom-blue-600`: 3.67:1 to 4.20:1 at 12 px. They now use `text-accent`: 4.87:1 in light, and #a7d9e6 in dark. "Failed again" and "Passed on retry" use `text-danger` and `text-success` instead of the `-strong` tokens (4.07:1 to 4.33:1).
- **Previous and Next dropped keyboard focus** when they became disabled (critique C1, readiness A). They use `isDisabledAndFocusable`.
- **A card's Retry dropped keyboard focus** when its check started to run (readiness A). The card keeps its Retry button, disabled, with "Wait for this artifact to finish rendering". The tooltip around a guarded button stays mounted, so the button is not replaced when it becomes disabled.
- **A retried check that passed left the page** (critique C3, stress 3, readiness E). The order of the cards is fixed when a validator opens, so "Passed on retry" shows where the engineer pressed Retry.
- **"Retry all" moved the detail to another row** (stress 2). The first selection is kept in state.
- **At 200% zoom the detail panel shrank to 12 px** (stress 1, readiness C). Below 1024 px of window width, the list sits above the detail. The name in the detail header no longer has a minimum width.
- **The detail name and long target names were cut** (stress 4 and 5). The detail name wraps. A target name wraps to two lines, with the full check name in its title.
- **The confirmation title overflowed at 200% zoom** (stress 6). The definition name moved into the description, which wraps.
- **"1…" looked like a cut-off name** (critique C7, stress 7). A running row says "1 running".
- **"Show all 24 · 1 more failed" counted definitions** while every other count counts checks (critique C6, stress 8). It now says "Show all 24 · 10 failed checks hidden".
- **The summary grew by a line when a retry started and ended** (critique C5), so the list moved under the pointer. The retrying, waiting and result messages share one status line.
- **The disabled reason "Wait for this check to finish" was wrong after a card retry** (critique C4). It is now "Wait for the current run to finish". #11724 refuses a run of a definition while its previous run has not finished, so the other Retry buttons of that definition stay disabled.
- **"Retrying …" toasts were green success toasts** (critique C8), and showed at the same time as "The retry did not run". They are information toasts.
- **"in 6 validators"** was the only use of the word "validator" (critique C10). The summary says "Retrying 65 checks…".
- **Plain buttons had the browser's focus outline** (critique C9). The row, "Show the full message" and "Show all" use the design system's focus ring.
- **Icons were 14 px and the spinner 16 px** (tidy T2), so names did not line up. All icons are 16 px.
- **Rows were 36 or 38 px high** (tidy T3). Rows are at least 40 px high.
- **A category heading sat as close to the group above as to its own rows** (tidy T4). The gap between categories is 24 px.
- **The rejection notice touched the header border** (tidy T5). It has an 8 px margin on every side but the bottom.
- **The summary text did not line up with the category headings** (tidy T6). The summary has 16 px side padding.
- **The detail heading and the first category heading had different centres** (tidy T7). The detail header is 48 px high.
- **Small hit areas** (tidy T8). The ⋮ buttons and the "Run again" button have a 40 px hit area; the text links have 16 px more height.
- **The rejection notice may not be announced** (readiness A). The notices render inside a live region that is always mounted.
- **The heading outline skipped a level** (readiness A). The list has a visually hidden heading, "Checks of this proposed change".
- **A hidden row menu opened on a tap** (readiness C). On screens without hover, the hidden menu of a row that is not selected ignores taps. The selected row shows its menu.
- **The tab badge showed "12" while loading** and did not use `formatCount` (stress 11, readiness E). It shows no count while the list loads or fails to load, as today's tab does.
- **Actions with no backend** (readiness checklist 3). Rev 8 offers only what #11724 supports, as planned in `03-decisions.md` ("If only #11724 ships"):
  - generator and user check cards have no actions;
  - "Retry failed" on a generator, user-defined, repository, data or schema check runs that check type again, and its description says so;
  - "Run all" on an artifact definition renders the artifacts that the branch changes (`validator_id`), after a confirmation;
  - "Run again" on a passed artifact sends `validator_id` and `check_ids`.

## Accepted

- **No pending state while a request runs** (readiness D, blocker). The prototype has no request: its simulated hook changes state at once. The implementation must set `isPending` on the pressed button and `isLoading` on the confirmation, and close the confirmation only on success. Recorded in `05-implement.md` under *Replace*.
- **"View the failed task in Tasks" links to `#tasks`** (readiness H). The prototype has no task. The implementation links to the Tasks tab of the proposed change. Recorded under *Replace*.
- **A loading skeleton** (readiness E). The view keeps the app's `LoadingIndicator`, as the other proposed change tabs do. A skeleton for every tab is a separate change.
- **`Row` and `Col` containers, and the inline list width** (tidy T9). The width comes from the prototype's *List width* knob. The implementation uses `w-80` and the containers from `styling.md`. Recorded under *Resolve*.
- **Nested radii** (tidy T10). Every panel, row and card of the app uses `rounded-md`. Changing them in this view only would make it differ from the other proposed change tabs.
- **The "into main" badge is cut at 1024 px** (stress 10). It is in the prototype's copy of the proposed change header, which the implementation does not change.
- **The tab order reaches the detail panel after the list** (by hand). With 5 rows per category, there are at most about 46 tab stops before the detail panel. The list comes first on the screen too.

## By hand

- Tab order from the summary: "Retry N failed", "Run all", each category menu, each row and its menu, then the detail panel. The focus ring shows on every stop.
- Dark mode: every color comes from a token; nothing is hard-coded.
- No sideways scroll at 720, 1024, 1280 and 1440 px, in every dataset.
- Every state renders: worst case, nothing failed, one small definition, no checks, signed out, only system checks, many definitions, loading, failed to load. No console errors.

## Not checked

Reading order with VoiceOver, and real touch devices.

The gate is clean: every finding is fixed in rev 8 or accepted above with a reason.
