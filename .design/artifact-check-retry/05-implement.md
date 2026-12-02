# Implement "List and detail", rev 8

## Lift as is

- `frontend/app/src/pages/_proto/artifact-check-retry/split/rev-08.tsx`, split into the files of `frontend/app/src/entities/diff/ui/checks/`:
  - the summary bar, pie charts and "Run all" / "Retry N failed" → `checks-summary.tsx`
  - `CATEGORIES`, `CategoryGroup` with "Show all", `needsAttentionFirst` → a new `checks-list.tsx`
  - `ListItem`, `StateIcon` → `validator.tsx`
  - `Detail`, with the fixed order of cards and the pager → `validator-details.tsx`
  - `CheckCard` → `check.tsx`, keeping today's conflict blocks for data and schema checks (`DataIntegrityConflicts`, `SchemaIntegrityConflicts`), which the prototype does not show
  - `ActionsMenu`, `GuardedButton`, `ScopeAction`, the reveal classes and `RejectionNotice` → `checks-actions.tsx`
  - the layout of `SplitRev08` → `checks.tsx`
- `ChecksPie` and `pieLabel` from `review-parts-v1.tsx` → `checks-summary.tsx`, replacing today's `PieChart` and its keyboard stops.
- All copy, the states (no checks, nothing failed, signed out, loading, failed to load, running, retrying, rejected) and the disabled reasons.
- The tab label "CI Pipeline" → `entities/proposed-changes/ui/tabs/checks-tab.tsx`. The URL segment stays `checks`.

## Replace

- `use-simulated-checks-v6.ts` and the fixtures → the queries of `entities/diff/api/`:
  - `GET_CORE_VALIDATORS`: drop the `checks` list that no component reads; add the count of failed checks, `checks(conclusion__values: ["failure", "unknown"]) { count }`; poll with `refetchInterval` while a validator is queued or in progress, and stop when none is.
  - `GET_VALIDATOR_DETAILS`: the checks of the selected validator, a page at a time, with `failed_first: true` from #11735, and the card fields in the same query, so a card makes no request of its own (`GET_CHECK_DETAILS` is no longer used by the tab). Poll while the selected validator runs.
- The simulated actions → `RUN_CHECK` with the variables `retryFailedOnly`, `validatorId` and `checkIds`, as in the table of `03-decisions.md`, "Split rev 8". After success, invalidate the validator list and the details of the validator.
- The instant state change → the mutation's pending state: `isPending` on the pressed button, `isLoading` on the confirmation, which closes only on success (`04-review.md`, accepted).
- `useRetryTracker` stays on the client, because the mutation returns only `ok`.
- The simulated rejection → phase 1 shows the GraphQL error toast for a refused request, and the "Retrying …" toast links to the Tasks tab of the proposed change. The inline notice "The retry did not run" needs a query of the proposed change's failed tasks, which is not built (see `05-handoff.md`, open questions).
- `href="#tasks"` → the Tasks tab URL from `proposed-change-urls.ts`.
- `PageFrame` → the real details page and tab bar.
- The selected validator → a URL query parameter, so a link opens the same validator.
- `useLoadState` → the query's pending and error states.
- `isAuthenticated` from the fixtures → `useAuth()`.

## Resolve

- List width: `w-80` (the 320 px of the *List width* knob), with the `Row` and `Col` containers of `styling.md`.
- Rows of a category before "Show all": `CATEGORY_ROWS = 5`.
- Checks per page: 10, the default of `usePagination`.
- Tab badge: the number of validators, as today.
- *Data* and *After a retry* knobs: none; they only drive the simulation.

## Do not lift

- The history panel, the pin layer and the notes store.
- `split/rev-01.tsx` to `rev-07.tsx`, and every revision of the other directions.
- `fixtures-v*.ts`, `use-simulated-checks-v*.ts`, `page-frame-v*.tsx`.

## Tests to write

- Component tests next to the components, with `tests/components/render.tsx` and mocked `api/` modules:
  - the list groups validators into the four categories, hides a category with no validator except System checks, and shows "Show all N" after 5 rows;
  - the actions of each scope send the variables of the table in `03-decisions.md`;
  - a disabled action shows its reason;
  - a failed artifact card has "Retry", a generator card has no action;
  - the summary counts failed checks by category.
- Query key tests for the changed queries.
- `tests/e2e/proposed-changes/test_proposed_changes_checks.py`: the tab label "CI Pipeline" and the new summary texts. Regenerate the docs screenshot `topics/proposed_change/pc_tab_checks`.

## Teardown, before the PR opens

- Delete `frontend/app/src/pages/_proto/artifact-check-retry/` and its route in `frontend/app/src/app/router.tsx`.
- Search for `PROTOTYPE design-jam artifact-check-retry`: the search must return nothing.
- Keep `.design/artifact-check-retry/`, screenshots included.
- Once the PR opens, add its URL and the date the prototype was removed to `05-handoff.md`.
