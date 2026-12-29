# Research: Report What a Mutation Changed

Feature: [spec.md](spec.md). Design document (status Approved): [INFP-717 · Report what a mutation changed](https://app.notion.com/p/opsmill/INFP-717-Report-what-a-mutation-changed-421228b8302581b9b599e26d2d227a4c). Where the spec and the design document differ, the spec applies. Decision D2 of the design document is wrong about group membership events; R3 records what the code does.

Each section gives what the code does today, then the decision. Code locations name the module and the symbol.

## R1. How node mutations and relationship mutations build their events

**Node mutations** (create, update, upsert, delete, for every node kind and for the profile, account, proposed change and repository subclasses):

- Every node mutation runs `backend/infrahub/graphql/mutations/main.py::InfrahubMutationMixin.mutate`. The subclasses override only `mutate_create`, `mutate_update`, `mutate_upsert`, `mutate_delete` or `_call_mutate_update`, never `mutate`.
- `mutate` calls `main.py::emit_node_mutation_events`, which returns early when the context has no `background`, `account_session` or `service`, or when neither the requested node nor a recorded node has changes. Otherwise it calls `backend/infrahub/events/generator.py::generate_node_mutation_events` and adds one background task per event. It returns nothing.
- `generate_node_mutation_events` returns, in this order:
  1. the event of the requested node (`NodeCreatedEvent`, `NodeUpdatedEvent` or `NodeDeletedEvent`), when its changelog has changes;
  2. one `NodeDeletedEvent` per node removed by cascade delete;
  3. one `NodeUpdatedEvent` per secondary changelog (a peer whose reciprocal relationship changed), except peers deleted in the same request and peers whose own recorded changelog already holds the change;
  4. one event per recorded node (template components and pool allocations, from `backend/infrahub/core/mutation_context.py::NodeMutationContext`), with the action it was recorded with;
  5. group membership events derived from all of the above by `backend/infrahub/groups/parsers.py::GroupNodeMutationParser.group_events_from_node_actions`;
  6. proposed change thread events, for thread kinds only.
- The secondary changelogs come from `RelationshipChangelogGetter.get_changelogs`, which also fills the HFID of the requested node's changelog in place when the node did not hold it.

**Relationship mutations** (`backend/infrahub/graphql/mutations/relationship.py`):

- `RelationshipAdd.mutate` builds a `NodeChangelog` for the source node, adds one relationship entry per peer it saves, and calls `_emit_relationship_add_events`. `RelationshipRemove.mutate` does the same with an inline block.
- Both return without events when the context has no `background`, `account_session` or `service`, or when the source changelog has no changes.
- For `members` on a group (`GroupUpdateType.MEMBERS`), they build one `GroupMemberAddedEvent` or `GroupMemberRemovedEvent` for the group, naming the peers whose membership changed. For `member_of_groups` (`GroupUpdateType.MEMBER_OF_GROUPS`), they build one such event per group, naming the source node. No node event is built in either case.
- Otherwise they build a `NodeUpdatedEvent` for the source and one per secondary changelog from `build_relationship_changelog_getter(...).get_changelogs`.

**Override mutations**: `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` build and send one `NodeUpdatedEvent` only when the new value differs from the stored one (`display_label.py::UpdateDisplayLabel.mutate`, and the same shape in `hfid.py` and `computed_attribute.py`).

**Decision: build, send and report as three separate steps on both paths.**

- **Build**: `main.py` gets `build_node_mutation_events`, which holds today's building logic of `emit_node_mutation_events` (both early returns, the trace span, the call to `generate_node_mutation_events`) and returns `list[InfrahubEvent] | None`. `None` means it did not build the events because the context has no account session, background or service. An empty list means the events were built and nothing changed. The relationship mutations move their event building into one function per mutation that returns the same type. The building logic and the order of events stay as they are.
- **Send**: the mutation adds one background task per returned event, as today. `emit_node_mutation_events` keeps its signature and its `None` return, and becomes build, then send, so its other caller, `resource_manager/ip_pools.py`, does not change.
- **Report**: a new component, `MutationReporter` (`backend/infrahub/graphql/mutations/report.py`), assembles the report. It receives an `AffectedNodesSource` (a `Protocol` with `build(events, known_changelogs)`) in its constructor; production passes `AffectedNodesBuilder`, unit tests pass a recording double. Its one entry method takes:
  - the selected fields;
  - the outcome of the requested node (CREATED, UPDATED, UNCHANGED, or none for delete), which the mutation derives from facts it already holds (R8);
  - the returned events, or `None`;
  - the known changelogs.
  It returns a `MutationReport` with `action` and `affected_nodes`: `action` is set only when the request selects `action`; the source is called only when the request selects `affected_nodes` and the events were built; `affected_nodes` is `[]` when the request selects it and the events were not built, and null when the request does not select it (FR-007).
- **Selection**: the mutation reads the selection with `backend/infrahub/graphql/field_extractor.py::extract_graphql_fields(info)`, which `InfrahubMutationMixin.mutate_update_to_graphql` already calls, and passes it to the pure function `selected_report_fields` in `report.py`. `extract_graphql_fields` keys fields by their name, not their alias, and merges inline fragments and named fragments into the enclosing level, so an aliased field or a field inside either kind of fragment counts as selected. `infrahub_sdk.utils.extract_fields_first_node`, which `build_graphql_response` calls, is not used: it ignores named fragments, so a request that selects `affected_nodes` through a named fragment would get null.
- `AffectedNodesBuilder` (`backend/infrahub/events/affected_nodes.py`) is pure and reads no database. It turns the events into the list of affected nodes.
- Each mutation builds the reporter once at the top of its `mutate` and copies the `MutationReport` onto the payload instance it returns, through the mapping in `backend/infrahub/graphql/types/mutation_report.py`.
- For `members` and `member_of_groups`, the relationship mutation sets the source changelog's HFID (R3) only when `affected_nodes` is selected, because only the list reads it.

**Rationale**: the list is derived from the same objects that are sent, so the response and the event stream cannot disagree (FR-003, SC-002), and no query is added (FR-007).

**Alternatives considered**:

- Each mutation reads the selection, sets `action` and calls `AffectedNodesBuilder` itself. Rejected: the same branching would repeat in six mutations, and the rule that the list is not built when it is not selected could be tested only by observing a mutation from outside, which shows no difference.
- Record each event into a context variable as it is sent, like `NodeMutationContext`. Rejected: the relationship mutations send group events from several places, and an ambient collector hides which code adds to the list.
- Rebuild the list from the changelogs, without the events. Rejected: it duplicates the filtering rules of `generate_node_mutation_events` (deleted peers, recorded changelogs that already hold a change) and can drift from them.

## R2. Labels on the deletion events of nodes removed by cascade delete

**Expected**: the stored display label and a null HFID.

**Found**: the stored display label, and the **stored HFID** when the kind defines one. The HFID is null only for a kind without an HFID, or when no HFID is stored for the node.

- `backend/infrahub/core/manager.py::NodeManager.delete` loads the cascaded nodes with `NodeManager.get_many(db, ids, branch, at)`, with no `fields` argument.
- `get_many` runs `NodeListGetAttributeQuery` with `fields=None`. Its filter is `a.name IN $field_names OR size($field_names) = 0`, so it reads every attribute vertex of the node, including the stored `human_friendly_id` and `display_label` attributes.
- `backend/infrahub/core/node/__init__.py::Node.load` turns the `human_friendly_id` and `display_label` values into the node's HFID and display label objects.
- `Node.delete` calls `Node._set_changelog_labels`, which puts `get_materialized_hfid()` and `get_display_label()` on the changelog of the deleted node.
- `generate_node_mutation_events` builds the `NodeDeletedEvent` of each cascaded node from that changelog, and does not call `enrich()` on it. What the changelog skips is the labels of its relationship peers (`peer_display_label`, `peer_hfid`), not the node's own labels.
- The secondary changelogs built for cascaded nodes have the placeholder display label `n/a` and no HFID (`backend/tests/component/core/changelog/test_enrichment.py::test_unresolvable_peer_falls_back_to_placeholder`). The generator drops those secondaries for nodes in the deleted set, so they never reach an event.

**Decision**: the list entry of a cascaded node takes `display_label` and `hfid` from its own delete changelog, as every other entry does. The Part 2 test asserts the stored HFID for a cascaded kind that defines an HFID, and null for a cascaded kind without one.

**Spec impact**: the spec first stated that a cascaded node can have `hfid` null because its event skips enrichment, and the FR-004 test expected `hfid` null for the cascaded interfaces. Both held only for a kind without an HFID. The edge case and the FR-004 test in spec.md now state the stored HFID, and null for a kind without one.

## R3. Group membership events during node mutations, and one entry per node

The design document's D2 says only `RelationshipAdd` and `RelationshipRemove` emit group membership events. The code derives them in node mutations too: `GroupNodeMutationParser._get_applicable_events` selects every node event whose kind inherits from `CoreGroup` and whose changelog has a cardinality-many `members` change, whatever built that event (the requested node, a cascade delete, a secondary changelog or a recorded node).

**How the events overlap in node mutations**:

- **The group**: a group membership event is always derived from a node event of that group, so the group already has an entry with the action of that node event (CREATED, UPDATED or DELETED). The group membership event adds nothing for it.
- **The members**: each member named in a group membership event usually has its own node event too:
  - the member is the requested node (for example a node created with `member_of_groups`);
  - the member has a secondary changelog, because `members` and `member_of_groups` are the two sides of one relationship.
- **Members with no node event**: the members of a group removed by cascade delete. The generator builds secondary changelogs only from the requested node's changelog, so the members of a cascaded group get no `NodeUpdatedEvent`. The `GroupMemberRemovedEvent` derived from the cascaded group's `NodeDeletedEvent` is then the only event that names them. Their entries come from the group membership event, with action UPDATED and null labels.
- **Members also deleted in the request**: a member removed by the same cascade has a `NodeDeletedEvent`, so its entry is DELETED.

**How the events overlap in relationship mutations**: for `members` and `member_of_groups` no node event is built, so the group membership events are the only source. `RelationshipAdd` on `members` lists the group and each added member. `RelationshipAdd` on `member_of_groups` lists the source node and each group it joined. All entries have action UPDATED.

**Delete derives group membership events too**: deleting a member builds a secondary changelog for the group's `members` side, so the group gets a `NodeUpdatedEvent` and a `GroupMemberRemovedEvent` derived from it; deleting a group derives a `GroupMemberRemovedEvent` from the group's `NodeDeletedEvent`.

**One list per mutation**: a GraphQL document can hold several mutations. Each mutation returns the events it built itself, so each list holds only that mutation's events.

**Precedence is needed, not "first entry wins"**: one node can have two node events in one request. `test_node_mutation_events.py::test_a_created_node_saved_before_its_link_keeps_the_update_derived_from_that_link` shows a recorded node with a `NodeCreatedEvent` and a `NodeUpdatedEvent` from a secondary changelog. The secondary events come before the recorded events in the returned list, so keeping the first entry would report a created node as UPDATED.

**Decision**: `AffectedNodesBuilder` keeps one entry per node ID:

- the action is the strongest action among the node's events: DELETED, then CREATED, then UPDATED;
- a group membership event contributes UPDATED for the group and for each member it names;
- `display_label` and `hfid` come from a node event of the action kept; when only group membership events name the node, both are null;
- entries keep the order in which their node first appears in the events (FR-005).

A deleted group keeps DELETED, because DELETED is the strongest action.

**Labels of the source node in a group relationship mutation**: `RelationshipAdd` and `RelationshipRemove` on `members` or `member_of_groups` build no node event, so the source node's entry would have null labels although the mutation already read the source display label for its changelog. `_enrich_emitted_changelog` skips the group cases, so that changelog holds no HFID.

- For the group cases, the relationship mutation sets the source changelog's `hfid` from `source.get_materialized_hfid()`, the HFID the loaded node holds. This reads no database.
- The relationship mutation passes the source changelog to `AffectedNodesBuilder`, which uses its `display_label` and `hfid` for the source entry.
- The labels of the other entries built from group membership events stay null, as the spec edge case states: the members on `members`, the groups on `member_of_groups`.

**Alternatives considered**: keeping the first entry, as the event order suggests. Rejected because of the created-and-updated case above.

## R4. FR-008: re-sending `from_pool` for an attribute the same pool tracks

**Question**: upsert the same node twice from new SDK node objects that use `from_pool` on an attribute. Does the second run draw no new value and record no change?

**Reading of the code, for a kind with an HFID**:

1. The SDK `InfrahubNode.create(allow_upsert=True)` sends the `Upsert` mutation without `hfid` (`exclude_hfid=True`), and an attribute with `from_pool` without its value.
2. `InfrahubMutationMixin.mutate_upsert` finds no `id` and no `hfid`, so it calls `mutate_create`.
3. `backend/infrahub/core/node/create.py::create_node` opens a transaction, and `_do_create_node` calls `new_from_fields`, which draws a number through the pool applier inside that transaction. The constraint check then raises `HFIDViolatedError`, and the transaction rolls back with the draw.
4. `mutate_upsert` catches `HFIDViolatedError`, loads the existing node with `MetadataOptions.TRACKING_POOL`, and calls `_call_mutate_update`.
5. `backend/infrahub/pools/attribute_pool_applier.py::AttributePoolApplier.apply` reads the pool that tracks the attribute. `backend/infrahub/pools/intent.py::FromPoolIntentResolver.resolve` returns `NO_OP` when `from_pool` is sent alone and names the pool that already tracks the attribute.
6. The attribute value does not change, so the update records no change and emits no event.

For a kind without an HFID but with a `default_filter`, step 2 finds the node through `MutationNodeGetterByDefaultFilter` and goes to step 5 directly.

**Finding**: FR-008 holds by reading, on both paths. The test is still needed: steps 3 and 4 rely on the rollback to undo the draw, and only a test that reads the pool's allocations after the second run shows that no number was used.

**Decision**: Part 1 includes the FR-008 test: two upserts from two new SDK node objects with `from_pool` on a Number attribute, asserting UNCHANGED on the second, the same value, and an unchanged count of numbers the pool has allocated. If it fails, the spec's rule applies: a small fix in this feature, or a documented limitation and a separate bug.

## R5. Delivery: one implementation run, one pull request per repository

All three parts are implemented in one run, with one pull request in the SDK repository and one in the Infrahub repository. The SDK pull request merges first; the Infrahub pull request updates the `python_sdk` pointer after it. The three parts set the order of work within the run. No merged build holds Part 1 without Parts 2 and 3.

**Constraint found while reading**: with `report_changes=True` the SDK selects `action` and `affected_nodes`. A server whose schema lacks `affected_nodes` rejects the whole request at validation (D9). Both fields arrive in the same Infrahub pull request, so this constraint holds without an intermediate state.

**Decision**: `SaveResult` and `DeleteResult` have their final type from the start: `affected_nodes: list[AffectedNode]`.

- The GraphQL field `affected_nodes` is non-null. When the request built no events, which happens only for internal code that runs a mutation without an account session, the server returns `[]`.
- Reversed decision: the plan first kept the field nullable, with null for a request that built no events, and had the SDK raise an error on null. The user reversed it: the field is non-null, the server returns `[]`, and the SDK has no special handling.
- The SDK change targets the SDK branch `infrahub-develop`, which ships with the next Infrahub release. The minimum server version is Infrahub 1.13.0.

**Alternatives considered**, for a delivery in separate pull requests per part, which no longer applies:

- `affected_nodes` empty until the server builds the list. Rejected: it would report false data.
- `affected_nodes` typed `list[AffectedNode] | None` until Part 3, then narrowed. Not needed when the parts merge together.
- `SaveResult` only from Part 3. Not needed for the same reason.

**Order within the run**: Part 1 adds the whole GraphQL contract, `action` and the SDK result types; Part 2 fills `affected_nodes` on delete; Part 3 fills it on the other mutations. Between parts, on the working branch only, `affected_nodes` returns null where its part has not landed yet; the SDK tests that read the list run after Part 3.

## R6. SC-002: how tests capture the events of one request

**Existing pattern**: `backend/tests/component/graphql/mutations/test_group_event_collection.py` builds `InfrahubServices.new(event=MemoryInfrahubEvent())` (`backend/tests/adapters/event.py`), calls `prepare_graphql_params(db, branch, service, account_session)`, runs one mutation with `tests.helpers.graphql.graphql`, then awaits `gql_params.context.background()` and reads `memory_event.events`.

- `prepare_graphql_params` builds a new context, so its `background` holds the tasks of that one request only. The override mutations send their event directly to the service, so it is in `memory_event.events` without the background step.
- A new `MemoryInfrahubEvent` per request keeps the events of one request apart from those of the fixtures.

**Decision**: a test helper `tests/helpers/affected_nodes.py::run_mutation_and_capture` runs one mutation with a new `MemoryInfrahubEvent`, runs the background tasks, and returns the response data and the captured events. A second helper `expected_entries_from_events` reduces the captured events to a set of `(node_id, action)` pairs. It applies the rules of FR-003 independently of `AffectedNodesBuilder`: a node event gives its action, a group membership event gives UPDATED for the group and each member, and one pair is kept per node by the DELETED, CREATED, UPDATED precedence. Each SC-002 test asserts that this set equals the set of `(id, action)` pairs in the response, and also pins the literal expected set for the scenario, so a bug shared by both sides still fails.

**Alternatives considered**: a `Recording` event adapter that groups events by `request_id`. Rejected: the relationship mutations build their events without a `request_id`, and the per-request context already separates them.

## R7. SC-004: measuring that a request without the new fields runs the same number of queries

**Existing tool**: `backend/tests/helpers/db_query_counter.py::CountingInfrahubDatabase` counts executed queries by name (`query_counts`, a `Counter[str]`), shares the counts with its sessions and transactions, and is already used in component tests such as `backend/tests/component/core/test_node.py`.

**Decision**:

- A component test per mutation in scope (create, update, upsert as create and as update, delete with cascade, `RelationshipAdd`, `RelationshipRemove`) builds `prepare_graphql_params` on `CountingInfrahubDatabase.from_db(db)`, runs the mutation once without the new fields and once, on an identical new data set, with `action` and `affected_nodes`, and asserts the two `query_counts` counters are equal.
- The events are built in both cases, as today, and the list is built in memory from them only when `affected_nodes` is selected (R1), so the counts without the new fields equal today's counts. To show this holds against the code before the change, the same test body (without the new fields) runs once on the parent commit during implementation, and the PR description records that its counter equals the counter on the feature branch. A test cannot run the previous code, so this comparison is a recorded measurement, not an assertion in the suite.
- Background tasks are awaited before the counts are read, and the event adapter is `MemoryInfrahubEvent`, which runs no query.

**Alternatives considered**: a query benchmark in `tests/query_benchmark/`. Rejected: a benchmark measures time and the requirement is a count.

## R8. Smaller findings used by the design

- **Payload types are generated per kind**: `backend/infrahub/graphql/manager.py::GraphQLSchemaManager.generate_graphql_mutation_create` (also used for `Upsert`), `generate_graphql_mutation_update` and `generate_graphql_mutation_delete` build the payload attributes `ok` and `object`. The new fields are added there, so every node kind and every mutation subclass gets them.
- **Action of the requested node**: create is always CREATED; update is UPDATED when `obj.node_changelog.has_changes`, else UNCHANGED; upsert is CREATED when `UpsertResult.created`, else as update. `RelationshipAdd` and `RelationshipRemove` are UPDATED when the source changelog has changes. The override mutations are UPDATED when the value differs. None of these needs the events, so `action` is set also when the events are not built. The mutation passes this outcome to `MutationReporter`, which sets `action` only when the request selects it (R1).
- **Placeholder label**: `n/a` is set for unresolved peers in the secondary changelogs (`backend/infrahub/core/changelog/enrichment.py::PLACEHOLDER_LABELS`). `AffectedNodesBuilder` maps it to null. The placeholder is the plain text `n/a`, so a node whose real display label is `n/a` is also reported as null; the spec lists this as a known limitation.
- **Empty display label**: `Node.get_display_label` returns `""` when the stored label is empty, and the changelog holds that value. The list reports it as `""`, the value the events carry.
- **Internal enum**: `backend/infrahub/core/constants/__init__.py::MutationAction` has CREATED, DELETED, UPDATED and UNDEFINED, with lowercase values used in events. The GraphQL enum is separate, and the payload maps to it.
- **SDK**: `InfrahubNode._generate_mutation_query` builds `{"ok": None, "object": {...}}`; `delete` selects `{"ok": None}`. `InfrahubBatch.add(task=..., **kwargs)` passes keyword arguments to the task and yields `(node, result)`, so `report_changes=True` reaches each save and its result is returned (FR-013).

## R9. Permissions on the listed nodes

**Found**: `backend/infrahub/graphql/auth/query_permission_checker/object_permission_checker.py::ObjectPermissionChecker` derives the required object permissions from the node kinds in the request's selection: `view` for each kind it reads, and the mutation's action for the kinds in a mutation (`backend/infrahub/graphql/analyzer.py::kind_action_map`). `InfrahubAffectedNode` is not a node kind, so the checker does not see the kinds of the listed nodes. A caller can receive the `id`, `kind`, `display_label` and `hfid` of a peer, a node removed by cascade delete or a template component whose kind they have no `view` permission on.

**Decision**: the list adds no permission check and no filtering.

- The list reports what the request changed, and it mirrors the events of the same request, which already carry these nodes. Whether the caller may change those nodes is decided by the mutation's permission checks; a mutation that changes a node the caller may not change is a defect there, not in the report.
- Filtering would not need a database query: the permissions of the request are already loaded in `graphql_context.active_permissions`. FR-007 does not decide this question, because it covers only requests that do not select the list. The reason to reject filtering is the first point.
- Consequence, stated in the spec's Constitution VI line: a caller can receive the `id`, `kind`, `display_label` and `hfid` of nodes whose kind they cannot view.

**Alternatives considered**:

- Leave out entries for kinds the caller cannot view, using the permissions loaded for the request. Rejected: the report would then act as a permission control and would no longer match the events.
- Keep those entries with null labels. Rejected for the same reason.

## R10. IP prefix and IP address mutations

**Found**:

- `backend/infrahub/graphql/mutations/ipam.py::InfrahubIPAddressMutation.mutate_create` and `InfrahubIPPrefixMutation.mutate_create` create the node with `create_node`, then call `IpamReconciler.reconcile`, and return the node that `reconcile` returns. `reconcile` (`backend/infrahub/core/ipam/reconciler.py`) loads the node and its current and calculated parents and children again with `NodeManager.get_many`, always saves its own copy of the requested node (`update_node`), saves the nodes it moves under a new parent, and returns its copy of the requested node.
- `InfrahubMutationMixin.mutate` builds the events from that copy, whose changelog holds only what `reconcile` set: `parent` and `is_top_level` for a prefix, `ip_prefix` for an address (`reconciler.py::IpamReconciler._update_node_parent`). As a result:
  - creating an IP address that no prefix contains sends no event, because the copy holds no changes;
  - the created event of other IPAM creates holds only those fields, not the ones set at creation;
  - `create_node` attaches the mutation context to its own node (`backend/infrahub/core/node/create.py`), while `mutate` reads it from the copy, so template components, pool allocations and group memberships set at creation get no events;
  - the nodes `reconcile` moves are not recorded on the requested node, so they and their old and new parents get no events, on create, update and IP prefix delete.
- A fix needs the reconciler's changes merged into the created node's changelog, which no function does today, and building the events from the create changelog adds a peer-label query to IPAM creates whether or not the new fields are selected.

**Decision** (option B, chosen by the user on 2026-12-15): IPAM mutations keep their events as they are, and the list reports those events. The gaps are a known limitation in the spec and a separate bug. Once that bug is fixed, the list is complete with no change to this feature. A component test pins the current report of an IP address create with no containing prefix: `action` CREATED and `affected_nodes` `[]`.

**Alternatives considered**:

- Fix the IPAM events in this feature (option A). First chosen, then rejected after review: the fix needs new changelog-merge code, changes the events every webhook receives for IPAM mutations, and adds a query that FR-007 and SC-004 do not allow.
