# Asynchronous Tasks System

> Part of: `dev/knowledge/backend/` | Related: [ADR-0003](../../adr/0003-asynchronous-tasks.md), [Creating Workflows Guide](../../guides/backend/creating-async-tasks.md), [Task Manager Retention](task-manager-retention.md)

Infrahub uses Prefect as its asynchronous task orchestration framework for workflow execution, scheduling, and observability.

## Architecture Overview

```text
Application Code
       │
       ▼
WorkflowDefinition (catalogue.py)
       │
       ▼
Workflow Adapter
       ├──► WorkflowWorkerExecution ──► Prefect Server ──► Workers
       │                                      │
       │                                      └──► Prefect UI/API
       │
       └──► WorkflowLocalExecution (tests)
```

## Workflow Types

| Type | Constant | Purpose | Examples |
|------|----------|---------|----------|
| CORE | `WorkflowType.CORE` | Infrastructure operations | Branch merge, schema migration |
| USER | `WorkflowType.USER` | User-defined workflows | Transforms, generators |
| INTERNAL | `WorkflowType.INTERNAL` | System maintenance | Telemetry, cleanup, git sync |

### CORE Workflows

Core workflows handle trusted infrastructure operations that are part of Infrahub itself. They have full access to internal services and the registry. These workflows are visible in the Infrahub UI and can be triggered via API.

### USER Workflows

User workflows execute untrusted code provided by users (transforms, generators, checks). They are designed with isolation in mind:

- Should not have access to internal registry or privileged services
- Future goal: Execute in a separate, sandboxed system
- Focus on running user-provided code safely

These workflows are visible to end users in the Infrahub UI.

### INTERNAL Workflows

Internal workflows handle system maintenance tasks that users should not interact with directly:

- Hidden from the default task list, which requires the `infrahub.app` namespace tag that internal deployments do not carry
- Listed by `InfrahubTask(workflow_type: [INTERNAL])`, which filters on the `workflow-type` tag instead of the namespace tag, and shown in the UI through the task list's workflow type filter
- Summarized, when they have a `cron`, by `InfrahubTaskScheduledWorkflows` (`infrahub/task_manager/flow_run/scheduled.py`): one item per scheduled internal workflow with the schedule read from its Prefect deployment, the latest due run, and its failed and cancelled counts over the last 24 hours
- Used for background operations (telemetry, cleanup, scheduled sync)
- Have full access to internal services

The summary reads the schedule from the deployment, not from the catalogue, because some catalogue crons pick a random minute at import time, so each process computes a different value than the one registered. It selects runs by expected start time, not start time, because a run that a `CANCEL_NEW` concurrency limit cancels never starts, and those cancelled runs are the sign of a stalled flow.

## Core Components

### WorkflowDefinition

Declarative configuration for a workflow registered in the catalogue:

```python
WorkflowDefinition(
    name="branch-merge",
    type=WorkflowType.CORE,
    module="infrahub.core.branch.tasks",
    function="merge_branch",
    tags=[WorkflowTag.DATABASE_CHANGE],
    cron=None,  # Optional: "* * * * *" for scheduled
    concurrency_limit=1,  # Optional
    concurrency_limit_strategy=ConcurrencyLimitStrategy.CANCEL_NEW,
)
```

### Flow Functions

Async functions decorated with `@flow`. A flow function is a **composition root, not the home of business logic**: it resolves the singleton services (`get_database()`, `get_workflow()`, …), builds a component with those dependencies injected, and delegates to it. Keep the flow body thin — the logic lives in the component, where it is testable without a running worker (see `dev/guidelines/backend/component-design.md`).

```python
@flow(name="branch-merge", flow_run_name="Merge branch {branch}")
async def merge_branch(branch: str, context: InfrahubContext) -> None:
    database = await get_database()
    async with database.start_session() as db:
        merger = BranchMerger(db=db, diff_coordinator=..., ...)  # collaborators injected here
        await merger.merge()
```

Singleton getters belong at this entry point only — do not call `get_database()`/`get_workflow()` inside helper functions or component internals; pass the resolved services down as constructor arguments. The `db` a flow passes to a component comes from `start_session()` or `start_transaction()`, as above, because `get_database()` returns the object every flow run in the worker shares; a component that holds that object instead opens a session for each unit of work (see [Database Sessions in Application Code](database-sessions.md)).

### Task Functions

Discrete work units decorated with `@task` for granular tracking:

```python
@task(name="validate-schema")
async def validate_schema(db: InfrahubDatabase, branch: Branch) -> bool:
    # ... implementation
```

### Result storage

Set `persist_result=True` on every flow awaited through `execute_workflow`, and on no other flow:
`execute_workflow` raises `ValueError` for a flow that does not set it, since its caller reads the
result from another process. The task worker sets the `redis-database/infrahub-storage` block, a
prefect-redis `RedisDatabase` saved by `setup_blocks()` in `workflows/initialization.py`, as the
default result storage, and turns persistence off for every flow run it starts whose flow leaves
`persist_result` unset. A flow that sets `persist_result=True` has its return value pickled and
written to Redis, whether it was awaited or only submitted. A task or a flow called inside another
flow takes the persistence of that flow when it leaves `persist_result` unset. Prefect never deletes
a persisted result, so the block is saved with `key_ttl` set to `TASK_RESULT_TTL_SECONDS` and every
key expires on its own. A result is read at most once: by `execute_workflow` in the caller that
waited for the run, and never for a run started with `submit_workflow`. For a flow that returns a
large object tree, follow [Prefect payloads](../../guidelines/backend/prefect-payloads.md).

### InfrahubBatch is concurrent, not ordered

The SDK's `InfrahubBatch` runs everything added to it concurrently when executed — grouping tasks
into one batch (or into a "phase" of batches) is not a serialization mechanism. When tasks must not
overlap (e.g. writes touching overlapping vertices whose idempotency guards only protect
*sequential* reruns), cap the batch's max concurrent execution to 1 or run the items in a plain
loop.

### What crosses a flow or task boundary

Prefect processes every value that enters a task or leaves a flow, before the task body starts or
after the flow body returns. None of that work appears in Infrahub logs.

- A flow's return value is walked recursively to find futures, one Python call per list, dict, set,
  dataclass, or Pydantic model it contains. When the flow persists its result, the value is then
  pickled and written to the Redis result storage block, and the Prefect API stores a result
  artifact with each of its completed states. The task worker has to turn persistence off for the
  flows that leave it unset, because Prefect persists by default whenever a default result storage
  block is configured, which the worker needs for the flows that persist (see [Result
  storage](#result-storage)). On a large branch diff the walk alone filled most of the gap between
  the flow's last log line and its completion, and when every flow persisted its result, every run
  stored a copy of the whole diff that never expired.
- Task arguments are walked twice before the task starts: once to collect upstream dependencies,
  once to resolve futures. The default cache policy also hashes every argument to compute a cache
  key, which is why every Infrahub task sets `cache_policy=NONE`. Wrapping a multi-megabyte GraphQL
  response in `quote()` removed a per-call cost that grew with the response.
- Parameters of a subflow called in-process are walked, re-validated against their annotations,
  then JSON-encoded and stored with the flow run in the Prefect database. `quote()` does not prevent
  this, and an object the encoder cannot handle becomes a placeholder string only after the encoder
  has tried. A schema branch passed this way is encoded in full on every call.
- `quote()` stops the walks. It does not stop result persistence or parameter encoding.

Three symptoms point at a payload problem. A gap in the worker log between a flow's last line and
Prefect's `Finished in state Completed()` with no database activity is the return walk and its
persistence. A task that runs noticeably longer than its body, measured from the `Running` state, is
paying for the argument walk. Result keys in the cache Redis database are 32-character hex strings
whose value starts with `{"metadata":{"storage_key":`, and a large one names the flow that should
stop persisting. The rules for each boundary are in
[Prefect Flow and Task Payloads](../../guidelines/backend/prefect-payloads.md).

## Naming Conventions

### Workflow and Task Names

Names must use **lowercase with dashes** (not underscores):

- Good: `branch-merge`, `schema-validate`, `artifact-generate`
- Bad: `branch_merge`, `BranchMerge`, `branchMerge`

All flows and tasks must have an explicit `name` parameter in their decorator.

**Reference workflow names via the catalogue, never as re-typed string literals.** When code outside the flow needs a workflow's name — dispatching it, filtering its flow runs, labelling metrics — import the `WorkflowDefinition` from `backend/infrahub/workflows/catalogue.py` and use it (e.g. pass `workflow=WEBHOOK_PROCESS`, or read `WEBHOOK_PROCESS.name`). A duplicated literal drifts silently when the flow is renamed.

### Flow Run Names

The `flow_run_name` is visible to users in the Infrahub UI and should be:

- **Clear and concise**: Users should immediately understand what the flow does
- **Short**: Avoid lengthy descriptions
- **Non-redundant**: Do not include information already available in the flow context

**Do not include in `flow_run_name`:**

- Branch name (except for branch creation workflows)
- Node IDs of related objects
- Information already visible in the UI context

**Good examples:**

```python
@flow(name="branch-create", flow_run_name="Create branch {branch}")  # Branch name OK here
@flow(name="artifact-generate", flow_run_name="Generate artifact {artifact_name}")
@flow(name="schema-migrate", flow_run_name="Apply schema migrations")
```

**Bad examples:**

```python
# Too much context duplication
@flow(name="branch-merge", flow_run_name="Merge branch {branch} (id: {branch_id}) into main")
# Node IDs not useful to users
@flow(name="node-update", flow_run_name="Update node {node_id} on branch {branch}")
```

## Tagging System

Workflows receive metadata tags for organization and filtering:

| Tag | Format | Purpose |
|-----|--------|---------|
| Namespace | `infrahub.app` | Base namespace for all tags |
| Branch | `infrahub.app/branch/{name}` | Associate with specific branch |
| Deleted branch | `infrahub.app/deleted-branch/{name}` | Name the deleted branch that a run belonged to, or whose deletion started the run |
| Node | `infrahub.app/node/{id}` | Associate with specific node |
| Workflow Type | `infrahub.app/workflow-type/{type}` | Categorize by type |
| Database Change | `infrahub.app/database-change` | Flag database-modifying workflows |

Tags come from two moments, and the difference matters: tags present at run creation (the deployment's static tags plus any `tags=` passed to `submit_workflow`) survive for the run's lifetime, while tags added mid-run via `add_tags` are rebuilt from the tags known at flow start, so a later in-flow tag update drops anything another in-flow update added before it. A tag that filtering depends on (the branch tag for branch-filtered task queries, for example) must therefore be passed at submission, not added from inside the flow.

`add_tags` adds the namespace tag by default (`namespace=True`). An internal flow that calls it while it runs therefore appears in the default task list from that point on: the proposed-change, generator and diff-refresh flows do. No scheduled flow calls it itself, but a child flow of one can: `git_repositories_sync` starts `sync-git-repo-with-origin` for each repository, and that flow calls `add_tags` when its sync fails. A child flow started from inside another flow has no deployment, so it has no `workflow-type` tag of its own. The worker runs each flow run inside a Prefect `tags()` context that holds the `workflow-type` tag of that run, and Prefect adds the tags of that context to every child flow run it creates. So the workflow type filter returns the child under its parent's type. A child flow started outside a worker, for example by the local workflow adapter, gets no `workflow-type` tag. Its failure is not counted in the scheduled-flow summary either, because `git_repositories_sync` catches the error of each repository and completes.

The branch tag has three readers. The task queries filtered by branch (`InfrahubTask(branch: ...)` and `InfrahubTaskBranchStatus`) and the search for a merge in progress (`PrefectBranchMergeTaskFinder`) return the runs that carry it, and the `branch-purge-tasks` flow that follows a branch deletion replaces it (see below). The `branch` field of a task holds the first branch tag of the run, or the first deleted branch tag when the run has no branch tag. The node tag is read by `InfrahubTask(related_node__ids: ...)`.

### Branch-tagged runs outlive their branch

Deleting a branch does not remove the flow runs tagged with it; they persist in Prefect. Because the branch tag encodes the branch **name**, a new branch created with the same name would otherwise retrieve the deleted branch's runs in the branch-filtered task query. To prevent this, the `branch-deleted-purge-tasks-trigger` automation reacts to `BranchDeletedEvent` and runs the internal `branch-purge-tasks` flow, which replaces the branch tag with the deleted branch tag on the settled (terminal-state) runs of the branch and keeps their other tags. It is best-effort, and because it runs after the deletion, runs that were still in flight at delete time have usually settled and lose the branch tag as well; runs still executing keep it.

The flow deletes no run, because a caller can follow a branch-tagged run across the deletion, for example a merge with `delete_branch_after_merge`. A caller reads the run by ID until it is final, so a run deleted before that read would make the wait fail or never end. The [task history retention](task-manager-retention.md) deletes the runs later, like any other finished run. Prefect changes the `updated` time of a run at every write, so the `updated_at` field of a task holds the end time of the run once it has ended, and replacing the tag does not change it.

`branch-purge-tasks` can wait for a free worker while a branch with the same name is created and runs tasks of its own. It therefore selects only the runs expected to start before its own scheduled start, which is the time at which the automation created it. The boundary is not exact:

- A run of the deleted branch that is submitted after that time, or that is still executing when the flow runs, keeps the branch tag. After a merge that deletes its branch, `branch-merge-post-process` and the `proposed-changes-cancel-branch` run that the merge submits can do so.
- When Prefect handles the deletion event late, a settled run that the new branch started before that time loses the branch tag.
- The expected start of a submitted run comes from the clock of the process that submitted it, and the scheduled start of `branch-purge-tasks` comes from the clock of the Prefect server, so a difference between the two clocks moves the boundary.

A flow that `BranchDeletedEvent` starts can settle after `branch-purge-tasks`, and a branch re-created with the same name would list its run if the run carried the branch tag. The setup flows (profile refresh, computed attributes, hfid, display labels) therefore skip the branch tag, and the wait for the schema to converge, on that event. The `webhook-send` run that delivers the event gets the deleted branch tag when it is created, and a retry of a delivery that has the deleted branch tag gets it too, so `webhook-send` does not add the branch tag to these runs. A deletion also submits `proposed-changes-cancel-branch` and `git-repositories-delete-branch` with the deleted branch tag, and neither flow adds a branch tag itself. A merge submits `proposed-changes-cancel-branch` with the branch tag, because the branch can still exist. The `branch-delete` run carries neither of the two tags, so the branch-filtered task queries do not return it.

Removing these limits means scoping the branch-filtered task query by the branch's stable UUID instead of its name, which touches tagging and UUID resolution at every submission site.

## Execution Flow

1. **Registration**: Workflows defined in `catalogue.py` are registered on startup
2. **Deployment**: Task manager creates Prefect deployments for each workflow
3. **Triggering**: Workflows triggered via API, events, or cron schedules
4. **Execution**: Workers pick up and execute flows
5. **Tracking**: State and logs aggregated in Prefect

## Concurrency Control

Workflows can specify concurrency limits:

- `concurrency_limit`: Maximum concurrent executions
- `concurrency_limit_strategy`: Behavior when limit reached
  - `CANCEL_NEW`: Reject new executions
  - `ENQUEUE`: Queue for later execution

Example: `GIT_REPOSITORIES_SYNC` uses `concurrency_limit=1` with `CANCEL_NEW` to prevent overlapping sync operations.

## Priority Lanes

Every workflow runs in one of three priority lanes, each backed by a Prefect work queue on the shared worker pool:

| Lane | Queue name | Queue precedence |
|------|------------|------------------|
| High | `high` | 1 (served first) |
| Medium | `medium` | 2 |
| Low | `low` | 3 (served last) |

The lanes are modeled by the `WorkflowPriority` enum (`backend/infrahub/workflows/constants.py`); `setup_work_queues` in `backend/infrahub/workflows/initialization.py` provisions the three queues idempotently at task-manager setup (creating missing queues, re-asserting precedence on existing ones). Workers drain all three queues; precedence only orders runs still waiting on the server — a lower number is served first, and nothing preempts a run that already started. How a worker claims runs, and why it claims only a few at a time, is in [Task Workers](task-workers.md).

Each `WorkflowDefinition` declares a `default_priority` (defaults to `WorkflowPriority.MEDIUM`), which becomes the `work_queue_name` of its Prefect deployment. Both dispatch entry points of the workflow adapter (`execute_workflow`, `submit_workflow`) also accept an optional `priority` argument that overrides the resolved priority for that dispatch — and, because the value is stamped into an `InfrahubContext` when one is passed, re-roots the priority for the dispatched flow's whole subtree. Routing is a static tier-to-queue mapping — no per-dispatch queue lookup or existence check.

### Priority Inheritance

Priority is a property of the whole task tree, not of individual workflows: a tree runs at its root's effective priority, and catalogue defaults only ever seed tree roots.

**Context field.** `InfrahubContext` (`backend/infrahub/context.py`) carries an optional `priority: WorkflowPriority | None = None`. Because the context already travels from parent flow to child flow as a flow parameter, it is the vehicle that propagates the lane across dispatch hops. Context payloads serialized before the field existed deserialize with `priority=None`.

**Resolution chain.** At every dispatch, the effective priority is resolved by a strict precedence chain, implemented once in `resolve_priority()` (`backend/infrahub/services/adapters/workflow/priority.py`) and shared by both adapters:

1. The explicit `priority` argument at the call site, when given.
2. The `priority` carried by the dispatched `InfrahubContext`, when set.
3. The workflow's catalogue `default_priority`.

Inheritance is exact — the resolved value is never floored, capped, or combined with the child workflow's catalogue default. A low-priority tree dispatching a catalogue-high child runs that child low; anything else would let bulk background trees elbow into the interactive lane.

**Copy-and-stamp semantics.** The companion `prepare_dispatch()` helper stamps the resolved priority into a *copy* of the context (`context.model_copy(update={"priority": effective})`) and injects the copy into the child's flow parameters — the caller's context object is never mutated, so several sub-dispatches from the same context with different explicit overrides do not interfere. Stamping happens on every dispatch that carries an `InfrahubContext`, including when the value came from the catalogue default, so descendants at depth ≥ 2 inherit correctly. An explicit override mid-tree re-roots the priority for that subtree. The worker adapter routes the run explicitly (`work_queue_name`) only when the argument or the context supplied the value; when only the catalogue default applies, the run inherits its deployment's queue — same lane, no explicit routing instruction. The local (test) adapter applies the same resolution and stamping but performs no queue routing.

**Where the chain stops.** Inheritance ends at any hop that cannot carry the context forward:

- Flows that declare only an `EventContext` parameter: the context is converted via `to_event_context()`, which carries no priority. Events are a deliberate boundary — event-triggered workflows are new tree roots whose priority comes from their own classification, not from the emitting task's lane.
- Flows that declare no context parameter at all: the flow itself is routed correctly (its dispatch site resolved and routed the priority), but it has no context to forward, so its own sub-dispatches fall back to catalogue defaults.
- Cron-scheduled runs: created by the scheduler without passing through the dispatch path; their trees start at catalogue defaults.

**Operator visibility.** The stamped priority is visible in the task manager: for flows that declare an `InfrahubContext` parameter, the flow run's parameters include the injected context, whose `priority` field shows the effective lane the dispatch resolved — alongside the queue the run actually landed on. Flows that declare only an `EventContext` parameter receive a converted, priority-less context, so only the queue reveals their lane.

## Dependency Injection

Services are injected into flows using `fast-depends`:

```python
from infrahub.workers.dependencies import get_database, get_workflow

database = await get_database()
workflow = await get_workflow()
```

Available dependencies:

- `get_database()`: Database connection
- `get_workflow()`: Workflow service for submitting child flows
- `get_event_service()`: Event emission service
- `get_component()`: Component registry access

## Logging

Prefect only surfaces logs from its own run logger plus the loggers named in the worker's task-logger set — `DEFAULT_TASK_LOGGERS = ["infrahub.tasks"]` in `backend/infrahub/workers/infrahub_async.py`, extended by `config.SETTINGS.workflow.extra_loggers`. A bare `logging.getLogger(__name__)` sits outside that set, so its records never reach the task manager.

- **Inside a `@flow` or `@task` body**, use Prefect's `get_run_logger()`.
- **In a plain helper** that runs inside a flow but is not itself decorated — so it has no Prefect run context, and is typically also called directly from tests — use `infrahub.log.get_run_logger()`. It returns the `infrahub.tasks` stdlib logger, which the worker registers with Prefect and which is safe to call with no run context (Prefect's own `get_run_logger()` raises outside a run).

## Read Query Optimization in Prefect Tasks

When a flow only needs a few fields from a node (e.g. `id`, `name`, `status`), avoid `client.all()`, `client.filters()`, or `client.get(prefetch_relationships=True)` — they fetch the full object graph. Use a targeted `execute_graphql()` call instead.

### Pattern: typed query model

Each domain that needs optimized reads defines a Pydantic query model co-located in its `models.py` (or `queries.py` for large files):

```python
from typing import Any, ClassVar
from infrahub_sdk.graphql import Query
from pydantic import BaseModel, ConfigDict


class MyNodeResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    name: str


class MyNodeQuery(BaseModel):
    query_name: ClassVar[str] = "MyFetchNodes"
    kind: str  # or hardcoded if always the same type

    def render_query(self) -> str:
        query = Query(
            name=self.query_name,
            query={self.kind: {"edges": {"node": {"id": None, "name": {"value": None}}}}},
        )
        return query.render()

    def parse_response(self, response: dict[str, Any]) -> list[MyNodeResult]:
        result: list[MyNodeResult] = []
        if kind_payload := response.get(self.kind):
            for edge in kind_payload.get("edges", []):
                if node := edge.get("node"):
                    node_id = node.get("id")
                    name = (node.get("name") or {}).get("value")
                    if node_id and name:
                        result.append(MyNodeResult(id=node_id, name=name))
        return result
```

Call it in the flow:

```python
client = get_client()
q = MyNodeQuery(kind="CoreTag")
response = await client.execute_graphql(query=q.render_query(), branch_name=branch_name)
nodes = q.parse_response(response=response)
```

### When to use each approach

| Situation | Approach |
|-----------|----------|
| Need only `id` (fan-out pattern) | Subclass `NodeIDQuery` from `infrahub.core.graphql_query.node_id_query` |
| Need a few scalar/relationship fields, read-only | Standalone query model with `execute_graphql()` |
| Need to mutate the fetched node afterwards | Keep `client.get()` / `client.filters()` with `include=[...]` to narrow fetched fields; use `do_full_update=False` on `.update()` |

### Existing query model base

`NodeIDQuery` in `backend/infrahub/core/graphql_query/node_id_query.py` is the base class for queries that only need the `id` field. It pages by offset with ordering disabled (`order: {disable: true}`), so pages follow the node uuid alone. A schema `order_by` field would break that: a fan-out whose flows rewrite the field while paging continues shifts nodes across page boundaries, repeating some and skipping others. Subclass it with a unique `query_name: ClassVar[str]` for each domain:

```python
from infrahub.core.graphql_query.node_id_query import NodeIDQuery

class DisplayLabelNodeIDQuery(NodeIDQuery):
    query_name: ClassVar[str] = "DisplayLabelFetchNodeIDs"
```

To read only part of a kind, override `extra_filters()`. The query adds the filters it returns to its `@filters`, and the base returns none. Filter on a field that the flows these ids feed do not write: a write that changes which nodes match moves the later pages in the same way.

```python
class ProfileNodeIDQuery(NodeIDQuery):
    query_name: ClassVar[str] = "ProfileFetchNodeIDs"
    profile_id: str

    def extra_filters(self) -> dict[str, Any]:
        return {"profiles__ids": [self.profile_id]}
```

Existing examples: `DisplayLabelNodeIDQuery`, `HFIDNodeIDQuery`, `ComputedAttributeNodeIDQuery` (all-node fan-out); `ProfileNodeIDQuery` (the nodes and templates linked to one profile, read for the profile refresh); `GitRepositoryNodeQuery`, `GeneratorInstanceQuery`, `ComputedAttributeTransformQuery` (multi-field reads).

## Failure handling

### A subflow succeeds only when it is completed

When inspecting a subflow's terminal state, gate on `state.is_completed()`, not on the negation of `state.is_failed()`. `is_failed()` is only one terminal failure mode — a `CANCELLED` or `CRASHED` subflow is not failed but is also not a success, so `if not state.is_failed(): return` reports those as success. Treat "completed" as the only success and every other terminal state as a failure.

### Observability side-writes must never change the primary outcome

A write whose only purpose is observability — persisting a Prefect artifact that captures a request/response, emitting a metric, invoking a metrics-observer callback — is best-effort by definition. It must be exception-isolated (catch, log a warning, continue) so that its failure can never fail, retry, or alter the outcome of the operation it observes: a webhook delivery that succeeded must not be reported as failed because the capture artifact could not be written, and a metrics callback raising must not corrupt lock/pool state. The primary operation's result is decided before and independently of the telemetry write.

### Post-commit follow-up work is best-effort

Work dispatched *after* an operation has already committed — the recompute and event-send follow-ups after a merge, for example — must not be able to fail or roll back the committed operation. The contract to follow for such work is log-and-continue: catch per item, log the skipped item at exception level so a partial failure is greppable rather than silent, and carry on with the rest of the batch so one failed dispatch never aborts the others. Guaranteeing eventual consistency after a transient dispatch failure is the job of a separate reconciliation/backfill job, not of the best-effort path — do not bolt retries onto it. (Not every post-commit path enforces this yet — the merge recompute does per-item; verify before assuming a given caller isolates failures.)

The same holds for a single side effect inline in a request handler — a telemetry or notification event sent before the response — not only for per-item batch work. Confirm first that the call can fail in a way the caller cares about (see [Exception Handling](../../guidelines/backend/exceptions.md)); if it does need isolating, dispatch it as a background task that runs after the response instead of wrapping it in `try`/`except` in the handler.

### Transient database errors are retried at the transaction layer, not by task retry

A Prefect task retry re-runs the failed task and by default waits no time between attempts. When a batch of concurrent tasks contend for the same nodes, each deadlocking task retries at the same moment and deadlocks again. Transient database errors therefore belong to the transaction-layer retry (`retry_db_transaction`), which reopens a fresh transaction after an exponential backoff with jitter so contending writers separate; the task-level retry remains the outer fallback. A transaction-owning write path invoked from a task must carry `retry_db_transaction` and let retriable errors reach that owner. See [Database Schema — Transaction Retry](database-schema.md#transaction-retry).

## Recovery actions

A task run can expose recovery actions through the GraphQL `Task` type's `available_actions` field, gated by the run's current state. `TaskActionGenerator` derives the action set per workflow, and `InfrahubTaskRetry` and `InfrahubTaskCancel` carry the actions out. Only `WEBHOOK_SEND` runs expose actions today; see [Webhooks](webhooks.md) for the delivery-specific behavior.

## Task typing (polymorphic)

A task result is polymorphic by the run's workflow name, mirroring the events type hierarchy. `TaskNodeInterface` carries every field common to all tasks, including `available_actions` and the classified `error`, and each concrete type declares `interfaces = (TaskNodeInterface,)`. `TaskNodeInterface.resolve_type` returns `TASK_TYPES.get(instance["workflow"], TaskNode)`, so the discriminant is the run's workflow name (already serialized as the `workflow` field). `TASK_TYPES` maps a catalogue workflow name to its concrete type (`{WEBHOOK_SEND.name: WebhookDeliveryTask}`); anything unmapped resolves to `TaskNode`. Concrete types are registered in the GraphQL manager, mirroring `_load_event_types`.

Because the discriminant is intrinsic to every run, historical runs type correctly with no backfill and no stored `task_type` field. A concrete type adds only its own fields (`WebhookDeliveryTask` adds `http_request` / `http_response`; see [Webhooks](webhooks.md)); shared capabilities stay on the interface.

`TaskNodes.node` is the interface type, not a concrete object. The change is backward-compatible: `TaskNode` keeps its name, so existing selections of common fields, SDK usage, and `__typename` checks keep resolving. The deprecated `related_node` / `related_node_kind` accessors live on the interface rather than on `TaskNode`, because existing consumers select them directly on `node` without an inline fragment, and those selections must keep resolving.

## Liveness and zombie detection

A running flow emits a `prefect.flow-run.heartbeat` event on the interval set by `PREFECT_FLOWS_HEARTBEAT_FREQUENCY` (30 seconds, which [Infrahub sets in every process](task-manager-settings.md)). The `crash-zombie-flow-runs` flow (`tasks/zombie_flow_runs.py`), run every 5 minutes, marks a run `CRASHED` when its worker died without recording a final state, which would otherwise leave the run waiting indefinitely. A dead run is therefore crashed up to 5 minutes after it has been silent for longer than the detection window described below.

### Judge the current state of each run, not the event stream

Keep zombie detection a scheduled check of the runs' current states (`task_manager/flow_run/zombie.py::ZombieFlowRunReaper`); don't move it back into a Prefect automation. Prefect's triggers service can run hours behind its event stream under load. A proactive trigger then judges each run long after the fact, so it fires a crash for runs that already finished, which Prefect refuses, and could crash a long run that is still alive. Each tick:

- crashes a run in `RUNNING` once its running state started more than the window ago and its last heartbeat is older than the window;
- leaves a run in `RUNNING` that never sent a heartbeat alone, so turning heartbeats off turns detection off instead of crashing every long run;
- measures the window back from the newest stored event rather than from the current time, so a delay in storing events does not make a live run look silent, and judges nothing when no event was stored within the window;
- requests the crash without `force`, so orchestration refuses it for a run that finished in the meantime. Two overlapping ticks are therefore harmless. The flow has no concurrency limit: a tick that hangs while its process stays alive keeps renewing the lease on its slot, so a limit would block every later tick for as long as it hangs.

The window is six heartbeat intervals and at least three minutes (`zombie.py::heartbeat_window`). Heartbeats are read through the events API, which the event persister keeps close to real time even when the triggers service lags.

### Retry waits

A run waiting out an in-process retry is silent for the whole wait: the flow engine tears down its heartbeat thread before it sleeps out the delay, and Prefect excludes in-process retries (`empirical_policy.retry_type == "in_process"`) from the worker scheduled-run query, so nothing else reports on the run either. Its state is `AwaitingRetry`, a scheduled state carrying the time the retry is due. The check crashes such a run once its retry was due more than the window ago: the process sleeping out the delay is the only one that can resume it, so a wait long past its due time has no way forward. The window therefore does not depend on how long the retry backoff is. A rescheduled retry waits for a worker to pick it up instead, so the check leaves it alone.

### The worker liveness heartbeat runs on its own thread

Separate from Prefect's flow-run heartbeat, every API server and task worker publishes its own
liveness key, `workers:active:{component}:worker:{worker_id}`, with a 15-second expiry, refreshed
every 5 seconds (`refresh_worker_heartbeat` in `services/component.py`). The workers holding a live
key form the active-worker set (`InfrahubComponent.list_active_worker_ids`), and four things read
it: the deadlock cleanup (`locks/tasks.py`) deletes any lock older than
`clean_up_deadlocks_interval_mins` whose holder has left the set; the merge failure identifier flags
a `MERGING` branch whose lock holder left the set, after its grace period; the stale lock cleaner in
merge recovery; and `wait_for_schema_to_converge`, which waits only for active workers to report the
new schema hash.

The refresh runs on a dedicated thread with its own event loop and its own cache connection
(`WorkerHeartbeat` in `services/heartbeat.py`, started and stopped by `InfrahubScheduler`), not as an
asyncio schedule on the main loop. Flows run on the worker's main loop, and a CPU-bound stretch with
no `await` starves every other task on that loop, the heartbeat included. This is not theoretical: a
rebase of a 38k-node branch spent 93 seconds in pure-Python conflict merging, the key expired, the
deadlock cleanup running on another worker deleted the diff-update locks the rebase still held, and
the rebase failed on lock release with `LockNotOwnedError` after all of its work was done. A thread
keeps beating through such a stall because a pure-Python loop releases the interpreter lock every few
milliseconds; only a C extension holding it for longer than the key's expiry could starve the thread.
The key therefore means "this process is alive", not "this process's event loop is idle", which is
what every consumer above wants to know.

The thread needs its own cache connection because the asyncio Redis client binds to the
loop that created it. A failed beat closes that connection and the next beat reconnects through
the factory after a short backoff, so a cache outage delays the heartbeat rather than ending it.
Each beat carries its own deadline and the next one is scheduled from before the current one starts,
so three beats fit in every expiry and one slow, failed or unanswered beat cannot push the next
write past it. The deadline is the thread's own: the cache clients impose none, so a connection that
stops answering without closing (an idle connection dropped by a load balancer, a failover without
an RST) would otherwise block a beat indefinitely, and `stop` cannot end a thread sitting inside
such a call. A blip between one worker and the cache while the cleanup's worker can still reach it
remains the one way a live holder can lose a lock; the merge watcher's grace period absorbs that,
the deadlock cleanup has no equivalent.

<!-- Extracted from specs/infp-631-resource-telemetry on 2026-10-08 -->
The beat writes only liveness keys. Telemetry's CPU and memory readings are stored by a 5-minute
schedule on the main loop instead, and the daily report uses only the readings of the workers whose
active key the beat keeps alive, so a slow or failed telemetry write can never delay a beat. See
[Telemetry](telemetry.md#cpu-and-memory-figures).

## Key Locations

| Component | Location |
|-----------|----------|
| Workflow catalogue | `backend/infrahub/workflows/catalogue.py` |
| Workflow models | `backend/infrahub/workflows/models.py` |
| Constants & types | `backend/infrahub/workflows/constants.py` |
| Initialization | `backend/infrahub/workflows/initialization.py` |
| Result storage TTL | `backend/infrahub/workflows/models.py` |
| Branch tasks | `backend/infrahub/core/branch/tasks.py` |
| Task runs of a deleted branch | `backend/infrahub/task_manager/flow_run/branch_cleanup.py` |
| Git tasks | `backend/infrahub/git/tasks.py` |
| Schema tasks | `backend/infrahub/core/migrations/schema/tasks.py` |
| System automations | `backend/infrahub/trigger/system.py` |
| Worker liveness heartbeat | `backend/infrahub/services/heartbeat.py`, `backend/infrahub/services/component.py` |
| Worker submission window | `backend/infrahub/workers/submission.py` |
| Awaited child runs of a flow run | `backend/infrahub/services/adapters/workflow/run_follower.py`, `backend/infrahub/services/adapters/workflow/creation_slots.py` |
| Deadlock cleanup | `backend/infrahub/locks/tasks.py` |

## See Also

- [ADR-0003: Asynchronous Tasks](../../adr/0003-asynchronous-tasks.md) - Why we use Prefect
- [Creating Workflows Guide](../../guides/backend/creating-async-tasks.md) - How to create a new workflow
- [Prefect Flow and Task Payloads](../../guidelines/backend/prefect-payloads.md) - What flows may return and tasks may receive
- [Task Workers](task-workers.md) - How workers claim and start flow runs
- [Events System](events.md) - Event-driven workflow triggers
- [Webhooks](webhooks.md) - Primary consumer of events and async tasks
- [Backend Architecture](architecture.md) - Overall backend structure
- [Computed Attributes](computed-attributes.md) - Jinja2 local recomputation is inline, not async
