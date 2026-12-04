# Manual checks: INFP-624

- **Branch**: `dp-20261201-surface-background-flows-infp-624`
- **Base**: `stable`
- **Head**: `d5e777b6cd`
- **Source**: [quickstart.md](quickstart.md), Scenarios 1 to 5 (task T042)
- **Started**: 2026-12-01

## Checks

| # | Check | Source | Outcome |
|---|---|---|---|
| 1 | The default task list is unchanged | Scenario 1, User Story 3 | pass |
| 2 | The "Workflow type" filter | Scenario 2, User Story 1 | bug (step 3: internal run details not found) |
| 3 | The "Scheduled flows" tab and the drill-down list | Scenario 3, User Story 2 | bug, minor (page not reset after "Clear") |
| 4 | Failed and cancelled runs are visible | Scenario 4 (changed, see evidence) | bug (filter form drops the drill-down limits) |
| 5 | The GraphQL contract | Scenario 5 | pass |
| 6 | Automated tests for the parts that cannot be viewed | Docs, knowledge doc, changelog | pass |

## Decisions

Decided by Daniel on 2026-12-01: "fix in this session all those things that can be fixed".

| # | Finding | Decision | State |
|---|---|---|---|
| B1 | Check 2: internal run details not found | Fix now | Fixed: a query by id no longer requires the `infrahub.app` tag (`filters.py`); unit and component tests, the component test fails without the fix |
| B2 | Check 3: "Clear" keeps the old page | Fix now | Fixed: `use-clear-task-run-scope.ts` resets the page; test fails without the fix |
| B3 | Check 4: "Apply filters" drops the drill-down limits | Fix now | Fixed: `task-filters.tsx` keeps `RUN_SCOPE_FILTERS`; test fails without the fix |
| Q1 | The first pages of an internal list show future `Scheduled` runs | Follow-up task (needs a product decision) | Open |
| Q2 | quickstart Scenario 4 used a flow without a concurrency limit | Not a bug: fix the docs | Fixed in `quickstart.md` and `research.md` R5 |
| O1 | `InfrahubTask(limit: 300)` fails with a server error | Fixed in this branch (not caused by it) | Fixed: `limit` above 200 returns "limit cannot be greater than 200"; changelog `+task-list-limit-error.fixed.md` |
| O2 | "Task Overview" badge ignores the filters | Fixed in this branch (not caused by it) | Fixed: the badge counts with the list filters (`use-task-list-filters.ts`); changelog `+task-overview-count-filters.fixed.md` |

PR review findings fixed later (opsmill/infrahub#11823, 2026-12-01):

| # | Finding | State |
|---|---|---|
| R1 | The drill-down list opened on future `Scheduled` runs (part of Q1) | Fixed: the summary returns `window_end` and the link sets `expected_start_before`, so the list covers the same period as the counts. The plain "Internal" list still shows future runs first, so Q1 stays open for that list. |
| R2 | Applying a type other than Internal kept the drill-down limits and emptied the list | Fixed: `task-filters.tsx` keeps the limits only while the type is Internal; test fails without the fix |

Automated checks after the fixes: backend 134 unit and 24 component tests pass; ruff, ty and mypy clean; biome clean on the changed files; knip clean; betterer 167 issues, unchanged; frontend 91 of 92 tests pass, the failure is the flaky `branch-tasks-card.test.tsx` that also fails without this branch's frontend changes.

## Recheck after the fixes

Stack rebuilt (`uv run invoke dev.build`) and restarted (`uv run invoke dev.start --wait`) with the fixes, data kept.

- API (agent): `InfrahubTask(ids: ["01a231f5-…"])` returns the `crash-zombie-flow-runs` run; `InfrahubTask(limit: 300)` returns "limit cannot be greater than 200" with HTTP code 422. B1 and O1 fixed.
- Step 1 (Daniel, screenshot): `/tasks/01a231f5-34dc-7009-a3a4-918111d3461b` shows "Crash zombie flow runs", `COMPLETED`, type "Internal", 3 logs. B1 fixed.
- Step 2 (Daniel, screenshots): the `git_repositories_sync` drill-down shows badge 151 and "151 results"; after "Apply filters" with state "Cancelled", the notice stays, "Filters: 4", 3 cancelled runs, badge 3. B3 and O2 fixed.
- Step 3 (Daniel): from page 2 of the drill-down, "Clear" removes the notice and opens page 1. B2 fixed.

## Evidence

### Environment

- Dev stack built from `d5e777b6cd` (`uv run invoke dev.build`, `uv run invoke dev.start --wait`), project `speckitspecifyinfp624585d6d`, image `registry.opsmill.io/opsmill/infrahub:local`.
- The QA stack `infrahub-qa` was stopped first, because it held port 8000.

### Check 1: pass

- The default list was empty on the new stack, so Daniel created the branch `manual-check`.
- API: `InfrahubTask` with no filter returned 2 runs, both `create-branch` with `workflow_type: CORE`. No scheduled flow appeared, while 5 scheduled flows had completed runs.
- UI (Daniel): the list showed the two "Create branch" tasks with the type "Core", no scheduled flow, and the "Tasks" and "Scheduled flows" tabs.

### Check 2: bug

- Step 4 (Daniel, screenshot): after the workflow type was cleared, the list shows the two "Create branch" tasks with the type "Core" and no internal run ("Filters: 1" remained, the state filter).
- Open question for the decision panel: with only "Internal" selected, the first page shows future `Scheduled` runs that have not started.

- API: `InfrahubTask(workflow_type: [INTERNAL])` returned 301 runs. The first 200 were all in the state `Scheduled`, because Prefect creates future runs in advance and they sort first.
- Step 2 (Daniel, screenshot): with "Workflow type" = Internal and state = Completed, the list shows 55 results, all `COMPLETED`, all with the type "Internal" (`git_repositories_sync`, `git-read-only-repositories-check-refs`, `merge-watcher`, `clean-up-deadlocks`, `crash-zombie-flow-runs`).
- **Bug at step 3.** Opening an internal run shows "Task with ID 01a231f5-34dc-7009-a3a4-918111d3461b not found."
  - Expected: the task details page shows the run and its logs (quickstart Scenario 2, step 4).
  - API evidence: `InfrahubTask(ids: ["01a231f5-..."])` returns `count: 0`; the same query with `workflow_type: [INTERNAL]` returns the run (`crash-zombie-flow-runs`, `COMPLETED`).
  - Cause found in the code: a query by `ids` still requires the `infrahub.app` tag when no workflow type is given, and the details query in `get-task-details-from-api.ts` passes no workflow type.

### Check 3: bug, minor

- Step 1 (Daniel, screenshot): the "Scheduled flows" tab shows 7 rows with their cron schedules. The 5 frequent flows show a recent `COMPLETED` run; `anonymous_telemetry_send` and `webhook-configure` show "No run yet". All counts are 0.
- Step 2 (Daniel, screenshots and URL): selecting `clean-up-deadlocks` opens the Tasks tab with "Filters: 3" and the notice "Runs of clean-up-deadlocks since 1 day ago · Clear". The list has 94 to 100 runs, all `clean-up-deadlocks` and "Internal"; future `Scheduled` runs come first. A first screenshot showed page 10 highlighted with "Showing 1 to 10"; after a reload, "Next" set `"offset":10` in the URL and the page showed "Showing 11 to 20 of 100", so pagination works.
- Step 3 (Daniel, screenshot): "Clear" removes the notice; "Filters: 1" (Internal) remains and the list shows 444 runs of all internal flows.
- **Minor bug.** After "Clear", the list stays on page 2 (`"offset":10`), because the new clear action in `task-items.tsx` removes the two filters but does not reset the page. Expected: the first page of the new list.

### Check 4: bug

- **Scenario changed.** quickstart Scenario 4 makes `clean-up-deadlocks` hang, but that flow has no concurrency limit in the catalogue, so a hang creates overlapping runs, not cancelled ones. Only `git_repositories_sync`, `git-read-only-repositories-check-refs` and `merge-watcher` use `concurrency_limit=1` with `CANCEL_NEW`. The quickstart must be corrected.
- Instead, a script run in the server container created 4 runs of `git_repositories_sync` through the Prefect client, with a planned start 10 to 40 minutes ago, then forced their state: 3 `Cancelled` (`e680b973-…`, `95cefd64-…`, `6ceed724-…`) and 1 `Failed` (`801781b8-…`), tag `manual-check`. None started.
- Step 2: API and UI (Daniel) show `git_repositories_sync` with Failed 1 and Cancelled 3; its latest run stays `COMPLETED`; other rows show 0.
- Step 3 (Daniel, screenshot): after the drill-down and the state filter "Cancelled", the list shows the 3 cancelled runs, "Internal", never started.
- **Bug.** Applying the filter form ("Apply filters") removes the notice and leaves "Filters: 2". `handleSubmit` in `task-filters.tsx` replaces all filters with the form fields, and the flow name and `expected_start_after` are not form fields. Expected: the drill-down limits stay when another filter is added.

### Check 5: pass

- Step 1 (Daniel, sandbox output): `InfrahubTaskScheduledWorkflows` returns `count: 7`, all `INTERNAL`, `paused: false`, the same `window_start` `2026-11-30T15:23:08.291982+00:00`, and `git_repositories_sync` with failed 1 and cancelled 3.
- Step 2 (Daniel, sandbox output): the contract query with `$name = clean-up-deadlocks` and `$since` = that `window_start` returns `count: 130`; all 10 nodes are `clean-up-deadlocks`, `INTERNAL`, `SCHEDULED`, `start_time: null`; no `errors`.

### Check 6: pass

- `uv run invoke docs.validate` (Daniel): all reference docs generated without error; `git status` showed no changed doc.
- `uv run pytest backend/tests/unit/task_manager/flow_run/ backend/tests/unit/graphql/queries/test_task.py -q` (Daniel): 127 passed in 1.40s.

### Observed, not caused by this change

- `InfrahubTask(limit: 300)` fails with a server error, because Prefect accepts at most 200 runs per request ("Invalid limit: must be less than or equal to 200"). This branch did not change how the limit reaches Prefect.
- The "Task Overview" badge shows 2 while the filtered list shows 55 results. The badge calls `useGetTaskCount()` with no filter in `pages/tasks/index.tsx`, and this branch did not change that call (it only added the tabs), so on `stable` the badge also ignores the filters. The new workflow type filter makes the gap larger and easier to notice.
