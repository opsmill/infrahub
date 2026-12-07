# Implementation Plan: View Internal and Scheduled Background Flows in the Tasks View

**Branch**: `dp-20261201-surface-background-flows-infp-624` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md) | **Jira**: [INFP-624](https://opsmill.atlassian.net/browse/INFP-624)

**Input**: Feature specification from `dev/specs/infp-624-surface-background-flows/spec.md`

## Summary

Operators cannot view Infrahub's internal and scheduled background flows, such as the Git repository sync and the deadlock cleanup, because the task query always requires the `infrahub.app` tag, which internal deployments do not have. The plan adds three things:

- **Workflow type filter**: `InfrahubTask` gets a `workflow_type` argument that filters on the `workflow-type` tag that every deployment already has. The default filter does not change.
- **Scheduled-flow summary**: a new query, `InfrahubTaskScheduledWorkflows`, returns one item for each scheduled internal workflow in the catalogue. Each item has the schedule from its Prefect deployment, its latest due run, and its failed and cancelled counts for the last 24 hours.
- **Frontend**: a "Type" filter in the task list, which uses the data table with infinite scroll and column filters, and a "Scheduled tasks" tab at `/tasks/scheduled`. Each summary row links to the filtered run list.

Research is in [research.md](research.md). The decisions that change the design are R2 (the default list already shows 8 event-driven internal flows), R4 (schedules are read from the deployments, because two catalogue crons are random) and R5 (counts use the expected start time, because cancelled runs never start).

## Technical Context

**Language/Version**: Python 3.14 (backend), TypeScript 6 with React 19 (frontend)

**Primary Dependencies**: Prefect 3.8.6 client (flow run and deployment filters), Graphene (GraphQL), TanStack Query, gql.tada, nuqs, React Router

**Storage**: None new. Data is read from the Prefect API (flow runs, deployments). No Neo4j query.

**Testing**: pytest unit tests (`backend/tests/unit/task_manager/flow_run/`, `backend/tests/unit/graphql/queries/`), component tests against a Prefect test server (`backend/tests/component/graphql/queries/test_task.py`), Vitest browser mode next to the frontend code

**Target Platform**: Infrahub server (Linux containers) and web UI

**Project Type**: Web application (backend + frontend)

**Performance Goals**: The summary makes 22 small Prefect API calls, run concurrently (research R7). The list loads more runs as the user scrolls.

**Constraints**: The default task list must return exactly the same runs (FR-003). No change to schedules, concurrency or tagging (FR-010).

**Scale/Scope**: 7 scheduled flows today, about 6,050 scheduled runs per day. Four flows run every minute (`git_repositories_sync`, `git-read-only-repositories-check-refs`, `clean-up-deadlocks`, `merge-watcher`), `crash-zombie-flow-runs` runs every 5 minutes, and two flows run daily. Retention keeps 2 days of runs.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Notes |
|---|---|---|
| I. Schema-Driven Integrity | Pass | No Infrahub schema or graph data change. Generated files (`schema/schema.graphql`, frontend GraphQL types) are regenerated, not edited. |
| II. Branch-Safe by Default | Pass | No database query. Scheduled flows are not tied to a branch. The existing `branch` argument keeps its behavior and combines with `workflow_type`. |
| III. Type Safety & Explicit Contracts | Pass | The GraphQL contract is defined before implementation ([contracts/graphql.md](contracts/graphql.md)). New Python code is fully typed, and the frontend uses gql.tada types. |
| IV. Test Discipline | Pass | Unit tests for the filter builder, tag decoder and summary service. A component test for the new arguments and query. Vitest tests for the filter field, the tab and the summary table. Tests mirror the source paths. |
| V. Query Performance & Efficiency | Pass | No Cypher. Prefect requests are filtered on the server side, with counts cached by the existing `FlowRunCounter`. There is no N+1 pattern across runs, only one fixed group of calls per scheduled flow (7). |
| VI. Security & Input Boundaries | Pass, with one check | New arguments are typed (enum, DateTime). Read only, no mutation. Implementation must check that internal flow `parameters` contain no secrets (research R10). |
| VII. Simplicity & Maintainability | Pass | Reuses the existing tag, counter, reader and filter patterns. One new service class for the summary. No new dependency. |
| Documentation requirements | Planned | Update `docs/docs/deploy-manage/run-observe/tasks.mdx` and `dev/knowledge/backend/async-tasks.md` ("INTERNAL workflows … not visible to end users" is no longer true), and add a changelog fragment. |

**Repository rule to follow (AGENTS.md, Ask First)**: this plan changes the GraphQL schema (new enum, new arguments, new query). Daniel approved the contract in [contracts/graphql.md](contracts/graphql.md) on 2026-12-01.

**Post-design re-check**: Pass. The design adds no violation, so Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
dev/specs/infp-624-surface-background-flows/
├── spec.md
├── plan.md              # This file
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── graphql.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
backend/infrahub/
├── task_manager/flow_run/
│   ├── models.py               # FlowRunQueryCriteria: workflow_types, expected_start_after; EnrichedFlowRun.workflow_type
│   ├── filters.py              # FlowRunFilterBuilder: workflow-type tags in any_, expected start time
│   ├── tags.py                 # WorkflowTagDecoder.workflow_type
│   ├── service.py              # PrefectTaskService: pass workflow_type through
│   ├── prefect_client.py       # PrefectClientAdapter.read_deployments + protocol
│   └── scheduled.py            # NEW: ScheduledWorkflowSummaryService, window constant
├── graphql/
│   ├── types/task.py           # WorkflowType enum, workflow_type field, ScheduledWorkflow types
│   ├── queries/task.py         # new arguments; InfrahubTaskScheduledWorkflows field + resolver
│   └── schema.py               # register InfrahubTaskScheduledWorkflows
backend/tests/
├── unit/task_manager/flow_run/
│   ├── test_filters.py         # extend
│   ├── test_tags.py            # extend
│   └── test_scheduled.py       # NEW
├── unit/graphql/queries/test_task.py        # extend (argument mapping)
└── component/graphql/queries/test_task.py   # extend (real Prefect test server)

frontend/app/src/
├── app/router.tsx                                   # /tasks layout route over the index and /tasks/scheduled
├── pages/tasks/
│   ├── layout.tsx                                   # NEW: "Task Overview" title and the TasksTabs tab bar
│   ├── index.tsx                                    # the task list
│   └── scheduled.tsx                                # NEW: the scheduled flows summary
└── entities/tasks/
    ├── api/get-task-list-from-api.ts                # workflowType + expectedStartAfter variables
    ├── api/get-task-count-from-api.ts               # same variables
    ├── api/get-scheduled-workflows-from-api.ts      # NEW
    ├── domain/model/task.ts                         # workflow type constants
    ├── ui/task-list-table/task-list-fields.ts       # NEW: field schemas and filter definitions, "Type" dropdown
    ├── ui/task-list-table/get-task-list-columns.tsx # NEW: data table columns with filter menus
    ├── ui/task-items.tsx                            # data table with infinite scroll, Filter picker and filter tags
    ├── ui/queries/get-scheduled-workflows.query.ts  # NEW
    ├── ui/tasks-tabs.tsx                            # NEW: LinkTab tabs "Tasks" (with the task count) / "Scheduled tasks"
    └── ui/scheduled-workflows-table.tsx             # NEW, failures shown with getStateBadge colors

schema/schema.graphql                                # regenerated
docs/docs/deploy-manage/run-observe/tasks.mdx        # user docs
dev/knowledge/backend/async-tasks.md                 # internal docs
changelog/<issue>.added.md                           # towncrier fragment
```

**Structure Decision**: Web application layout already used by the repository: backend changes in `backend/infrahub/task_manager/flow_run/` and `backend/infrahub/graphql/`, frontend changes in the `entities/tasks` module and `pages/tasks`. The summary service sits next to the other flow-run services because it uses the same Prefect adapter and counter.

## Delivery order

1. **Backend filter**: `workflow_type` and `expected_start_after` on `InfrahubTask`, plus `workflow_type` on the task node. This delivers User Story 1 through the API and can be released alone.
2. **Backend summary**: `InfrahubTaskScheduledWorkflows`.
3. **Frontend filter**: the workflow type filter (User Story 1 in the UI).
4. **Frontend tab**: the "Scheduled tasks" tab and the drill-down link (User Story 2).
5. **Docs and changelog.**

User Story 3 (the default list is unchanged) is a regression test in steps 1 and 3, not a separate step.

## Complexity Tracking

No violations.
