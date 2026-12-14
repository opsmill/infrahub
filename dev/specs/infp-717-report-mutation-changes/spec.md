# Feature Specification: Report What a Mutation Changed

**Feature Branch**: `feat-mutation-idempotency-markers-ifc-3721`

**Created**: 2026-12-14

**Status**: Draft

**Jira**: [INFP-717](https://opsmill.atlassian.net/browse/INFP-717), under epic IFC-3721

**Input**: User description: *"Report what a mutation changed."* The decisions come from the approved engineering design document [INFP-717 · Report what a mutation changed](https://app.notion.com/p/opsmill/INFP-717-Report-what-a-mutation-changed-421228b8302581b9b599e26d2d227a4c), which defines decisions D1 to D11. The Jira text still describes the earlier `changed` and `created` markers; the design document replaces them.

## Summary

Automation authors who run Infrahub as a reconciliation target cannot tell a run that changed nothing from a run that changed everything. A mutation returns only `ok` (and `object` for create, update and upsert), so the caller must read every node again and compare, or treat every write as a change. A delete cannot report the nodes it removed by cascade delete or the peers it updated.

With this feature, a mutation reports what happened to the requested node and lists the other nodes the request changed, in the mutation response itself. Callers who do not request the report receive the same response, the same SDK return values and the same number of database queries as today.

The minimum server version for `report_changes` is Infrahub 1.13.0.

## Users and Value

- **Users**: automation authors who run Infrahub as a reconciliation target. This includes SDK scripts, generators, and Ansible- or Terraform-style syncs that send the same desired state on every run.
- **Problem today**: mutations return only `ok` (and `object`). To report what happened, the caller must read every node again and compare, or treat every write as a change. A delete cannot report the nodes it removed by cascade delete or the peers it updated.
- **Target outcome**: the caller reads what happened from the mutation response, with no extra query.

## User Scenarios & Testing *(mandatory)*

All three user stories belong to one specification and are implemented in one run, with one pull request in the SDK repository and one in the Infrahub repository. The SDK pull request merges first; the Infrahub pull request updates the `python_sdk` pointer after it. Within the run, the work follows the order of the design document's three parts:

- Part 1: the `action` field and the SDK `report_changes` parameter (User Story 1).
- Part 2: the list of affected nodes on node delete (User Story 2).
- Part 3: the list of affected nodes on node create, update and upsert, and on `RelationshipAdd` and `RelationshipRemove` (User Story 3).

### User Story 1 - Report the outcome of each save (Priority: P1)

A sync script calls `save(allow_upsert=True, report_changes=True)` on each node and reads `outcome` from the result.

**Why this priority**: a sync run needs to know, for each node, whether it created, updated or left the node as it was. This is the main reason for the feature.

**Independent Test**: upsert the same node twice through the SDK with `report_changes=True` and compare the two outcomes. Scenario 4 tests the same behavior through the GraphQL API alone.

**Acceptance Scenarios**:

1. **Given** a node that already exists with the same data, **When** the script upserts it with `report_changes=True`, **Then** the result has `outcome` UNCHANGED, `affected_nodes` is empty, and no node mutation event is emitted.
2. **Given** a node that does not exist, **When** the script upserts it, **Then** `outcome` is CREATED.
3. **Given** an existing node and a payload with a new description, **When** the script upserts it, **Then** `outcome` is UPDATED.
4. **Given** a GraphQL client that does not use the SDK, **When** it sends the same node upsert mutation twice and selects `action`, **Then** the first response has `action` CREATED and the second has `action` UNCHANGED.

---

### User Story 2 - List the nodes a delete changed (Priority: P2)

A caller deletes a node with `report_changes=True` and receives each node for which the delete emits a node mutation event: the nodes it removed and the peers it updated.

**Why this priority**: a delete can remove and update other nodes, and today the caller has no way to learn which ones.

**Independent Test**: delete a device that has interfaces removed by cascade delete and a site with a reciprocal relationship, then compare the list with the emitted events.

**Acceptance Scenarios**:

1. **Given** a device whose interfaces are removed by cascade delete, and a site whose schema declares the relationship back to the device, **When** the caller deletes the device, **Then** the list holds the device and each interface with action DELETED, and the site with action UPDATED.

---

### User Story 3 - List the nodes a create, update, upsert or relationship change affected (Priority: P3)

A caller creates or updates a node, or adds or removes a relationship, and receives the peers and template components that changed too.

**Why this priority**: it completes the report for the remaining mutations, so a caller can rely on the list for every mutation in scope.

**Independent Test**: run each scenario below and compare the list with the emitted events.

**Acceptance Scenarios**:

1. **Given** a device template with interface components, **When** the caller upserts a new device from that template, **Then** the list holds the device and each interface with action CREATED, and each peer whose reciprocal relationship changed with action UPDATED.
2. **Given** a device that already has the tags `edge` and `production`, **When** the caller sends `RelationshipAdd` for both tags again, **Then** `action` is UNCHANGED and the list is empty.
3. **Given** a group, **When** the caller adds two devices to its `members` with `RelationshipAdd`, **Then** `action` is UPDATED and the list holds the group and both devices with action UPDATED.

---

### Edge Cases

- A delete of a node that does not exist fails with a node-not-found error, as today, and returns no list.
- A node removed by cascade delete has the `display_label` and `hfid` stored for it, because Infrahub loads the node with all its attributes before it deletes it. `hfid` is null when the node's kind defines no HFID.
- Where the node changelog holds the placeholder `n/a` as a display label, the list entry has `display_label` null. Infrahub uses this placeholder for a peer whose labels could not be loaded.
- A node listed only because of a group membership event has `display_label` and `hfid` null, because the event carries only the `id` and `kind` of the group and of each member. The requested node keeps the display label Infrahub read for it during the request, and the HFID it holds.
  - `RelationshipAdd` and `RelationshipRemove` on `members`: the group has labels, the members have none.
  - `RelationshipAdd` and `RelationshipRemove` on `member_of_groups`: the requested node has labels, the groups have none.
  - Node delete: the members of a group removed by cascade delete have no labels.
- A delete lists peers only through the relationships of the deleted node itself. Peers of nodes removed by cascade delete are not listed. A peer is listed only if its schema declares the relationship back to the deleted node, because only then is an event emitted for it.
- Internal code that runs a node mutation, `RelationshipAdd` or `RelationshipRemove` without an account session emits no events, so it gets no list. `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` do not run at all without an account session. This does not affect API or SDK callers.
- Profile changes applied asynchronously to other nodes are not listed. Profile values applied during the request itself count toward `action`. This answers Guillaume's comment on the design document.
- A `RelationshipAdd` on the `profiles` relationship applies the profiles again on every request. When all listed profiles are already attached, the request still records a change and reports UPDATED if a profile-sourced value on the node differs from its profile, for example before an asynchronous profile refresh has run.
- A `RelationshipAdd` that re-sends an entry with `from_pool` resolves that entry again, so it can allocate a resource although the other peers are already attached.
- `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` get `action` but no list. They report UPDATED only when the value differs, which matches when they emit their event today.
- IP pool allocation gets neither field.
- A large cascade delete returns a long list, with no limit and no pagination.
- Sending `from_pool` alone for an attribute is refused with an error, as today, when the attribute holds a value that is not the schema default and that the same pool does not track: either no pool tracks it, or a different pool does. When the held value is the schema default, a new number is drawn. This feature does not change either behavior.
- Pool-backed attributes are covered by FR-008. If its test fails, a small fix goes into this feature; otherwise it becomes a documented limitation and a separate bug.
- A relationship that uses `from_pool` on a node kind without an HFID draws a new resource on every upsert and reports UPDATED. Relationship allocation is idempotent only through an identifier: either one the caller sends in `from_pool`, or one built from the node's HFID and the relationship name. This is existing behavior, which the report now makes visible; this feature does not change it.

### Known Limitations

- Template components and resources allocated from a pool during a create are recorded and listed with action CREATED. A node update, and the update path of an upsert, do not record them. So when a relationship `from_pool` allocates a new resource during an update or an upsert of an existing node, the requested node reports UPDATED and the new resource has no CREATED entry in the list.
- A resource that `RelationshipAdd` allocates through `from_pool` has no CREATED entry either. It is listed with action UPDATED only when its schema declares the relationship back to the source node; otherwise it is not listed.
- IP prefix and IP address mutations report what their events hold, and those events are incomplete today (research R10). The list can therefore miss nodes these mutations changed:
  - creating an IP address that no prefix contains emits no event, so the response has `action` CREATED and `affected_nodes` empty;
  - template components, pool allocations and group memberships set when an IP prefix or IP address is created are not listed;
  - prefixes and addresses that a create, an update or an IP prefix delete moves under a new parent are not listed, and neither are their old and new parents.
  Fixing these events is a separate bug. Once the events are complete, the list is complete with no change to this feature.
- A node whose display label is the text `n/a` is listed with `display_label` null, because the list cannot tell it from the placeholder that Infrahub uses for a peer whose labels could not be loaded.

## Requirements *(mandatory)*

### Functional Requirements

#### GraphQL API

- **FR-001**: The payloads of node create, update and upsert, `RelationshipAdd`, `RelationshipRemove`, `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` MUST offer an `action` field with the value CREATED, UPDATED or UNCHANGED for the requested node. Delete has no `action` field.
  - *Test*: select `action` on each mutation and assert the value.
- **FR-002**: `action` MUST be UNCHANGED exactly when the request records no change for the requested node.
  - In every path except group membership through `RelationshipAdd` and `RelationshipRemove`, a recorded change is also the condition under which a node mutation event is emitted for that node.
  - `RelationshipAdd` and `RelationshipRemove` on `members` or `member_of_groups` emit group membership events instead of node events, and still report UPDATED when the membership changed. Node create, update, upsert and delete that change these relationships emit both node events and group membership events. A delete changes them when it removes a group or a member.
  - An upsert that finds an existing node and changes nothing reports UNCHANGED, although the server reports UPDATED internally today.
  - *Test*: send the same update twice; the first returns UPDATED, the second UNCHANGED, and no event is captured for the second. Add two members to a group with `RelationshipAdd`; `action` is UPDATED.
- **FR-003**: The payloads of node create, update, upsert and delete, `RelationshipAdd` and `RelationshipRemove` MUST offer an `affected_nodes` list with one entry for each node that the node mutation events and group membership events of the request name, including the requested node.
  - When one GraphQL document holds several mutations, each mutation's list holds only the nodes named by the events that mutation emits.
  - A group membership event adds the group and each member whose membership changed, with action UPDATED, unless the node already has an entry in the list. The ancestor groups that the event also names are not listed. The list holds at most one entry per node.  - *Test*: compare the list with the events captured for the same request (SC-002).
- **FR-004**: Each entry MUST hold `id`, `kind` and `action` (CREATED, UPDATED or DELETED), plus `display_label` and `hfid`, which can be null. Where the changelog holds the placeholder `n/a`, `display_label` MUST be null.
  - *Test*: in a cascade delete, a removed node whose kind defines an HFID has its stored `hfid`, and a removed node whose kind defines none has `hfid` null. An entry built from a changelog that holds `n/a` has `display_label` null.
- **FR-005**: The list MUST have no size limit. Its order MUST follow the order in which the events are built, and the documentation MUST NOT promise any order.
  - *Test*: list comparisons are made as sets.
- **FR-006**: Every new GraphQL type and enum MUST start with the `Infrahub` prefix, so that no user-defined kind can have the same name.
  - *Test*: a schema that loads kinds with the unprefixed names (`AffectedNode`, `NodeMutationAction`) still builds a valid GraphQL schema.
- **FR-007**: A request that does not select the new fields MUST receive the same response as today and MUST run no extra database queries.
  - The server MUST set `action` only when the request selects `action`, and MUST build `affected_nodes` only when the request selects `affected_nodes`. A request that selects neither does no work for the report beyond what the mutation does today.
  - *Test*: SC-003 and SC-004. Unit tests of the function that reads the selection (a field is selected when the request names it directly, under an alias, inside an inline fragment or inside a named fragment) and of the component that assembles the report (the list is not built when `affected_nodes` is not selected, and `action` is not set when `action` is not selected).
- **FR-008**: Re-sending `from_pool` for an attribute that the same number pool already tracks MUST report UNCHANGED, return an empty list and draw no new value.
  - *Test*: upsert the same node twice from new SDK node objects, as a sync run does; the second run is UNCHANGED and the allocated value is the same. Re-saving the same SDK node object does not send `from_pool` again, so it does not exercise this case.

#### Python SDK

- **FR-009**: `save`, `create`, `update` and `delete` on both the asynchronous and synchronous node classes, and on the node protocols that typed callers use (`infrahub_sdk/protocols_base.py`), MUST accept `report_changes` (default `False`). The return type MUST follow the argument through overloads: `Literal[True]` returns the result, `Literal[False]` returns `None`, `bool` returns the result or `None`.
  - *Test*: a type-checker test of each overload.
- **FR-010**: With `report_changes=False`, the SDK MUST send the same GraphQL request as today and return `None`.
  - *Test*: compare the generated request with today's.
- **FR-011**: With `report_changes=True`, `save`, `create` and `update` MUST return a save result holding `outcome` and `affected_nodes`, and `delete` MUST return a delete result holding `affected_nodes`. Both MUST share a base class that holds `affected_nodes`. `save` MUST keep its current steps after the mutation: updating the group context and the client store.
  - When the server returns null for `affected_nodes`, the SDK MUST first apply the response as it does today (the node's ID, the client store, the group context), and then raise an error whose message says that the mutation was applied. A caller that retries `save` then updates the node instead of creating it again.
  - *Test*: run the User Story 1 and User Story 2 scenarios through the SDK. A response with `affected_nodes` null raises the error and leaves the node with its ID set.
- **FR-012**: With `report_changes=True` against a server older than the minimum version, the SDK MUST send the new fields and raise the GraphQL validation error it receives. The SDK MUST NOT check the server version.
  - *Test*: SC-005.
- **FR-013**: Batched saves MUST return each node's result through the existing batch API when `report_changes=True` is passed.
  - *Test*: a batch of N saves returns N results.
- The SDK MUST NOT offer a client setting that always returns the report. `report_changes` and its overloads are the only way to request it.

#### Documentation

- **FR-014**: The user documentation MUST state:
  - the minimum server version for `report_changes`: Infrahub 1.13.0;
  - that the list has no size limit;
  - that the list order is not guaranteed;
  - that changes made later by asynchronous work are not reported, such as computed attributes, display labels and HFIDs recalculated on related nodes, and profile refreshes;
  - that a save of a node with no local changes still sends the node to the server, so the report makes a sync observable but not faster;
  - the known limitations below.

### Names and Minimum Version

- GraphQL enum for the action: `InfrahubNodeMutationAction`.
- GraphQL type for one entry of the list: `InfrahubAffectedNode`.
- SDK base class that holds `affected_nodes`: `MutationResult`. The save result is `SaveResult` and the delete result is `DeleteResult`.
- The minimum server version for `report_changes` is Infrahub 1.13.0.

### Key Entities

- **Node mutation event** (existing): the source of the list. The list contains one entry for each node the events name, so the response, the event stream and the audit trail cannot disagree.
- **Group membership event** (existing): emitted instead of node events when `RelationshipAdd` or `RelationshipRemove` adds or removes group members, and in addition to node events when a node create, update, upsert or delete changes group membership. Each one adds the group and the changed members to the list, unless they already have an entry.
- **Node changelog** (existing): decides whether the requested node changed, and supplies `display_label` and `hfid`.
- **`InfrahubNodeMutationAction`** (new enum): CREATED, UPDATED, DELETED, UNCHANGED. UNCHANGED appears only in `action`, and DELETED appears only in list entries.
- **`InfrahubAffectedNode`** (new type): one entry of the list.
- **`SaveResult` and `DeleteResult`** (new SDK classes, sharing the base class `MutationResult`): returned only when `report_changes=True`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: When a sync re-runs over N unchanged nodes with `report_changes`, it reports 0 created, 0 updated and 0 affected nodes, using exactly N API calls when the node kind has no relationship allocated from a pool. The SDK reads each resource that a relationship allocates from a pool with one more call, as today.
- **SC-002**: For every mutation in scope, the list holds the same nodes with the same actions as the node mutation events and group membership events emitted for that request, compared as sets of node and action, in 100% of the test cases.
- **SC-003**: A request without the new fields receives the same response as today. An SDK call without `report_changes` sends the same request and returns `None`. The existing backend and SDK test suites pass without changes to their assertions, except the assertions in `backend/tests/component/graphql/test_manager.py` that list the exact fields of a payload, which gain the new fields.
- **SC-004**: A request without the new fields runs the same number of database queries per mutation as today.
- **SC-005**: `report_changes=True` against a server older than the minimum version writes no data in 100% of attempts.

## Constitution Alignment

Checked against `.specify/memory/constitution.md`.

- **I. Schema-Driven Integrity**: no stored data or schema change. Generated files are regenerated, not edited.
- **II. Branch-Safe**: the list comes from the events of the request's branch. Merge behavior is unchanged, because nothing is stored.
- **III. Contracts**: the GraphQL contract is defined in the design document before implementation. The frontend uses the regenerated types.
- **IV. Tests**: component and functional tests on the backend, plus SDK tests. No end-to-end tests, because the web interface does not change.
- **V. Query Performance**: no extra queries (SC-004). For the mutations that return a list, the events are already built during the request and only sent in the background. The server sets `action` and builds the list only when the request selects them (FR-007).
- **VI. Security**: no authentication or authorization change. The list reports every node the request changed and runs no permission check of its own: deciding whether a caller may change a node belongs to the mutation, not to the report. As a result, a caller can receive the `id`, `kind`, `display_label` and `hfid` of nodes whose kind they have no `view` permission on, such as nodes removed by cascade delete. The events of the same request already carry these nodes (research R9). The validation error from an older server names only the missing field.
- **VII. Simplicity**: no new dependency, no SDK version check, no client setting.

## Governance Gates

Gates this feature crosses:

- GraphQL schema modification: additive fields, a new enum and a new type. The design document's status is Approved.
- Public SDK API change: the `report_changes` parameter, overloads and result types.
- Changes in the `python_sdk` submodule: the SDK pull request merges upstream first, and the pointer update lands after it.

Gates this feature does not cross:

- Database schema or migration.
- REST change. Decision D9 rejected an SDK check of the server version, so the schema REST response does not change.
- New dependency.
- New GraphQL mutation or query: only fields on existing payloads.
- CI/CD change.
- Authentication or authorization.

## Decisions Taken Where the Design Document Left a Question Open

- The `Infrahub` prefix on new type and enum names (FR-006).
- List order follows event order, with no order promised to callers (FR-005).
- Pool-backed attributes become a requirement with a test (FR-008).
- No SDK client setting. This answers Wim's comment on the design document.
- IP prefix and IP address mutations keep their events as they are, and the list reports those events; the gaps are a known limitation and a separate bug (research R10).
- One specification for all three user stories, implemented in one run in the order of the design document's three parts, with one pull request per repository.

## Assumptions

- Every API and SDK mutation runs with an account session, so its events are always built.
- The existing batch API already passes keyword arguments to each task and returns each task's result.
- Towncrier fragments go into both repositories. `schema/schema.graphql` and the frontend GraphQL types are regenerated and committed.

## Out of Scope

- Changes made later by asynchronous work: recalculated computed attributes, display labels and HFIDs, and profile refreshes. A request ID to look these up later is a possible follow-up.
- An SDK client setting that always returns the report. It would make the return type depend on configuration, and it would make every save fail against an older server.
- An options object for `report_changes` that selects parts of the report (deferred in decision D8).
- `RecomputeComputedAttribute`: no `action` field and no list.
- Use of the new fields in the web interface. Only the generated frontend types are updated.
- The list on `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` (rejected) and on IP pool allocation (deferred).
- A size limit or pagination for the list.
- Permission checks on the listed nodes. The list includes peers, nodes removed by cascade delete and template components whatever the caller's `view` permission on their kinds. A mutation that changes a node the caller may not change is a defect of the mutation's permission checks, outside this feature.
- Removing deleted nodes from the SDK client store.
- Using the fields in the Ansible modules and in git-sync object imports.
- Changing relationship pool allocation for node kinds without an HFID.
- Recording template components and pool allocations during a node update or the update path of an upsert (see Known Limitations).
- Mutations run through a stored query (`/api/query/{id}`). That endpoint does not send the events of the mutations it runs, and stored queries are meant for reads.
- SDK skipping saves of nodes with no local changes ([INFP-508](https://opsmill.atlassian.net/browse/INFP-508)).

## Sources

- Engineering design document (status Approved): [INFP-717 · Report what a mutation changed](https://app.notion.com/p/opsmill/INFP-717-Report-what-a-mutation-changed-421228b8302581b9b599e26d2d227a4c)
- Jira: [INFP-717](https://opsmill.atlassian.net/browse/INFP-717), under epic IFC-3721
- Out of scope: [INFP-508](https://opsmill.atlassian.net/browse/INFP-508)
