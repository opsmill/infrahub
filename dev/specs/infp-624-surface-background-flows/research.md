# Research: View Internal and Scheduled Background Flows in the Tasks View

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Jira**: [INFP-624](https://opsmill.atlassian.net/browse/INFP-624)

All facts below were read from the code on branch `dp-20261201-surface-background-flows-infp-624` (base `stable` at `088aeaf0c2`), Prefect 3.8.6.

## R1. Why internal flow runs are hidden today

**Finding**: `infrahub/task_manager/flow_run/filters.py::FlowRunFilterBuilder.build_flow_run_filter` always starts the tag filter with `TAG_NAMESPACE` (`infrahub.app`) and requires all tags (`FlowRunFilterTags(all_=...)`). `infrahub/workflows/models.py::WorkflowDefinition.get_tags` adds `TAG_NAMESPACE` to the deployment only when the type is not `INTERNAL`. Every deployment, internal included, gets `infrahub.app/workflow-type/<type>` (`WorkflowTag.WORKFLOWTYPE`). A run created from a deployment keeps the deployment's tags for its whole life (`dev/knowledge/backend/async-tasks.md`, *Tagging System*).

**Decision**: Filter by the existing workflow-type tag when a workflow type is requested. Keep the current filter unchanged when no type is requested.

**Rationale**: The workflow-type tag exists on every deployment, so no tagging change and no data migration is needed. Flows added later, including the ones that `infrahub-enterprise` injects through `infrahub/workflows/catalogue.py::build_workflows_definitions`, are covered without a list of names (FR-008).

**Alternatives considered**:
- Add `TAG_NAMESPACE` to internal deployments. Rejected: every internal run, including about 6,050 scheduled runs per day (plan.md, Scale/Scope), would appear in the default list (breaks FR-003).
- Filter by a list of flow names. Rejected: FR-008 forbids a fixed list, and enterprise flows would be missed.

## R2. Some internal runs already appear in the default list

**Finding**: `infrahub/workflows/utils.py::add_tags` adds `TAG_NAMESPACE` by default (`namespace=True`). Eight internal flows call it while they run, so their runs carry `infrahub.app` and already appear in the default Tasks list: `action-run-generator`, `action-run-generator-group-event`, `generator-definition-run`, `diff-refresh-all`, `proposed-changed-refresh-artifacts`, `proposed-changed-run-generator`, `proposed-changed-repository-checks` and `artifacts-generation-validation`. Two internal flows pass `namespace=False`. No scheduled flow calls `add_tags`.

**Decision**: Keep the default list exactly as it is. The spec was corrected so that FR-003, User Story 3 and SC-003 say "no runs of scheduled flows" instead of "no internal flow runs" (recorded in the spec's Clarifications).

**Rationale**: The proposed-change and generator runs are useful to users, and removing them would be a regression that the ticket did not ask for. The ticket's goal ("internal hidden by default") is about the high-volume scheduled flows, and those stay hidden.

**Alternatives considered**: Exclude every internal run from the default list. Rejected for the reason above, and because Prefect's tag filter has no "not" operator, so it would need a second query or client-side filtering.

## R3. How to combine the workflow-type filter with the other tag filters

**Finding**: In Prefect 3.8.6, `FlowRunFilterTags` has `all_`, `any_`, `is_null_` and `operator` (default `and_`). `all_` and `any_` can be set together.

**Decision**: When workflow types are requested, set `any_` to the workflow-type tags of the requested types and `all_` to the other required tags (branch, related node, extra tags). Do not add `TAG_NAMESPACE`. When `all_` would be empty, leave it unset.

**Rationale**: One request to Prefect, with no client-side filtering, and pagination and counts stay correct.

**Alternatives considered**: Allow a single type only. Rejected: the filter form uses multi-select dropdowns, and "core + user" is a natural combination.

## R4. Where the schedule of each flow comes from

**Finding**: In `infrahub/workflows/catalogue.py`, two crons are random at import time (`ANONYMOUS_TELEMETRY_SEND` and `WEBHOOK_CONFIGURE` use `random.randint(0, 59)`). Each process that imports the catalogue computes a different minute. The value that Prefect actually uses is the one stored on the deployment when it was registered (`WorkflowDefinition.to_deployment`, `schedules`). `PrefectClient.read_deployments` accepts a `DeploymentFilter` with `name`, and `DeploymentResponse` has `name`, `paused`, `schedules` and `tags`.

**Decision**: Use the catalogue (`get_workflows()`) only to choose which flows to summarize: type `INTERNAL` and `cron` set. Read the schedule, the paused flag and the deployment ID from Prefect deployments, filtered by those names.

**Rationale**: The schedule shown must be the one that runs. The catalogue value would be wrong for two flows.

**Alternatives considered**: Read all deployments that have a schedule. Rejected: it would also show deployments that are not part of Infrahub's catalogue, for example ones created by hand in Prefect.

## R5. How to count failures and cancellations in the last 24 hours

**Finding**: `git_repositories_sync`, `git-read-only-repositories-check-refs` and `merge-watcher` use `concurrency_limit=1` with the `CANCEL_NEW` strategy. `clean-up-deadlocks` has no concurrency limit, so a hanging run of it lets later runs start and overlap instead of cancelling them. A run that is cancelled this way never starts, so its `start_time` is empty. The existing counter (`infrahub/task_manager/flow_run/count.py::FlowRunCounter`) counts with a flow-run filter body and caches large counts for one minute.

**Decision**: Select the window with `expected_start_time` (`after_` = now − 24 hours, `before_` = now), not `start_time`. Count two groups for each scheduled deployment:
- failed: state types `FAILED` and `CRASHED`;
- cancelled: state type `CANCELLED`.

Reuse `FlowRunCounter` for both counts.

**Rationale**: Counting by `start_time` would miss exactly the runs that show a stalled flow (spec edge case on cancelled runs).

**Alternatives considered**: Read the runs and count in Python. Rejected: up to 1,440 runs per flow per day.

## R6. How to find the latest run of each scheduled flow

**Finding**: `FlowRunReader.read_flow_runs` sorts by `START_TIME_DESC`. A deployment has up to 100 future runs in state `SCHEDULED`.

**Decision**: For each scheduled deployment, read one run with `expected_start_time.before_` = the end of the window, sorted by `EXPECTED_START_TIME_DESC`, with no state filter. This returns the most recent run that was due, including a cancelled run that never started and a late run that is still `SCHEDULED` or `PENDING`. The end of the window is the time of the summary, rounded down to the minute, so that every request in one minute builds the same count filters and shares their cache entries.

**Rationale**: Sorting by start time would hide a `CANCEL_NEW` run. The `before_` limit already leaves out the future runs. A late run that has not started is the sign of a stalled flow, so it must stay eligible (changed after the review of opsmill/infrahub#11823).

## R7. Request count and performance of the summary

**Finding**: The catalogue has 7 scheduled flows today. The summary needs, for each flow, one latest-run read and two counts, plus one deployment read in total.

**Decision**: Run the per-flow reads concurrently (`asyncio.gather`). Total: 1 + 7 × 3 = 22 Prefect API calls for one summary request.

**Rationale**: The calls are small and indexed by deployment. Retention keeps 2 days of runs by default (`infrahub/task_manager/flow_run/retention.py`), so a 24-hour window stays well inside it.

**Risk**: When a large number of runs exist, as in the 283,329-event incident, counts can be slow. `FlowRunCounter` already caches counts above `workflow.flow_run_count_cache_threshold`.

## R8. How the list shows the workflow type of a run

**Finding**: The task node type (`infrahub/graphql/types/task.py::TaskNodeInterface`) has no workflow-type field. `infrahub/task_manager/flow_run/tags.py::WorkflowTagDecoder` decodes the branch and node tags.

**Decision**: Add `WorkflowTagDecoder.workflow_type`, store the result on `EnrichedFlowRun`, and expose it as a nullable `workflow_type` field on `TaskNodeInterface` (FR-004).

## R9. Run list for one scheduled flow (summary drill-down)

**Finding**: `InfrahubTask` already accepts `workflow: [String]` (flow names). It has no time filter.

**Decision**: Add an optional `expected_start_after: DateTime` argument to `InfrahubTask`, mapped to `expected_start_time.after_`. The drill-down calls `InfrahubTask(workflow: [<name>], workflow_type: [INTERNAL], expected_start_after: <now − 24h>)`.

**Rationale**: FR-007 limits the drill-down to the last 24 hours. Using `expected_start_time` includes runs that were cancelled before they started (R5).

## R10. Access control

**Finding**: No GraphQL permission checker in `infrahub/graphql/auth/query_permission_checker/` refers to `InfrahubTask`. The task query follows the general rules for read queries.

**Decision**: The new arguments and the new query follow the same rules (FR-011). No checker is added.

**Risk to check during implementation**: The list returns each run's `parameters`. Check that the parameters of the internal flows contain no secrets before they become visible in the UI. Scheduled flows take no parameters. Event-driven internal flows take models such as `RequestProposedChangePipeline`.

## R11. Frontend structure

**Finding** (paths relative to `frontend/app/src/`):
- `/tasks` is defined in `app/router.tsx` and loads `pages/tasks/index.tsx`. `/tasks/:taskId` loads `pages/tasks/task-details.tsx`. Logs appear on the details page (`entities/tasks/ui/logs.tsx`).
- The list query is `GET_TASK_LIST` in `entities/tasks/api/get-task-list-from-api.ts`. The call chain is `domain/use-cases/get-task-list.ts`, then `ui/queries/get-task-list.query.ts` (`useGetTaskList`). Counts use `get-task-count-from-api.ts` and `get-task-count.query.ts`.
- Filters are in `ui/tasks-filter-form.tsx` (`TasksFilterForm`, `DropdownField` for branch and state). Their state is stored in the `filters` URL parameter through `useFilters`. `ui/task-items.tsx` reads them as `<field>__value`.
- The Tasks page has no tabs. Other pages use route-based tabs with `LinkTab` (`shared/components/ui/link.tsx`), for example `pages/role-management/layout`.
- State badges come from `getStateBadge` in `ui/task-item-details.tsx`.
- No tests cover `pages/tasks`, `TaskItems` or `TasksFilterForm`. Vitest browser-mode tests sit next to the code.

**Decision**:
- Add a **Type** filter to the task list. The first plan added a multi-select to `TasksFilterForm`. The task list now uses the data table instead, with the **Filter** button, the column menus and filter tags, and `TasksFilterForm` is removed.
- Add route-based tabs to `/tasks`: "Tasks" (index, unchanged) and "Scheduled tasks" (`/tasks/scheduled`). React Router ranks the static segment `scheduled` before the dynamic `:taskId`, and task IDs are UUIDs, so the two do not collide.
- The summary rows link to `/tasks?filters=...` with the workflow name, the internal type and the 24-hour window. Logs open through the existing task details page.

## R12. Known limit: child flows of a scheduled flow

**Finding**: `git_repositories_sync` calls the flow `sync-git-repo-with-origin` from inside its run. A child flow run started this way has no deployment, so it has no workflow-type tag.

**Decision**: Out of scope. The summary and the drill-down show the parent run only. `git_repositories_sync` catches the error of each repository and completes, so a failed child run does not change the parent's state or the failed count. The child flow calls `add_tags` when its sync fails, so the failed child run appears in the default task list. Record this in `dev/knowledge/backend/async-tasks.md` and in the Tasks documentation.

**Update after the review of opsmill/infrahub#11823**: The worker runs each flow run inside a Prefect `tags()` context that holds the workflow-type tag of that run, and Prefect adds these tags to every child flow run it creates. A failed child run of `git_repositories_sync` is therefore listed under the Internal workflow type too. It is still not counted in the summary. A child flow started outside a worker gets no workflow-type tag.
