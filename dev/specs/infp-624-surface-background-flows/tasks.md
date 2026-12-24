---
description: "Task list for viewing internal and scheduled background flows in the Tasks view"
---

# Tasks: View Internal and Scheduled Background Flows in the Tasks View

**Input**: Design documents from `dev/specs/infp-624-surface-background-flows/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/graphql.md](contracts/graphql.md), [quickstart.md](quickstart.md)

**Tests**: Included. `AGENTS.md` requires tests for new functionality, and the plan's Constitution Check (IV) lists them. Write each test task before the implementation task it covers, and confirm that it fails first.

**Organization**: Tasks are grouped by user story, so each story can be implemented and tested on its own.

**Rules that apply to every task**:
- Load `dev/guidelines/backend/python.md`, `dev/guidelines/backend/testing.md` and `dev/guidelines/code-doc-style.md` before backend work, and `frontend/app/AGENTS.md` before frontend work.
- Do not put Jira keys, spec IDs (FR-xxx, US1) or spec vocabulary in code, comments or test names.
- Do not edit generated files by hand: `schema/schema.graphql` and `frontend/app/src/shared/api/graphql/generated/`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: The user story the task belongs to (US1, US2, US3)

## Path Conventions

- Backend: `backend/infrahub/`, tests in `backend/tests/unit/` and `backend/tests/component/` (mirror the source path)
- Frontend: `frontend/app/src/`, Vitest tests next to the code as `*.test.ts(x)`

---

## Phase 1: Setup

**Purpose**: Confirm the starting point. No new project, dependency or tool is needed.

- [X] T001 Run `uv run pytest backend/tests/unit/task_manager/flow_run/ backend/tests/unit/graphql/queries/test_task.py` and `cd frontend/app && pnpm test -- src/entities/tasks` on the unchanged branch, and record that they pass, as the baseline for the regression checks in Phase 5

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The workflow type in the backend models and in GraphQL. US1 and US2 both depend on it.

**⚠️ CRITICAL**: No user story work can start until this phase is complete.

- [X] T002 [P] Add unit tests for a new method `WorkflowTagDecoder.workflow_type(flow: FlowRun) -> WorkflowType | None` in `backend/tests/unit/task_manager/flow_run/test_tags.py`: returns `WorkflowType.INTERNAL` for a run with the tag `infrahub.app/workflow-type/internal`; returns `None` for a run without a workflow-type tag (a child flow run, research R12); returns `None` for an unknown value such as `infrahub.app/workflow-type/other`
- [X] T003 Implement `WorkflowTagDecoder.workflow_type` in `backend/infrahub/task_manager/flow_run/tags.py`, building the prefix with `WorkflowTag.WORKFLOWTYPE.render(identifier="")` in the same way as `branch_name`
- [X] T004 Add `workflow_types: list[WorkflowType] | None = None` and `expected_start_after: datetime | None = None` to `FlowRunQueryCriteria`, and `workflow_type: WorkflowType | None = None` to `EnrichedFlowRun`, in `backend/infrahub/task_manager/flow_run/models.py`. `expected_start_after` "must be timezone-aware": reject a naive datetime with a Pydantic validator that raises `ValueError` (data-model.md)
- [X] T005 Add the GraphQL enum `WorkflowType` (values `INTERNAL`, `CORE`, `USER`) in `backend/infrahub/graphql/types/task.py`, built with `graphene.Enum.from_enum(WorkflowType)` like the existing `TaskState`, and export it from the module

**Checkpoint**: The decoder is tested, and the models and the enum exist. User stories can start.

---

## Phase 3: User Story 1 - Find a failed or stalled background flow (Priority: P1) 🎯 MVP

**Goal**: The operator filters the Tasks view by workflow type and finds runs of internal flows, including `git_repositories_sync` and `clean-up-deadlocks`, with their name, type, state, time and logs.

**Independent Test**: quickstart.md Scenario 2. Open `/tasks`, set the **Type** filter to "Internal", and check that runs of `git_repositories_sync` and `clean-up-deadlocks` appear with their state, update time and type. Open one and check that its logs are shown.

### Tests for User Story 1

- [X] T006 [P] [US1] Add unit tests to `TestBuildFlowRunFilter` in `backend/tests/unit/task_manager/flow_run/test_filters.py`:
  - `workflow_types=[WorkflowType.INTERNAL]` sets `tags.any_ == ["infrahub.app/workflow-type/internal"]` and leaves `tags.all_` unset (no `TAG_NAMESPACE`);
  - `workflow_types=[CORE, USER]` puts both tags in `any_`;
  - `workflow_types` combined with `branch` puts the branch tag in `all_` and the type tags in `any_`;
  - an empty list `workflow_types=[]` gives the same filter as `None` (`all_ == [TAG_NAMESPACE]`);
  - `expected_start_after` sets `expected_start_time.after_`.
- [X] T007 [P] [US1] Add a unit test to `backend/tests/unit/task_manager/flow_run/test_service.py` checking that `PrefectTaskService.query` sets `EnrichedFlowRun.workflow_type` from the run's tags
- [X] T008 [P] [US1] Add unit tests to `backend/tests/unit/graphql/queries/test_task.py` checking that `Tasks.resolve` passes `workflow_type` and `expected_start_after` into `FlowRunQueryCriteria.workflow_types` and `FlowRunQueryCriteria.expected_start_after`, and that `FlowRunConnectionSerializer._serialize_node` returns `workflow_type` (the enum value, or `None`)
- [X] T009 [P] [US1] Add component tests to `backend/tests/component/graphql/queries/test_task.py`, reusing the `flow_runs_data` and `prefect_client` fixtures and adding runs tagged `infrahub.app/workflow-type/internal` without `infrahub.app`:
  - `InfrahubTask(workflow_type: [INTERNAL])` returns the internal runs, and `count` matches `edges`;
  - `InfrahubTask(workflow_type: [INTERNAL], state: [FAILED])` returns only failed internal runs;
  - `InfrahubTask(workflow: [<name>], workflow_type: [INTERNAL], expected_start_after: <time>)` returns only runs at or after that time, including a `CANCELLED` run with no `start_time`;
  - each node has `workflow_type`.

### Implementation for User Story 1

- [X] T010 [US1] In `FlowRunFilterBuilder.build_flow_run_filter` in `backend/infrahub/task_manager/flow_run/filters.py`: when `criteria.workflow_types` is not empty, put `WorkflowTag.WORKFLOWTYPE.render(identifier=t.value)` for each type in `FlowRunFilterTags.any_`, do not add `TAG_NAMESPACE`, and keep branch, related-node and extra tags in `all_` (leave `all_` unset when empty). Keep the current behavior when it is `None` or empty. When `criteria.expected_start_after` is set, add `FlowRunFilterExpectedStartTime(after_=...)` (research R3, R9)
- [X] T011 [US1] In `PrefectTaskService.query` in `backend/infrahub/task_manager/flow_run/service.py`, set `workflow_type=self.tag_decoder.workflow_type(flow)` on each `EnrichedFlowRun`
- [X] T012 [US1] In `backend/infrahub/graphql/queries/task.py`:
  - add `workflow_type=List(WorkflowType)` and `expected_start_after=DateTime(required=False)` to the `Task` field;
  - add the matching parameters to `Tasks.resolve` and `Tasks.query`, and pass them into `FlowRunQueryCriteria`;
  - add `"workflow_type"` to the dict returned by `FlowRunConnectionSerializer._serialize_node`.
- [X] T013 [US1] Add the nullable field `workflow_type = Field(WorkflowType, required=False)` to `TaskNodeInterface` in `backend/infrahub/graphql/types/task.py`, so that every concrete task node type has it
- [X] T014 [US1] Run `uv run invoke schema.generate-graphqlschema` to regenerate `schema/schema.graphql`, then `cd frontend/app && pnpm codegen && pnpm codegen:graphql` to regenerate the frontend GraphQL types; commit the generated files
- [X] T015 [P] [US1] Add the workflow type options in `frontend/app/src/entities/tasks/domain/model/task.ts`: a `WORKFLOW_TYPES` constant (`INTERNAL`, `CORE`, `USER`) with labels "Internal", "Core", "User", next to `TASK_STATES`
- [X] T016 [US1] In `GET_TASK_LIST` in `frontend/app/src/entities/tasks/api/get-task-list-from-api.ts`, add three variables and select `workflow_type` on the node:
  - `workflowType` (`[WorkflowType!]`, sent as `workflow_type`);
  - `workflow` (`[String]`, sent as the existing `workflow` argument, which the frontend does not send today);
  - `expectedStartAfter` (`DateTime`, sent as `expected_start_after`).

  Extend `GetTaskListFromApiParams`, and add the same three variables to the count query in `frontend/app/src/entities/tasks/api/get-task-count-from-api.ts`. Update `toTaskListPage` in `frontend/app/src/entities/tasks/api/task-list.mappers.ts` and the `TaskListPage` item model in `frontend/app/src/entities/tasks/domain/model/task-list-item.ts` to carry `workflowType`
- [X] T017 [US1] Pass `workflowType`, `workflow` and `expectedStartAfter` through `getTaskList` in `frontend/app/src/entities/tasks/domain/use-cases/get-task-list.ts`, `useGetTaskList` in `frontend/app/src/entities/tasks/ui/queries/get-task-list.query.ts` and `useGetTaskCount` in `frontend/app/src/entities/tasks/ui/queries/get-task-count.query.ts`, and include them in the `tasksQueryKeys` entries in `frontend/app/src/entities/tasks/ui/queries/tasks.query-keys.ts`, so that each filter value has its own cache entry
- [X] T018 [US1] Add a "Workflow type" multi-select `DropdownField` named `workflow_type`, with the options from `WORKFLOW_TYPES`, to `TasksFilterForm` in `frontend/app/src/entities/tasks/ui/tasks-filter-form.tsx`, with no default value
- [X] T019 [US1] In `TaskItems` in `frontend/app/src/entities/tasks/ui/task-items.tsx`, read `workflow_type__value`, `workflow__value` and `expected_start_after__value` from the filters, next to the existing `branch__value` and `state__value`, and pass them to `useGetTaskList` and `useGetTaskCount`
- [X] T020 [US1] Show the workflow type of each run on the Tasks page: add a `workflow_type` entry ("Type") to the `columns` array and to each row in `TaskItems` in `frontend/app/src/entities/tasks/ui/task-items.tsx`. Do not change `tasks-table.tsx`, which only the branch tasks card uses. Also show it on the details page (`TaskItemDetails` in `frontend/app/src/entities/tasks/ui/task-item-details.tsx`). Show an empty value, not an error, when it is `null`. Check that `FAILED`, `CRASHED` and `CANCELLED` runs keep their `getStateBadge` colors
- [X] T021 [P] [US1] Add Vitest tests:
  - `frontend/app/src/entities/tasks/api/get-task-list-from-api.test.ts`: the `workflow_type`, `workflow` and `expected_start_after` variables are each sent only when set;
  - new `frontend/app/src/entities/tasks/ui/tasks-filter-form.test.tsx`: selecting "Internal" writes `workflow_type` into the filters, and clearing it removes the value.

**Checkpoint**: User Story 1 works through the API and the UI (quickstart.md Scenarios 2 and 5).

---

## Phase 4: User Story 2 - Review each scheduled flow in one summary (Priority: P1)

**Goal**: A "Scheduled tasks" tab shows one row for each scheduled flow, with its schedule, latest run, and failed and cancelled counts for the last 24 hours, and links to that flow's runs.

**Independent Test**: quickstart.md Scenarios 3 and 4. Open `/tasks/scheduled`, check one row for each scheduled flow, and select `clean-up-deadlocks` to view its runs from the last 24 hours.

**Depends on**: Phase 2, and T010 + T012 (the drill-down uses `workflow_type` and `expected_start_after`).

### Tests for User Story 2

- [X] T022 [P] [US2] Create `backend/tests/unit/task_manager/flow_run/test_scheduled.py` with unit tests for `ScheduledWorkflowSummaryService`, using fake implementations of the Prefect adapter protocol and of `FlowRunCounterProtocol`:
  - only catalogue workflows of type `INTERNAL` with `cron` set are returned, sorted by name; a `CORE` or `USER` workflow with `cron` set is left out;
  - `schedules` come from the deployment's active schedules, not from the catalogue `cron` (research R4);
  - a catalogue workflow with no deployment is left out and a warning is logged;
  - `failed_count` counts `FAILED` and `CRASHED`, and `cancelled_count` counts `CANCELLED`, both filtered on `expected_start_time` between `window_start` and now (research R5);
  - `latest_run` is `None` when no due run exists, and excludes `SCHEDULED` and `PENDING` runs (research R6);
  - `window_start` is now minus the 24-hour window constant.
- [X] T023 [US2] Add a component test to `backend/tests/component/graphql/queries/test_task.py` that creates a scheduled deployment and flow runs in the Prefect test server (one `COMPLETED`, one `FAILED`, one `CANCELLED` with no `start_time`, one run older than 24 hours), runs `InfrahubTaskScheduledWorkflows`, and checks `schedules`, `latest_run`, `failed_count == 1` and `cancelled_count == 1`

### Implementation for User Story 2

- [X] T024 [US2] Add `read_deployments(self, deployment_filter: DeploymentFilter) -> list[DeploymentResponse]` to a new protocol `DeploymentReading` and to `PrefectClientAdapter` in `backend/infrahub/task_manager/flow_run/prefect_client.py`, delegating to `PrefectClient.read_deployments`
- [X] T025 [US2] Create `backend/infrahub/task_manager/flow_run/scheduled.py` with:
  - a named constant for the 24-hour window (`timedelta(hours=24)`; see `dev/guidelines/constants.md`);
  - Pydantic models `ScheduledWorkflowRun` (`id`, `state`, `expected_start_time`, `start_time`) and `ScheduledWorkflowSummary` (`name`, `workflow_type`, `schedules`, `paused`, `latest_run`, `failed_count`, `cancelled_count`, `window_start`) exactly as in data-model.md;
  - class `ScheduledWorkflowSummaryService` with `async def summarize(self, workflows: list[WorkflowDefinition], now: datetime) -> list[ScheduledWorkflowSummary]`.

  The method keeps only the workflows with `type == WorkflowType.INTERNAL` and `cron` set. It reads their deployments with one `DeploymentFilter(name=DeploymentFilterName(any_=...))`. For each deployment, it runs one latest-run read (`limit=1`, sort `EXPECTED_START_TIME_DESC`, `expected_start_time.before_=now`, states other than `SCHEDULED` and `PENDING`) and two counts through `FlowRunCounter`, filtered on the deployment ID and on `expected_start_time` within the window. The three calls run concurrently with `asyncio.gather`. Add a `build_scheduled_workflow_summary_service(client: PrefectClient)` factory next to `build_prefect_task_service`.
- [X] T026 [US2] Add the GraphQL types `ScheduledWorkflowRun`, `ScheduledWorkflow` and `ScheduledWorkflows` (`edges`, `count`) to `backend/infrahub/graphql/types/task.py`, with the fields and nullability in contracts/graphql.md
- [X] T027 [US2] Add the field `TaskScheduledWorkflows` and its resolver to `backend/infrahub/graphql/queries/task.py`. The resolver opens `get_client(sync_client=False)`, calls `ScheduledWorkflowSummaryService.summarize(workflows=get_workflows(), now=<UTC now>)` and serializes the result. Use the description from contracts/graphql.md, and register the field as `InfrahubTaskScheduledWorkflows` next to `InfrahubTask` in `backend/infrahub/graphql/schema.py`
- [X] T028 [US2] Regenerate `schema/schema.graphql` and the frontend GraphQL types as in T014
- [X] T029 [P] [US2] Create `frontend/app/src/entities/tasks/api/get-scheduled-workflows-from-api.ts` (query `InfrahubTaskScheduledWorkflows`, all fields from contracts/graphql.md) and `frontend/app/src/entities/tasks/ui/queries/get-scheduled-workflows.query.ts` (`useGetScheduledWorkflows`, with a new key in `tasksQueryKeys`)
- [X] T030 [US2] Create `frontend/app/src/entities/tasks/ui/scheduled-workflows-table.tsx`. It shows one row for each item, with name, schedule (cron text, plus "Paused" when `paused` is true), latest run state through `getStateBadge` and its time, failed count and cancelled count. Use the words "No run yet" when `latest_run` is null, and show `0`, not an empty cell, for zero counts. Make rows with `failed_count + cancelled_count > 0` visibly different, for example with the red badge style used for `FAILED`. Each row links, through `getTasksPageUrl` in `frontend/app/src/entities/tasks/ui/routing/task-urls.ts`, to the task list. The link sets three entries in the `filters` URL parameter: `workflow` = the name, `workflow_type` = `INTERNAL`, and `expected_start_after` = `window_start`. T016–T019 already read and send these filters.

  In `TaskItems` (`frontend/app/src/entities/tasks/ui/task-items.tsx`), when `workflow__value` or `expected_start_after__value` is set, show a line above the list. The line names the flow and the start of the period, for example "Runs of clean-up-deadlocks since 1 Dec 2026, 10:00". It has a "Clear" button that removes these two filters. Without it, the operator cannot see or remove these filters, because the filter form has no field for them.
- [X] T031 [US2] Create the tabs layout `frontend/app/src/pages/tasks/layout.tsx`, with `LinkTab` tabs "Tasks" (`/tasks`) and "Scheduled tasks" (`/tasks/scheduled`), following `frontend/app/src/pages/role-management/layout.tsx`. Create `frontend/app/src/pages/tasks/scheduled.tsx`, which renders `ScheduledWorkflowsTable` in a `Content.Card`, with loading, error and empty states
- [X] T032 [US2] In `frontend/app/src/app/router.tsx`, put the `/tasks` index route and the new `scheduled` child route under the `pages/tasks/layout` layout. Keep `/tasks/:taskId` outside the layout and working as before, and check that `/tasks/scheduled` does not resolve to `:taskId`
- [X] T033 [P] [US2] Add Vitest tests in `frontend/app/src/entities/tasks/ui/scheduled-workflows-table.test.tsx`:
  - "No run yet" is shown for a null `latest_run`;
  - zero counts show `0`;
  - a row with failures has the failure style;
  - the row link contains the workflow name, the internal type and the window start;
  - in a test for `TaskItems` (`frontend/app/src/entities/tasks/ui/task-items.test.tsx`), the line above the list appears when the `workflow` and `expected_start_after` filters are set, and "Clear" removes both.

**Checkpoint**: User Stories 1 and 2 work on their own (quickstart.md Scenarios 3 and 4).

---

## Phase 5: User Story 3 - Keep the default Tasks view unchanged (Priority: P2)

**Goal**: With no filter, the Tasks view returns exactly the same runs as before, and no scheduled flow runs.

**Independent Test**: quickstart.md Scenario 1. Compare `InfrahubTask { count }` with no arguments before and after the change on the same data.

- [X] T034 [US3] Add a component test to `backend/tests/component/graphql/queries/test_task.py`. Create runs of each kind: core and user runs with `infrahub.app`; an internal run with `infrahub.app` added at run time (research R2); and a scheduled internal run without `infrahub.app`. Check that `InfrahubTask` with no arguments returns the first three and not the scheduled run, and that `count` matches
- [X] T035 [P] [US3] Keep the existing test `test_empty_criteria_only_scopes_to_namespace` in `backend/tests/unit/task_manager/flow_run/test_filters.py` unchanged, and confirm that it still passes
- [X] T036 [US3] Add a Vitest test in `frontend/app/src/entities/tasks/api/get-task-list-from-api.test.ts` checking that, with no filters, the request variables are the same as before the change (no `workflow_type` and no `expected_start_after` key). Re-run the Phase 1 baseline command and compare

**Checkpoint**: All three user stories work.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T037 [P] Check the `parameters` of every internal flow in `backend/infrahub/workflows/catalogue.py` (the models they take) for secrets such as passwords or tokens, because the task list returns `parameters` (research R10). If one contains a secret, stop and report it before release
- [X] T038 [P] Update `docs/docs/deploy-manage/run-observe/tasks.mdx`: the workflow type filter, the "Scheduled tasks" tab, the 24-hour window, and the meaning of failed and cancelled counts (use the `opsmill-product:writing-infrahub-docs` skill), then run `uv run invoke docs.lint`
- [X] T039 [P] Update `dev/knowledge/backend/async-tasks.md`:
  - *INTERNAL Workflows*: internal runs can now be viewed with the workflow type filter;
  - *Tagging System*: the default task query still requires `infrahub.app`, and `add_tags` adds it at run time (research R2);
  - child flow runs have no workflow-type tag (research R12).
- [X] T040 [P] Add the towncrier fragment `changelog/+background-flows-tasks-view.added.md` with the `creating-changelog-entries` skill. Describe the workflow type filter and the "Scheduled tasks" tab in the Tasks view
- [X] T041 Run `uv run invoke format`, `uv run invoke lint`, `cd frontend && pnpm biome:fix` and `uv run invoke docs.validate`, and fix any finding
- [ ] T042 Run quickstart.md Scenarios 1 to 5 on a local stack (`uv run invoke dev.start`), and record the result of each scenario

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: after Phase 1. Blocks all user stories.
- **US1 (Phase 3)**: after Phase 2.
- **US2 (Phase 4)**: after Phase 2. Its backend part (T022–T028) is independent of US1. Its drill-down link (T030) needs T010 and T012 from US1.
- **US3 (Phase 5)**: after T010 and T016, because it tests the default behavior of the changed filter and the changed request.
- **Polish (Phase 6)**: after the stories that are delivered.

### Within Each Story

- Tests first (T006–T009, T022–T023), confirmed failing, then implementation.
- Backend model → filter → service → GraphQL → schema regeneration → frontend API → frontend UI.
- T014 and T028 both regenerate the same files. Run T028 after T027, and commit the result once if both stories are delivered together.

### Parallel Opportunities

- Phase 2: T002 can run in parallel with T004 and T005 (different files).
- US1 tests T006–T009 run in parallel. T015 runs in parallel with backend work. T021 runs after T018 and T016.
- US2: T022 and T023 run in parallel with US1 implementation. T029 runs in parallel with T030 once T028 is done.
- Polish: T037–T040 run in parallel.

### Parallel Example: User Story 1

```text
Task: "T006 Unit tests for workflow type filter in backend/tests/unit/task_manager/flow_run/test_filters.py"
Task: "T007 Unit test for workflow_type enrichment in backend/tests/unit/task_manager/flow_run/test_service.py"
Task: "T008 Unit tests for argument mapping in backend/tests/unit/graphql/queries/test_task.py"
Task: "T009 Component tests for workflow_type in backend/tests/component/graphql/queries/test_task.py"
```

### Parallel Example: User Story 2

```text
Task: "T022 Unit tests for ScheduledWorkflowSummaryService in backend/tests/unit/task_manager/flow_run/test_scheduled.py"
Task: "T023 Component test for InfrahubTaskScheduledWorkflows in backend/tests/component/graphql/queries/test_task.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1 and Phase 2.
2. Phase 3 (US1). Operators can then find the runs of any internal flow, including a stalled `clean-up-deadlocks`, from the Tasks view.
3. Run T034–T036 (US3) with it, so that the MVP proves the default list is unchanged.
4. Stop and validate with quickstart.md Scenarios 1, 2 and 5.

### Incremental Delivery

1. Backend filter (T002–T014) can be released alone. It gives API access (plan.md *Delivery order*, step 1).
2. Frontend filter (T015–T021) completes US1 in the UI.
3. US2 backend (T022–T028), then US2 frontend (T029–T033).
4. Polish (T037–T042) before the pull request.

---

## Notes

### Implementation differences from this plan

- T008: `Tasks.resolve` needs a GraphQL context, so the argument mapping is covered by the component tests in T009, not by a unit test. The unit test covers the serializer only.
- T029 to T031: the drill-down link also sets an end limit, the summary's `window_end`, through the new `InfrahubTask` argument `expected_start_before`. Without it, the runs that Prefect plans in advance filled the first pages.
- T015 to T018, T021, T030 and T033: the task list uses `DataTable` with infinite scroll (`frontend/app/src/entities/tasks/ui/task-items.tsx`), like the object list. The filter form and `TaskRunScopeTags` are removed. `FilterPicker`, the column header menus and `ActiveFilterTags` set the filters, from the field schemas and filter definitions in `frontend/app/src/entities/tasks/ui/task-list-table/task-list-fields.ts`. "Type" is a dropdown filter; the GraphQL argument still accepts a list. Every drill-down filter has a tag that opens an edit form, and the type no longer drops the flow and period limits. The URL keeps the filter names, so existing links still work: `expected_start__after` and `expected_start__before` for the period, `node__value` for the object tasks link.
- T031/T032: `pages/tasks/layout.tsx` renders the card, the "Task Overview" title and `TasksTabs` (`frontend/app/src/entities/tasks/ui/tasks-tabs.tsx`) once for both tabs, like the object details view. The "Tasks" tab shows the task count, counted with the list filters. `scheduled.tsx` renders only the summary, inside the layout's card.
- T030: the summary row links through a new helper `getScheduledWorkflowRunsUrl`, because `getTasksPageUrl` always adds a branch filter, and internal runs have no branch.
- T042: not run. It needs a local stack and a manual check.
- After the review of opsmill/infrahub#11823: `latest_run` no longer leaves out `SCHEDULED` and `PENDING` runs, so a late run that has not started shows as the latest run (research R6). The window ends on the minute. `expected_start_after` and `expected_start_before` without a timezone return a validation error. The two Expected start tags show the start and the end of the period. Invalid workflow type or period values in the URL are left out of the request. A child flow run gets the workflow-type tag of the run that the worker runs, through the Prefect `tags()` context (research R12). `latest_run.state` is nullable, because Prefect can return a run without a state. The latest run state links to the details page of that run, which shows its logs.
- After the frontend reviews of opsmill/infrahub#11823:
  - T029: the frontend query reads only the fields that the table uses, so it leaves out `count` and `workflow_type`. `frontend/app/src/entities/tasks/api/scheduled-workflows.mappers.ts` converts the response to `ScheduledWorkflow`.
  - T030/T031: `getSummaryWindowHours` in `frontend/app/src/entities/tasks/domain/rules/get-summary-window-hours.ts` gives the window length. The page passes it to the table, which names it in the "Failed" and "Cancelled" headers.
  - T031: the page shows the error only when no data is loaded. After a failed refresh, it keeps the rows and shows `RetryNotice`, which moved from the resource manager to `frontend/app/src/shared/components/errors/retry-notice.tsx`. The empty state says to restart the API server, because the API server creates the deployments when it starts. The error state uses `LoadFailedScreen` (`frontend/app/src/shared/components/errors/load-failed-screen.tsx`), shared with `PagedTableCard`. The tab has no description of its own; the "Failed" and "Cancelled" headers name the window. The tests build their data with the factories in `frontend/app/tests/fake/scheduled-workflow.ts`.

- [P] tasks touch different files and do not depend on an unfinished task.
- Commit after each task or logical group.
- T009, T023 and T034 all add tests to `backend/tests/component/graphql/queries/test_task.py`. Do them in sequence if one person works on them, or merge them carefully.
