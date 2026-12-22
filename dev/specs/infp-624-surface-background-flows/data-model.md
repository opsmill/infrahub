# Data Model: View Internal and Scheduled Background Flows in the Tasks View

**Feature**: [spec.md](spec.md) | **Research**: [research.md](research.md)

No graph (Neo4j) data and no Infrahub schema change. All data comes from Prefect flow runs and deployments, and from the workflow catalogue. Nothing new is stored.

## Workflow type

Existing enum `infrahub/workflows/constants.py::WorkflowType`: `INTERNAL`, `CORE`, `USER`.

- Exposed in GraphQL as a new enum `WorkflowType` (see [contracts/graphql.md](contracts/graphql.md)).
- Encoded on each deployment, and so on each run created from it, as the tag `infrahub.app/workflow-type/<value>`.

## Flow run query criteria (changed)

`infrahub/task_manager/flow_run/models.py::FlowRunQueryCriteria` gets three optional fields:

| Field | Type | Rule |
|---|---|---|
| `workflow_types` | `list[WorkflowType] \| None` | `None` or empty: current filter, with `TAG_NAMESPACE` required. Not empty: `tags.any_` = the workflow-type tag of each type, and no `TAG_NAMESPACE` (research R1, R3). |
| `expected_start_after` | `datetime \| None` | Must be timezone-aware. Maps to `expected_start_time.after_` (research R9). |
| `expected_start_before` | `datetime \| None` | Must be timezone-aware. Maps to `expected_start_time.before_`, so that the drill-down leaves out the runs Prefect plans in advance. |

## Enriched flow run (changed)

`infrahub/task_manager/flow_run/models.py::EnrichedFlowRun` gets `workflow_type: WorkflowType | None`. It is decoded from the run's tags by `WorkflowTagDecoder.workflow_type`. A run without a workflow-type tag gets `None`. A child flow run started by a flow that a worker runs gets the workflow-type tag of that run (research R12).

## Scheduled workflow summary (new)

One item for each catalogue workflow of type `INTERNAL` that has a `cron` and a matching Prefect deployment. A scheduled workflow of another type is not included (spec FR-006).

| Field | Type | Source |
|---|---|---|
| `name` | `str` | Catalogue `WorkflowDefinition.name` (equal to the deployment name) |
| `workflow_type` | `WorkflowType` | Catalogue `WorkflowDefinition.type` |
| `schedules` | `list[str]` | Cron expressions of the deployment's active schedules (research R4) |
| `paused` | `bool` | Deployment `paused` |
| `latest_run` | `ScheduledWorkflowRun \| None` | Most recent run that was due, including a late run that has not started (research R6). `None` when the flow has not run. |
| `failed_count` | `int` | Runs in state `FAILED` or `CRASHED` in the window (research R5) |
| `cancelled_count` | `int` | Runs in state `CANCELLED` in the window |
| `window_start` | `datetime` | `window_end` − 24 hours, UTC. Returned so that the drill-down uses the same window. |
| `window_end` | `datetime` | Now rounded down to the minute, UTC: the end of the window. The drill-down uses it as its end limit. |

### Scheduled workflow run

| Field | Type |
|---|---|
| `id` | `UUID` (flow run ID, used to open the existing task details page) |
| `state` | `StateType` |
| `expected_start_time` | `datetime \| None` |
| `start_time` | `datetime \| None` (empty for a run cancelled before it started) |

### Rules

- The 24-hour window is a named constant, owned by the summary module, not a literal (see `dev/guidelines/constants.md`).
- A catalogue workflow with a `cron` but no Prefect deployment is left out of the summary and logged as a warning. This happens only before the deployments are registered at startup.
- Items are sorted by name.

## State transitions

No new states. The run states are Prefect `StateType` values. For display, the summary groups them as follows:

| Group | Prefect state types |
|---|---|
| Failed | `FAILED`, `CRASHED` |
| Cancelled | `CANCELLED` |
| Other | `COMPLETED`, `RUNNING`, `CANCELLING`, `PAUSED` (and `SCHEDULED`, `PENDING`, for a late run that has not started) |
