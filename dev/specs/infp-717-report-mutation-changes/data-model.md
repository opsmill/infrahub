# Data Model: Report What a Mutation Changed

Nothing is stored. Every entity below exists only during one request, or in an SDK return value. Decisions are in [research.md](research.md).

## Backend

### `AffectedNode` (new, frozen dataclass, `backend/infrahub/events/affected_nodes.py`)

One entry of the list.

| Field | Type | Source |
|-------|------|--------|
| `id` | `str` | the event's `node_id`, or the `id` of a member in a group membership event |
| `kind` | `str` | the event's `kind`, or the `kind` of a member |
| `action` | `MutationAction` | CREATED, UPDATED or DELETED; never UNDEFINED |
| `display_label` | `str \| None` | the changelog's `display_label`; null when it is `n/a`, or when only group membership events name the node and no known changelog supplies it |
| `hfid` | `tuple[str, ...] \| None` | a tuple, so the frozen dataclass can be hashed and entries compared as sets; the changelog's `hfid`; null when the changelog holds none, or when only group membership events name the node and no known changelog supplies it |

Rules:

- One entry per `id` in a list.
- The action is the strongest among the node's events: DELETED, then CREATED, then UPDATED (research R3).

### `AffectedNodesSource` (new, `Protocol`, `backend/infrahub/events/affected_nodes.py`)

The interface `MutationReporter` codes against: `build(events, known_changelogs) -> list[AffectedNode]`. `AffectedNodesBuilder` is the production implementation; the reporter's unit tests pass a recording double.

### `AffectedNodesBuilder` (new, `backend/infrahub/events/affected_nodes.py`)

Pure component that implements `AffectedNodesSource`, with one entry method:

```text
build(events: Sequence[InfrahubEvent], known_changelogs: Sequence[NodeChangelog]) -> list[AffectedNode]
```

- `NodeCreatedEvent`, `NodeUpdatedEvent`, `NodeDeletedEvent`: one candidate with the event's action and the labels of its changelog.
- `GroupMemberAddedEvent`, `GroupMemberRemovedEvent`: one UPDATED candidate for the group and one for each member, without labels. The event's `ancestors` are not listed.
- Other events (proposed change thread events): ignored.
- `known_changelogs`: labels for an entry that has none, matched by node ID. The relationship mutations pass the source changelog, which for `members` and `member_of_groups` holds the display label read during the request and the HFID the loaded source node holds; the node mutations pass none.
- Candidates for the same ID are merged by the precedence above. Order is the order of first appearance.

### `SelectedReportFields` (new, frozen dataclass, `backend/infrahub/graphql/mutations/report.py`)

| Field | Type | Meaning |
|-------|------|---------|
| `action` | `bool` | the request selects `action` |
| `affected_nodes` | `bool` | the request selects `affected_nodes` |

Built by the pure function `selected_report_fields(fields: Mapping[str, Any]) -> SelectedReportFields` from the payload fields that `infrahub.graphql.field_extractor.extract_graphql_fields(info)` returns. An aliased field, a field inside an inline fragment and a field inside a named fragment count as selected.

### `RequestedNodeOutcome` (new, enum, `backend/infrahub/graphql/mutations/report.py`)

CREATED, UPDATED, UNCHANGED: what happened to the requested node. The mutation derives it as in "Action of the requested node" below. Delete passes none.

### `MutationReport` (new, frozen dataclass, `backend/infrahub/graphql/mutations/report.py`)

| Field | Type | Meaning |
|-------|------|---------|
| `action` | `RequestedNodeOutcome \| None` | null when `action` is not selected or the mutation is a delete |
| `affected_nodes` | `list[AffectedNode] \| None` | null when `affected_nodes` is not selected; `[]` when it is selected and the events were not built |

### `MutationReporter` (new, `backend/infrahub/graphql/mutations/report.py`)

Component with one collaborator, `affected_nodes_source: AffectedNodesSource`, passed to `__init__`, and one entry method:

```text
report(selected: SelectedReportFields, outcome: RequestedNodeOutcome | None, events: Sequence[InfrahubEvent] | None, known_changelogs: Sequence[NodeChangelog]) -> MutationReport
```

- `action` is `outcome` when `selected.action`, else null.
- `affected_nodes` calls `affected_nodes_source.build(events, known_changelogs)` only when `selected.affected_nodes` and `events` is not `None`. When `selected.affected_nodes` and `events` is `None`, it is `[]` and the source is not called. When `affected_nodes` is not selected, it is null and the source is not called.
- Each mutation builds one reporter at the top of its `mutate`, with `AffectedNodesBuilder()` as the source, and copies the report onto its payload through `backend/infrahub/graphql/types/mutation_report.py`.

### Changed functions

| Function | Change |
|----------|--------|
| `graphql/mutations/main.py::build_node_mutation_events` (new) | holds today's building logic of `emit_node_mutation_events` and returns `list[InfrahubEvent] \| None`: `None` when the events are not built (no account session, background or service), `[]` when neither the requested node nor a recorded node has changes, otherwise the events built |
| `graphql/mutations/main.py::emit_node_mutation_events` | keeps its signature and `None` return: build, then send. Its only remaining caller is `resource_manager/ip_pools.py` |
| `graphql/mutations/main.py::InfrahubMutationMixin.mutate` | builds the events, sends them, and copies the report from `MutationReporter` onto the payload instance (`action` not on delete) |
| `graphql/mutations/relationship.py::RelationshipAdd.mutate`, `RelationshipRemove.mutate` | event building moves into a function per mutation that returns `list[InfrahubEvent] \| None`; the mutation sends the events, then copies the report from `MutationReporter`; for `members` and `member_of_groups`, when `affected_nodes` is selected, the source changelog takes `source.get_materialized_hfid()` and is passed as a known changelog |
| `graphql/mutations/display_label.py`, `hfid.py`, `computed_attribute.py` | copy `action` from `MutationReporter`, called with no events |
| `graphql/manager.py::generate_graphql_mutation_create`, `generate_graphql_mutation_update`, `generate_graphql_mutation_delete` | add the new payload fields |

### Action of the requested node

The mutation passes this outcome to `MutationReporter`, which returns it as `action` only when the request selects `action`.

| Mutation | `action` |
|----------|----------|
| Create | CREATED |
| Update | UPDATED when the requested node's changelog has changes, else UNCHANGED |
| Upsert | CREATED when the upsert created the node, else as Update |
| `RelationshipAdd`, `RelationshipRemove` | UPDATED when the source changelog has changes, else UNCHANGED |
| `UpdateDisplayLabel`, `UpdateHFID`, `UpdateComputedAttribute` | UPDATED when the new value differs from the stored one, else UNCHANGED |
| Delete | no field |

## GraphQL

See [contracts/graphql.md](contracts/graphql.md): enum `InfrahubNodeMutationAction`, type `InfrahubAffectedNode`, and the new payload fields.

## SDK (`python_sdk`)

See [contracts/sdk.md](contracts/sdk.md).

| Class | Fields | Notes |
|-------|--------|-------|
| `NodeMutationAction` (enum) | CREATED, UPDATED, DELETED, UNCHANGED | values match the GraphQL enum |
| `AffectedNode` | `id`, `kind`, `action`, `display_label`, `hfid` | `display_label` and `hfid` can be `None` |
| `MutationResult` (base) | `affected_nodes: list[AffectedNode]` | the server never returns null for it (research R5) |
| `SaveResult(MutationResult)` | `outcome: NodeMutationAction` | CREATED, UPDATED or UNCHANGED |
| `DeleteResult(MutationResult)` | none | |
