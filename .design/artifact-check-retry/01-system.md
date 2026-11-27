# Retry artifact checks: inventory of the Checks view

Base: `feat/retry-failed-artifacts-backend` at `017662de5a` ([opsmill/infrahub#11724](https://github.com/opsmill/infrahub/pull/11724)). It was merged into the design branch on 2026-11-27, because #11724 changed after phase 0. Every statement below comes from the files named next to it, read on that commit.

## The Checks view as an engineer uses it today

- **Summary row** (`frontend/app/src/entities/diff/ui/checks/checks-summary.tsx`):
  - One pie chart per validator kind, with slices for success, in progress, failure, queued and unknown.
  - The charts count validators, not checks (`entities/proposed-changes/ui/checks.ts`). An artifact definition has one validator, so 10 failed artifacts out of 1,000 in one definition show as one failed slice.
  - A "Retry all" ghost button that sends `check_type: ALL`.
  - A retry icon per validator kind, which replaces the kind label on hover only. It is a `div` with an `onClick` handler (`shared/components/buttons/retry.tsx`), so a keyboard user cannot reach it and a screen reader has no label for it.
  - On success the frontend shows a "Checks are running" toast and invalidates the validator list once. Nothing refreshes the list after that (`get-validators.query.ts` has no `refetchInterval`).
- **Validator list** (`checks.tsx`, `validator.tsx`):
  - One accordion per validator. The title row holds a state icon, the label (`Artifact Validator: <definition name>`), the duration, a link to the artifact definition and an information popover.
  - The title row has no action.
- **Checks of one validator** (`validator-details.tsx`, `check.tsx`):
  - 10 checks per page, in the order the backend returns them. [opsmill/infrahub#11735](https://github.com/opsmill/infrahub/pull/11735) lists failed checks first.
  - All open validators share one page parameter in the URL (`shared/hooks/usePagination.ts`), so changing the page in one validator changes it in the others. #11735 gives each validator its own parameter.
  - Each check card loads its own details with one request per check (`useGetCheckDetails`).
  - An artifact check is named `<artifact name>: <target name>` (`backend/infrahub/artifacts/checks.py`). Its message is in a nested accordion. The card has no action.
- **Checks tab badge** (`entities/proposed-changes/ui/tabs/checks-tab.tsx`): it shows the number of validators, not the number of failures.
- **Data already loaded and not used**: the validator list query (`entities/diff/api/get-validators-from-api.ts`) fetches the conclusion and severity of every check of every validator, without a limit. Nothing in the view reads them.

## What the backend accepts on the base branch

The generated frontend types already include the new inputs (`shared/api/graphql/generated/types.ts`, `ProposedChangeRequestRunCheckInput`). The mutation still returns `ok` only, with no task ID and no count.

| Engineer's intent | Inputs | What runs |
|---|---|---|
| Retry every failed artifact check | `check_type: ARTIFACT`, `retry_failed_only: true` | For each artifact validator that did not succeed, the targets whose latest check failed or ended as unknown |
| Retry the failures of one definition | the above plus `validator_id` | The failed or unknown targets of that definition |
| Retry one failed artifact | the above plus `check_ids: [<check>]` | That target, if its latest check failed or ended as unknown |
| Run one definition's checks again | `check_type: ARTIFACT`, `validator_id` | Only the targets the branch changes. All targets when the query, the definition or the transform changed (`_select_artifact_targets` in `backend/infrahub/proposed_change/tasks.py`). Failed targets the branch does not change keep their failure |
| Run all checks again | `check_type: ALL` | The full pipeline, as today |

"Failed" means a latest check conclusion of `failure` or `unknown` (`UNRESOLVED_CHECK_CONCLUSIONS` in `backend/infrahub/proposed_change/artifact_retry.py`). The backend finds these checks in the database. The cache-based retry history from phase 0 is gone (commit `fc72ca231e`).

How a request can fail:

- **Errors returned to the frontend** (`backend/infrahub/graphql/mutations/proposed_change.py`): wrong check type for the new inputs, a validator that does not belong to the proposed change, a check that does not belong to the validator, a proposed change that is not open. The frontend can show these.
- **Errors raised after `ok` is returned**, in a background task tagged with the proposed change (`tasks.py`):
  - the previous run of the definition did not complete
  - no failed check was found for the definition
  - a selected check matches no current target of the definition
  - a failed definition no longer exists

  The task fails and appears in the proposed change's **Tasks** tab (`pages/proposed-changes/proposed-change-details/tasks.tsx`), not in Checks.
- **Requests that do nothing, with no error**: a failed-only retry of a definition that has no validator or whose validator succeeded.

The Checks view can avoid most background errors by offering an action only when it can run: no failed-only retry while the definition's checks run, and none on a successful check.

## Covered: parts that exist and fit

- `Button` from `@infrahub/ui`, `ghost` and `outline` variants, sizes `xxs` to `md`: the retry actions, replacing the `Retry` div.
- `Menu`, `MenuTrigger`, `MenuItem`, `MenuSection`, `MenuSeparator` from `@infrahub/ui`: a split action ("Retry failed" plus a menu holding "Run all again") if one button per scope is too many.
- `Tooltip` from `@infrahub/ui`: why an action is unavailable ("Checks are running", "No failed checks").
- `Spinner` from `@infrahub/ui`: a running state inside a button.
- `Badge` (`shared/components/ui/badge.tsx`), `red` and `gray` variants: failure counts on a validator row and on the Checks tab.
- `Accordion` (`shared/components/display/accordion.tsx`): the validator rows. It accepts any node as `title`, so actions can sit in the title row. The title row toggles on click, so a button there needs `stopPropagation`, as the definition link already does.
- `Alert` and `toast` (`shared/components/ui/alert.tsx`, `react-toastify`): confirming that a retry started and showing errors returned by the mutation.
- `toastTaskStarted` (`entities/tasks/ui/toast-task-started.tsx`): its fallback text points to the Tasks tab when there is no task ID, which matches this mutation.
- Polling with `refetchInterval` while work runs and stopping when it ends: `entities/repository/ui/queries/get-repository-push-state.query.ts` and `get-remote-check-task.query.ts` show the pattern.
- Theme tokens for states: `text-success-strong`, `text-warning-strong`, `text-danger-strong`, `text-info` (already used by the pie charts).

## Close: parts that exist and lack something

- `PieChart` (`shared/components/display/pie-chart.tsx`): it shows proportions between validators, but not "10 failed out of 1,000 artifacts". It has a click handler but no keyboard access and no text equivalent.
- `Retry` (`shared/components/buttons/retry.tsx`): a clickable `div` with no label, no focus and no disabled state a screen reader can announce. Replace it with `Button`, do not extend it.
- `Pagination` (`shared/components/ui/pagination.tsx`): one page parameter for the whole page. #11735 adds a `urlKey`. The design should assume that change.
- `Table` from `@infrahub/ui` (added to the base by [opsmill/infrahub#11751](https://github.com/opsmill/infrahub/pull/11751)): it could list checks as rows with a status column and a per-row action, but the view uses cards today. Moving to rows is part of the later Checks redesign, so leave it out unless phase 2 shows that cards cannot hold a per-check action.
- `useGetValidatorsQuery`: it holds the right data for failure counts but has no polling, and it loads every check of every validator. For counts, a `count` of failed checks per validator is cheaper. Phase 2 must confirm that the GraphQL `checks` relationship accepts a `conclusion__value` filter.

## Missing: nothing exists

- **A running state per scope.** The view cannot tell which retry is running, because the mutation returns no task ID. Building it means polling the validator list while any validator is queued or in progress, and showing the state on the validator row.
- **A way to view a background rejection from Checks.** The failed task is in the Tasks tab only. Options: a link to the Tasks tab in the toast, a list query of the proposed change's failed tasks after a retry, or a backend change that reports these errors before returning `ok`. The backend change would be a comment on #11724.
- **A count of failed artifacts per definition**, on the validator row and in the summary. It needs a query change (a `count` of failed checks per validator) and a display, probably a `Badge`.
- **A per-check retry action on the check card.** It is one `Button` with `check_ids` and `validator_id`, shown only on a failed or unknown artifact check.

## Prototype mount (phase 2)

- **Route**: `/_proto/artifact-check-retry`, inside the app layout (sidebar and header), registered in `frontend/app/src/app/router.tsx` with a `PROTOTYPE design-jam artifact-check-retry` comment.
- **Frame**: every direction changes only the content of the Checks tab, so the history panel gets `frame` set to the content area, measured from the route's container.
- **Static parts**: `page-frame-v1.tsx` copies the proposed change header and tab bar without data, so the prototype runs without a proposed change in the database.
- **Prototype data**: `fixtures-v1.ts` holds the data. `use-simulated-checks-v1.ts` stands in for the run-check mutation and for polling. Both stay frozen once rev 1 is reviewed.
- **Nothing new for the product**: the directions use only the parts listed under Covered and Close above.
