# Events System

> Part of: `dev/knowledge/backend/` | Related: [ADR-0002](../../adr/0002-events-system.md), [Creating Events Guide](../../guides/backend/creating-events.md)

Infrahub uses a dual-channel event system that dispatches events to both the internal message bus and Prefect for automation and observability.

## Dual-Channel Architecture

When an event is emitted, it flows through two channels:

| Channel | Purpose | Storage | Use Case |
|---------|---------|---------|----------|
| Message Bus | Internal operations | Transient | Git sync, registry updates, file operations |
| Prefect Events | User-visible automation | Persistent | Automation triggers, audit trails, event history |

The `InfrahubEventService` adapter handles this dual dispatch via `asyncio.gather()`.

## Event Structure

All events extend `InfrahubEvent` from `backend/infrahub/events/models.py` and contain:

- **event_name**: Namespaced identifier (e.g., `infrahub.node.created`)
- **meta**: Metadata including branch, account, request ID, parent event
- **resource**: Primary resource being affected (returned by `get_resource()`)
- **related**: Additional context resources (returned by `get_related()`)
- **payload**: Event-specific data (returned by `get_event_payload()`)

### Sensitive values are masked only at construction

The changelog models (`backend/infrahub/core/changelog/models.py`) mask `Password`/
`HashedPassword` attribute values to `***` in a `model_validator(mode="after")` — which runs only
when the model is constructed. Assigning `value`/`value_previous` on an existing instance bypasses
the mask (`validate_assignment` is not enabled) and leaks the secret into the event payload. Build
changelog entries with their final values; never patch them after construction.

### Secondary changelogs and the parent marker

A mutation's affected peers each get a secondary changelog. Its parent is held apart from the
`relationships` dict, and `root_node_id` falls back to the changelog's own node when the parent is
unset — so a path that builds or merges a secondary without carrying the parent over emits an event
missing `infrahub.node.parent` and rooted on the wrong node. Every such path must propagate it.

"Parent" here means a relationship of schema kind `Parent` only. The `parent`/`children`
relationships generated for a `hierarchical` generic carry kind `Hierarchy` and are not treated as
parents on any path; changing that for one path would make secondary events disagree with primary
ones.

### Related resources cap

The Prefect API rejects any event whose `related` list exceeds
`PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES` (500, which
[Infrahub sets in every process](task-manager-settings.md)) —
an oversized event is dropped entirely, never recorded. Node mutation events
build their related resources in priority order — node-scoped entries first
(attribute updates, parent, the node's own related-node entry), then
relationship updates (which automation triggers match on), then per-peer
related-node entries — and truncate with a warning log. A node
with a very large cardinality-many relationship therefore keeps its event, but
not every peer is represented in `related`; the full peer list remains
available in the event payload's changelog.

Events truncate to `get_related_resource_budget()`, which sits below that
maximum rather than on it. Prefect's events worker appends run-context
resources (flow run, task run, flow, deployment, work queue, work pool, and
one per flow-run tag) after the event has been handed over, and attaches only
as many of them as still fit under the maximum, logging a warning for the rest.
An event that leaves Infrahub on the maximum therefore reaches the API valid
but stripped of its run context, which carries the tags a run is filtered by.
The reserved headroom keeps room for those resources.

Group mutation events (`member_added` / `member_removed`) follow the same rule.
Each member and each ancestor is a single related resource carrying its own
role (`infrahub.group.member` / `infrahub.group.ancestor`) rather than a
role-plus-duplicate pair, so the list grows by one per member instead of two.
The fixed group-scoped entries come first and members/ancestors come last, so
the same ordered truncation keeps the event within the budget. Group
automations match the primary group resource and read the changed members from
the payload, so truncating overflow members only trims the event-query display;
the event is always recorded and automations always fire. The event query
API treats members and ancestors as related nodes (matching all three roles and
deduplicating by id), which keeps its output stable across the consolidated
format and any older events still carrying the duplicate related-node role.

## Event Types

Events are organized by domain in `backend/infrahub/events/`:

| Domain | Events | File |
|--------|--------|------|
| Node | `NodeCreatedEvent`, `NodeUpdatedEvent`, `NodeDeletedEvent` | `node_action.py` |
| Branch | `BranchCreatedEvent`, `BranchDeletedEvent`, `BranchMergedEvent`, `BranchRebasedEvent` | `branch_action.py` |
| Group | `GroupMemberAddedEvent`, `GroupMemberRemovedEvent`, `GroupAutoCreatedEvent`, `GroupAutoCreateRejectedEvent`, `GroupAutoCreateCappedEvent` | `group_action.py` |
| Schema | `SchemaUpdatedEvent` | `schema_action.py` |
| Schema change | `SchemaChangeStagedEvent`, `SchemaChangeDiscardedEvent`, `SchemaChangeAppliedEvent` | `schema_change_action.py` |
| Artifact | `ArtifactCreatedEvent`, `ArtifactUpdatedEvent` | `artifact_action.py` |
| Validator | `ValidatorStartedEvent`, `ValidatorPassedEvent`, `ValidatorFailedEvent` | `validator_action.py` |
| Proposed Change | Lifecycle events | `proposed_change_action.py` |
| Repository | Repository action events | `repository_action.py` |

## Event Flow

```text
Application Code
       │
       ▼
InfrahubEventService.send(event)
       │
       ├──► _send_bus() ──► Message Bus (Redis by default)
       │         │
       │         └──► event.get_messages() → Internal handlers
       │
       └──► _send_prefect() ──► Prefect Events API
                   │
                   └──► emit_event() → Prefect Automations
```

For example, `BranchDeletedEvent` drives the `branch-deleted-purge-tasks-trigger` automation, which runs the `branch-purge-tasks` flow to replace the branch tag of the deleted branch's settled flow runs so their completed tasks no longer surface on a same-named recreation (see [Asynchronous Tasks](async-tasks.md)).

## Events a mutation sends

A node mutation builds its events with `build_node_mutation_events` (`graphql/mutations/main.py`),
which calls `generate_node_mutation_events` (`events/generator.py`), then sends them in background
tasks of the request and passes the same list to `MutationReporter`. `RelationshipAdd` and
`RelationshipRemove` build their own events and follow the same steps (see
[Mutations](mutations.md#relationshipadd-and-relationshipremove)). The node events are:

| Event | For | Parent |
|-------|-----|--------|
| Created, updated or deleted, from the mutation's action | The main node, when its changelog has changes | None |
| Updated, derived from the main node's changelog | Each peer the main node added or removed, on a relationship the peer declares back | Main node's event |
| Deleted | Each node the delete removed besides the main node | Main node's event |
| Created, updated or deleted, from the recorded action | Each node recorded on the main node's mutation context | Main node's event, or none when the main node did not change |
| Group member added or removed | Each group among those events whose `members` changed | The group's event |

- Record every node a mutation writes outside the main node's save, or that node gets no event. See
  [Mutations](mutations.md#nodes-a-mutation-writes-besides-its-main-node).
- A recorded node keeps its derived update unless its own changelog already lists the same change:
  same relationship, same peer, added or removed. A node handed out by a resource pool is saved
  before the main node links to it, so its created event does not carry that link.
- The mutation sends nothing when neither the main node nor any recorded node changed.
- Group member events are derived from the node events of the groups whose `members` changed
  (`groups/parsers.py::GroupNodeMutationParser`), so node create, update, upsert and delete send
  them too. `RelationshipAdd` and `RelationshipRemove` on `members` or `member_of_groups` send group
  member events instead of node events.
- Building the events returns `None` when the request has no account session, no background tasks
  or no service, and `[]` when nothing changed. The payload's `affected_nodes` is non-null, so
  `MutationReporter` returns an empty list in both cases.

### The list of affected nodes

`MutationReporter` (`graphql/mutations/report.py`) calls `AffectedNodesBuilder`
(`events/affected_nodes.py`) only when the request selects `affected_nodes`, because a request
that does not select it must run no extra work. The builder
lists each node that the events name once:

- A node created, updated or deleted event gives the node its action and the display label and
  HFID of its changelog. A changelog display label of `n/a`, the placeholder for unresolved
  labels, becomes null.
- A group member event lists the group and each member as updated, with no labels, since the
  event holds only their ID and kind. A node event that names the same node gives the entry its
  labels. Its `ancestors` are not listed. A relationship mutation
  passes the source changelog as a known changelog, so the source node keeps its labels.
- When several events name one node, the action kept is deleted, then created, then updated.
- Other events add nothing. The order is the order in which each node first appears.

A node mutation's list is therefore only as complete as its events: a node written without an
event is missing from both.

## Trigger action parameters

A trigger definition's `ExecuteWorkflow` action passes parameters to the target deployment. Each parameter value is a Jinja template that Prefect renders server-side, against the triggering event, when the automation fires.

Prefect's `RunDeployment._upgrade_v1_templates` (>=3.6.24) rewrites a bare single-expression string such as `"{{ event.id }}"` by appending `| tojson`, which JSON-serializes the rendered value to preserve its type. `json.dumps` raises on values that are not JSON-native (a `UUID` or a `datetime`) or that resolve to an undefined resource key, so the render fails and the deployment never runs.

Emit single-expression parameters through `jinja_parameter()` in `trigger/models.py`, which wraps them as an explicit `{"__prefect_kind": "jinja", "template": ...}` value. Prefect leaves a parameter that already declares a `__prefect_kind` untouched, so it renders as a plain string on every Prefect version. Values that must keep their non-string type use the `{"__prefect_kind": "json", "value": {"__prefect_kind": "jinja", "template": "... | tojson"}}` form instead.

## Branch scoping of automations

The per-node trigger families — Jinja2 computed attributes, Python computed attributes (owner and
query), display labels, human-friendly ids, and profile refresh — build one automation per branch
whose definition differs from the default branch, plus one default-branch automation that owns
every other branch. Divergence is the schema hash for the schema-driven families. The two Python
transform families diverge on the repository commit or on that same whole-branch schema hash, so
any schema difference gives a branch its own automations, whether or not the transform query reads
the part that changed. A branch that edits the `CoreGraphQLQuery` text through the API moves
neither, so it keeps the default-branch automations and its reads are answered with the default
branch's read set.

The default-branch automation has to exclude the branches that own their own automation.
**Prefect ORs the patterns of a single label**, so `match["infrahub.branch.name"] = ["!b1", "!b2"]`
excludes nothing: `b1` fails the first pattern and passes the second, and `ResourceSpecification.matches`
only needs one pattern to hold. It **ANDs the entries of `match_related`** instead
(`ResourceTrigger.covers_resources` requires every entry to be satisfied), so each excluded branch
gets its own one-negation specification:

```python
match_related = [
    {"prefect.resource.role": ..., "infrahub.field.name": [...]},   # the field filter
    {"prefect.resource.role": "infrahub.branch", "infrahub.resource.label": "!b1"},
    {"prefect.resource.role": "infrahub.branch", "infrahub.resource.label": "!b2"},
]
```

`EventTrigger.exclude_branches()` builds this. It relies on the `infrahub.branch` related resource
that every event carries (`EventMeta.get_related`), which sits among the first entries and therefore
survives the related-resource truncation above. It sorts the branch names, because a Prefect
automation is reconciled by comparing model dumps and the registry hands back branches in
insertion order.

Two properties are worth keeping:

- **Positive exclusion beats enumeration.** Listing the in-scope branches instead would leave a
  branch created after the last reconcile with no automation at all, and nothing re-runs the setup
  on branch creation (only `SchemaUpdatedEvent` and `BranchDeletedEvent` do). Excluding the known
  divergent branches keeps every unknown branch on the default automation.
- **Assert on behaviour, not on shape.** A filter's dict says nothing about the events it selects.
  Use `automation_covers_event()` in `tests/helpers/trigger.py`, which runs the generated automation
  through Prefect's own server-side matcher.

A single negation on the primary resource is still correct and is used where the split is
default-branch versus everything else (`actions/models.py`, `webhook/models.py`).

## Event Metadata

The `EventMeta` class provides rich context:

- **id**: UUID of the event
- **parent**: UUID of parent event (for hierarchies)
- **ancestors**: Chain of parent events with names
- **level**: Nesting level in event hierarchy
- **branch**: Branch context
- **account_id**: Initiating account
- **request_id**: Correlation ID
- **context**: Full `InfrahubContext` for the operation
- **origin**: For node mutation events, how the mutation was produced (`live`, `merge`, `rebase`, `recompute`), defaulting to `live`. The recompute triggers for the four coalesced families (Jinja2 computed attributes, display labels, human-friendly ids and Python transform computed attributes) match only `live`, so a merge, rebase, or recompute write does not re-trigger their per-node flows. The profile refresh automation also matches only `live`: a merge or a rebase submits the refresh of the profiles it replays itself. See [merge-recompute.md](merge-recompute.md).

Use `EventMeta.from_parent()` to create child events that maintain hierarchy.

## Scoping branch for webhook matching

Webhook branch scoping matches an event against `meta.context.branch` (see [Webhooks](webhooks.md)). Not every branch-agnostic event overrides the caller's context, so the scoping branch is set per event:

- Proposed change merge and review events (merged, approved, rejected, and the approval/rejection revoke variants) are stamped to the default branch, so scoping is independent of the branch the mutation ran on.
- `branch.merged` is stamped to the default branch as well, since the merge lands there. Its payload still carries the merged branch in `branch_name` / `branch_id`; only the scoping branch is the default one.
- `branch.created` and `branch.deleted` are stamped to the global branch, pending a general rule for branch-agnostic node events.
- `branch.rebased` and `branch.migrated` inherit the caller's context branch; they are not overridden.
- `schema_change.staged` and `schema_change.discarded` keep the branch of the caller's context, which is the branch of the request that stages or discards the schema change; their payload carries that branch in `branch_name`.
- `schema_change.applied` is stamped to the branch the staged schema change is applied on, whatever the branch of the caller's context; its payload carries that branch in `branch_name`, and the `schema.updated` event of the apply is its child.

## Querying events

The Activities page uses the `InfrahubEvent` GraphQL query. The API resolves branch names and sends
the filters to the task manager at `/infrahub/events/filter`.

### Paging through the activity log

Read the newest events first and stop as soon as the page fills. The task manager sizes each search
window by the number of events of the requested types, so a quiet period can make a window span more
time. It includes all events tied at the boundary. A selective filter may still scan the whole range.

Keep the order stable by sorting events by time and then ID. **Load more** continues from the oldest
timestamp on the page and skips events already shown at that time. This also works when several
pages of events share a timestamp.

Request `count` only when the caller needs a total. Counting requires checking the entire range.
Without `since`, the search covers the longer of 180 days and the event retention period.
Lookups by `ids` or `parent__ids` search all available history by default.

### Filtering activities

Prefer indexed resource IDs. Some events store the primary node only in a label, so node searches
also check those events and merge both sets of results in page order. When adding an event type,
check that a search for its primary node finds it exactly once.

- Resolve `branches` to the current branch or, if it no longer exists, the most recently deleted
  branch with that name in the log. This keeps activity from different uses of a name separate.
- Keep each event type's branch selection together when filtering merges, migrations and rebases.
  Apply the selections before counting or paging. Queries that mix branch and non-branch events
  may still need a slower label lookup.
- Match account, parent and primary node IDs and branch names exactly. Reject wildcards and negated
  IDs. A leading `!` is valid in a branch name because the API resolves the name before querying events.

### Measure branch filters on PostgreSQL

Use the task manager's PostgreSQL database for event timings. The Neo4j benchmarks cover graph
queries. Compare merges and rebases on the same branch with merges on one branch and rebases on
another. Keep the time range and page size fixed, verify the results and time each query with and
without the count.

Keep PostgreSQL's custom plan local to the event query transaction. A generic plan can choose a
slow nested loop for label filters, so check repeated queries on the same connection when changing
how these queries run.

## Retention

By default, Prefect's hourly cleanup removes expired events and their related resources. Infrahub
activity follows `activity_log`. Prefect's own events stay out of the Activities page and can expire
sooner. Explicit Prefect settings take precedence, including disabling event cleanup. See
[event retention](task-manager-retention.md#event-retention) for the rules.

## Key Locations

| Component | Location |
|-----------|----------|
| Base models | `backend/infrahub/events/models.py` |
| Event definitions | `backend/infrahub/events/*.py` |
| Mutation event generator | `backend/infrahub/events/generator.py` |
| Affected nodes of a mutation | `backend/infrahub/events/affected_nodes.py` |
| Report fields of a mutation payload | `backend/infrahub/graphql/mutations/report.py` |
| Service adapter | `backend/infrahub/services/adapters/event/__init__.py` |
| Trigger models | `backend/infrahub/trigger/models.py` |
| GraphQL queries | `backend/infrahub/graphql/queries/event.py` |
| Activities filters | `backend/infrahub/task_manager/event/models.py` |
| Newest-first event windows | `backend/infrahub/prefect_server/database.py::query_events` |
| Activities paging by time | `frontend/app/src/entities/events/ui/queries/get-events.query.ts` |

## See Also

- [ADR-0002: Prefect Events System](../../adr/0002-events-system.md) - Why we use Prefect Events
- [Task Manager Retention](task-manager-retention.md) - How long events and task runs are kept, and how they are deleted
- [Creating Events Guide](../../guides/backend/creating-events.md) - How to create a new event
- [Authentication](authentication.md) - SSO group resolution and auto-create group events
- [Webhooks](webhooks.md) - HTTP notification delivery triggered by events
- [Mutations](mutations.md) - How mutations record the nodes they write besides their main node
- [Changelog Enrichment](changelog-enrichment.md) - how node event changelogs get their display labels and HFIDs
- [Merge/Rebase Recompute](merge-recompute.md) - node mutation origin and how it suppresses recompute triggers
- [Backend Architecture](architecture.md) - Overall backend structure
