# Research: Owner and source metadata (Community side), storage option E

This file records the design decisions of the plan. Each decision names the code that it builds on, by module and symbol. Paths are relative to `backend/infrahub/` unless they start at the repository root.

Sources of the decisions:

- The spec of this folder, and its sources.
- The option E prototype on the dev VM (spec, "Earlier work on the dev VM"). It is not committed. "Prototype" below means this code.
- The earlier plans and research of `infp-489-ownership-phase-1` and `infp-489-ownership-phase-2`, which used storage option A. Their decisions on the API, the upgrade and the change check do not depend on the storage.
- The code of this worktree, based on release 1.11.12. The prototype is based on a later commit, so graph migration numbers differ.

The Technical Context of the plan has no open "NEEDS CLARIFICATION" item. The open points below are design questions with a proposed answer.

## R-1: Storage structure (option E)

- Decision: store owners as edges and `LineageSet` vertices, as the spec describes in "Storage constraint: option E".
  - `(:Node)-[:HAS_OWNER]->(owner)` for the own owners of a node. `(:Attribute)-[:HAS_OWNER]->(owner)` for the own owners of an attribute, as today.
  - `(:Node)-[:HAS_LINEAGE_SET]->(:LineageSet {identifier, direction})-[:HAS_OWNER]->(owner)` for a relationship field.
  - `(:Node)-[:HAS_TARGET_LINEAGE_SET]->(:LineageSet {attribute?, identifier?, direction?})-[:HAS_OWNER]->(owner)` for the owners that a profile or an object template gives.
  - `-[:HAS_OWNER]->(:NoOwner)` from a node, an attribute or a `LineageSet` for "no owner". Decision of 2026-11-27: this was a separate `HAS_NO_OWNER` edge type before.
  - `-[:HAS_OWNER_SOURCE]->(template)` marks owners copied from an object template.
- The edge types go into `core/constants/database.py::DatabaseEdgeType`. The vertices and edges go into `core/graph/schema.py`, next to `GraphNodeRelationships` and `GraphAttributeRelationships`.
- Rationale: the request asks for one plan for each of options B and E. The team did not choose on 2026-11-09.
- Alternatives considered:
  - Option B: the sibling plan.
  - Option A (a JSON list in a metadata attribute): ruled out on 2026-11-03.
  - Option D (a field vertex in the link path): ruled out on 2026-11-04.
  - Option C: open in the engineering design, not requested.

## R-2: Package and components

- Decision: one package `core/ownership/`, with the split of the prototype:
  - `models.py`: `OwnerState`, `OwnerOrigin`, `HolderKind`, `HolderKey`, `StoredOwnerState`, `StoredNodeOwnership`, `ResolvedOwnership`, `OwnerReference`.
  - `queries.py` and `repository.py`: the Cypher queries and the database access.
  - `resolution.py` and `resolver.py`: the order of sources and the batch read.
  - `writer.py` and `input.py`: writes and input validation.
  - `filter.py`: the owner filter.
- Rationale: `dev/guidelines/backend/component-design.md` asks for one owner for each concern. The prototype already has this split.
- Alternative considered: a top-level package `backend/infrahub/ownership/`, as in the earlier draft. Rejected: the prototype code is under `core/`, and the node layer in `core/` calls it.

## R-3: Resolution of the owners that apply

- Decision: one batch read for each GraphQL request.
  - `core/ownership/repository.py` reads the stored states of the requested nodes, their profiles with priority, and their parents.
  - `core/ownership/resolution.py` applies the order of FR-004 for a node and of FR-005 for a field.
  - The walk to the parents follows the Parent relationship first, then the hierarchy parent (D-3). The prototype stops at `MAX_INHERITANCE_DEPTH = 16`. The spec assumes at most 6 levels. Beyond the limit, the prototype returns no inherited owner. No source sets the limit or this result (spec, E-16).
    - Not decided on 2026-11-16: the engineering review decides the depth limit. The value of 16 parents stays provisional (PD-3 of [provisional-decisions.md](provisional-decisions.md)).
  - `graphql/resolvers/ownership.py` collects the nodes and fields of one request and calls the resolver one time (FR-017).
  - For a relationship, the resolver reads the owners of the field once, and does not read the peers (FR-011).
- Rationale: FR-009 and FR-017 ask for a fixed number of owner queries, and for none when the query does not ask for owners.
- Alternative considered: one read for each node in its field resolver. Rejected: it is an N+1 pattern (constitution V).
- Benchmark of the spec: owners that apply to 50 interfaces in 22.1 ms, to one interface in 3.3 ms.

## R-4: GraphQL output contract

- Decision: the shape of the product meeting of 2026-11-09, in [contracts/graphql-schema.graphql](contracts/graphql-schema.graphql).
  - `ownership` on `node_metadata`, on each attribute and on each relationship field: `state`, `origin`, `origin_node`, `owners`.
  - `target_ownership` and `target_field_ownership(fields:)` on `node_metadata` of profiles and object templates (FR-012).
  - Since 2026-12-11, also `target_sources` and `target_field_sources(fields:)` on `node_metadata` of profiles and object templates, in pull request 4.
  - Each owner and the origin node give `id`, `kind`, `display_label`, `hfid` and `is_deleted`.
  - A read of owners needs no view permission on accounts or account groups (D-11).
- Code: `graphql/types/ownership.py::InfrahubOwnership`, `InfrahubMetadataNode`, wired in `graphql/manager.py`.
- The deprecated `owner` field of attributes returns the own owner when the attribute has exactly one, else null (FR-014). `graphql/manager.py` sets the deprecation reason.
- Open: product did not sign off on the names. An API review fixes them before the SDK change (spec, "Questions for engineering").
- The origin value is `OBJECT`, as the object permission and the values of `applies_to` (R-15) use "object". The engineering design names it `NODE`, and the decision of 2026-11-26 chose `NODE`. Decision of 2026-11-30, from product: `OBJECT` ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-30: the origin value is OBJECT").

## R-5: Write contract

- Decision: no new mutation. The create, update and upsert mutations get new inputs (FR-013):
  - `node_metadata { owners target_owners target_field_owners sources }`. `field_owners` was removed on 2026-11-30: the owners and the sources of an attribute or a relationship are set on its own input, and each relationship input is an object with `peer` or `peers`, `owners` and `sources`.
  - `owners` next to `value` on an attribute input, in `graphql/mutations/attribute.py`
  - An owner is `{id}` or `{hfid, kind}`.
  - A key left out changes nothing. `null` gives inherit. `[]` gives no owner. A list gives own owners (D-5).
- `core/ownership/input.py` validates the input before any write. It refuses the whole mutation for each case of FR-003: owner not found, another kind, unknown kind, neither an ID nor a kind with an HFID, HFID of the wrong length.
- `target_owners` and `target_field_owners` are valid only on profiles and object templates. Infrahub refuses them on other kinds.
  - Since 2026-12-11, `target_sources` and `target_field_sources` follow the same rule, in pull request 4.
- The mutation calls `core/ownership/writer.py` inside its transaction, after the node is saved.
- A change of owners or sources updates `updated_at` and `updated_by` of the node vertex, with the rule of `core/query/node.py::NodeUpdateMetadataQuery` (FR-053, a proposal of the spec). Not checked: whether a mutation that sends only `node_metadata` already updates them.
  - Decision of 2026-11-16 (PD-4): the change updates `updated_at` and `updated_by` of the changed node only.
  - Known limits of this phase, accepted with the decision: the metadata does not change for an owner change on a branch other than the default branch, and after a merge of an owner change alone.
- A write to the deprecated `owner` field replaces the own owners of the attribute (FR-014).

## R-6: Owner filter

- Decision: two filters on list and count queries, computed in the database before pagination (FR-018 to FR-020):
  - `node_metadata__owners__ids`: a node matches if any owner that applies matches, own or inherited.
  - `node_metadata__owners__isnull`: `true` gives the nodes with no live owner.
  - Code: `core/ownership/filter.py`, called from `core/query/node.py::NodeGetListQuery`. The names are in `core/ownership/constants.py`. This code is in pull request 2.
- SC-003 is not met with this filter: about 19 seconds for 480,000 interfaces in plain Cypher, and 6.7 seconds for 200,000 interfaces through GraphQL. Most of the cost is the walk to the parents and to the profiles.
- Proposal for the spike, in this order:
  1. Start the query from the owner: find the nodes with the own owner (15.3 ms in the benchmark), then go down to the nodes that inherit. The earlier draft with option A met SC-003 for one owner group in this way, and missed it for all 50 groups.
  2. If that does not meet SC-003, build an internal index of the owners that apply, which is not branch data. The session of 2026-10-22 named this fallback.
- If the spike chooses the index, the tasks for its build, its update at each write and its rebuild are added to tasks.md before Phase 3. The index is a new database structure, so it needs approval.
- Result of the spike (2026-11-12): the filter starts from the owner, as PD-8 of [provisional-decisions.md](provisional-decisions.md) fixes. No index is built. On the first data set of option E, SC-003 was met for a filter that matches up to 5,610 interfaces, and not met for 59,900 interfaces or more ([measurements.md](measurements.md)).
- Result of the full-size run of the common benchmark (2026-11-14), on the common data set: SC-003 is met for a filter that matches up to 59,900 interfaces, and not met for 101,462 interfaces or more ([measurements.md](measurements.md#full-size-run-of-the-common-benchmark-tasks-t144-and-t145)).
- Decision of 2026-11-16 (PD-8): the filter stays as built, with no index of the owners that apply. The limit of the full-size run is accepted for this phase.
- The spike runs plain Cypher queries on the storage, as the benchmark of 2026-11-09 did. It needs no resolver and no GraphQL layer.
- Edition: this plan puts the filters in Community. If product moves them to Enterprise (Q-23), the filter call in `NodeGetListQuery` and the filter arguments in `graphql/manager.py` need an extension point.
  - Decision of 2026-11-16 (PD-7): the filters are in Community.

## R-7: Profiles and object templates

- Decision for profiles (D-6): Infrahub reads the owners that a profile gives through the profile, by profile priority. Nothing is copied to the nodes. The `LineageSet` of the profile is reached by `HAS_TARGET_LINEAGE_SET`.
- Decision for object templates (D-7): the create copies the owners that the template gives to the new node and to its fields, and adds a `HAS_OWNER_SOURCE` edge to the template. A write of owners by a user closes the mark.
  - Code: `core/node/create.py`, in the functions that read the template and its subtemplates (`read_template_components`, `read_subtemplates`, `handle_template_relationships`).
  - The create reads the owners of the template and of all subtemplates in a fixed number of queries (FR-027).
- The state of a template copy reads as `INHERIT` with the origin `TEMPLATE` (`core/ownership/models.py::StoredOwnerState.state`).
- Not verified in the prototype: a profile changed or removed after nodes use it, and a profile or template changed on a branch and then merged. Each gets a test (FR-030).

## R-8: Node sources

- Decision: `HAS_SOURCE` edges from the node vertex to each source, with branch and time data. No edge means no sources.
  - `core/graph/schema.py::GraphNodeRelationships` declares `HAS_SOURCE` and `HAS_OWNER` for the node vertex as incoming edges only: the node is the source or the owner of an attribute or of a relationship. The declaration must also cover the edges that start at the node (R-11).
  - A node can have the same vertex as owner and as source, for example an account group. Two edges of different types then go from the node vertex to one vertex (R-11).
  - Sources have no "inherit" state and no marker vertex (D-10). Replaced on 2026-12-11 for attributes and relationship fields: they inherit the sources of their node, and "no source" needs a mark (FR-055, PD-19). Node sources keep no state.
  - A source is an account, an account group, a repository, a resource pool, a profile or an object template (FR-033).
  - Code: a new module `core/ownership/sources.py` for the write and the filter. The read of the stored owner states (`core/ownership/queries.py`) also reads the source edges of the node vertex, and `sources.py` takes the sources out of that read.
- GraphQL (proposal of this plan): `node_metadata { sources { id kind display_label hfid is_deleted } }`, the input `node_metadata { sources }`, and the filter `node_metadata__sources__ids`.
  - The sources that this plan read give no GraphQL shape for sources. The API review confirms it.
- The diff, the merge and the activity log handle source edges with the owner path of R-9, with the reserved name `node_metadata__sources`.
- The sources of attributes and relationships do not change (FR-035). Replaced on 2026-11-30 and 2026-12-01: see R-23.
- The prototype does not hold node sources.

## R-9: Diff, merge, rebase and conflicts

- Finding: the diff and the merge do not read edges from the node vertex today.
- Decision: a separate path for owner edges, as in the prototype.
  - `core/diff/query/ownership.py`: the diff query, with one pattern for each edge type.
  - `core/diff/ownership_differ.py`: builds one property for each holder. Its value is the sorted list of owner IDs, and `[]` for no owner.
  - `core/ownership/fields.py`: holders that are not attributes appear under reserved names: `node_metadata__owners`, `<relationship>__owners`, `node_metadata__target_owners`, `<field>__target_owners`.
  - `core/diff/calculator.py` and `core/diff/query_parser.py` call the differ.
  - `core/diff/query/bulk_merge.py`, `core/diff/merger/merger.py` and `core/diff/merger/exclusion_plan.py`: the merge copies owner edges as a set for each holder, edge type and owner. It adds what the branch added and closes what the branch removed.
- The merge keeps the `HAS_OWNER` edges to an owner that the branch deleted, so the node shows "deleted owner" (FR-008).
- When a branch deletes a node, the merge closes the outgoing owner edges of the node and the edges of its `LineageSet` vertices (E-11).
- A conflict exists when the default branch and another branch change the owner state of the same holder, and the two changes cannot both apply (FR-030). Code: `core/diff/conflicts_extractor.py`.
  - Decision of 2026-11-16 (PD-1): a conflict exists when both sides change the owner state of the same holder to different values. The diff compares the whole list of owners of the holder.
  - The engineering design expects no conflict when two branches change different owners of one node. This was not tested.
  - The differ builds one property for each holder, with the list of owners as value. So a conflict exists when both sides change the list to different values. The option E prototype has a test for this rule (`test_owner_conflict_resolved_to_base_skips_merge`).
- Display labels (FR-029): `core/diff/enricher/labels.py::DiffLabelsEnricher` already resolves labels for `HAS_OWNER` properties (`PROPERTY_TYPES_WITH_LABELS`). It must resolve each ID of the list, and mark a deleted owner.
- Index: `core/graph/index.py` already has `owner_branch` on `HAS_OWNER(branch)`. The diff query needs the same index on `HAS_NO_OWNER(branch)`. The benchmark did not measure it (27.9 ms without it, against 14.3 ms for option B). The spike measured it on 2026-11-12, and the index stays ([measurements.md](measurements.md)). Decision of 2026-11-27: "no owner" is a `HAS_OWNER` edge to `NoOwner`, so the diff query reads it through `owner_branch`, and the index on `HAS_NO_OWNER(branch)` is removed. Nobody measured the diff query after this change.
- Each case of FR-030 gets one scenario test with a read on the branch, in the diff and on the default branch after the merge.

## R-10: Upgrade

- Decision: three graph migrations (`m085` to `m087`), and `GRAPH_VERSION = 87` in `core/graph/__init__.py`, in the build of pull request 1. Since 2026-12-01, a fourth migration (`m088`, step 3) closes the owners of links, and `GRAPH_VERSION` becomes 88. Steps 1 and 2 below are `m086` and `m085`: the hide step runs first. `m087` creates the `NoOwner` vertex. The first start of a new database creates it too.
  - Since 2026-12-03, pull request 1 has one graph migration for this work: these migrations are not released and serve one upgrade, so `m085` runs them as 4 steps: hide, close the repository owners, create the `NoOwner` vertex, close the link owners. `GRAPH_VERSION` is 85. The names `m086` to `m088` in this section are the names before this change.
  - Since 2026-12-17, this graph migration is `m087` and `GRAPH_VERSION` is 87, because `develop` added its own `m085` and `m086`. The migration of `applies_to` in pull request 3 is `m088`.
  1. Close the `HAS_OWNER` edges from attributes to repositories. Delete nothing, so a query at an earlier time still returns them (FR-036). Owners on links stay in this step: step 3 closes them.
  2. Hide the attribute owner of the default branch that a branch replaced before the upgrade (FR-037). The prototype has this step (`m084_hide_replaced_branch_attribute_owners`).
  3. Decision of 2026-12-01 (D-9): close the `HAS_OWNER` edges from `Relationship` vertices on every branch. Delete nothing, and print the counts, as `m086` does. This is `m088`.
- An attribute that has an owner today is already in the own state, so its state needs no migration.
- From the upgrade, the writer accepts only accounts and account groups as owners, on attributes and, before the decision of 2026-12-01, on links (D-4).
  - The check is `core/ownership/input.py::check_owner_kinds`. It refuses an owner that is not found, and an owner of another kind.
  - Three writes call it: the create of a node in `core/node/__init__.py`, the update of the owner of an attribute in `core/attribute.py`, and the create or the owner update of a link in `core/relationship/model.py` (replaced on 2026-12-01: T159 removes this call).
  - A write that does not change the owner runs no check. Before the decision of 2026-12-01, a link kept the owner that it had before the upgrade, also when the owner was a repository. Since then, the upgrade closes all link owners (D-9).
  - A write without an owner runs no query.
  - A save that replaces the peer of a relationship removes the old link before it writes the new link. The refusal of the new link needs the transaction of the mutation to keep the old link (replaced on 2026-12-01: a link takes no owner, D-9).
- Decision of 2026-12-01 (D-9): links have no owners. The write of a link in `core/relationship/model.py` writes no owner. The lines above about the owner of a link describe the build before this decision.
- Report (FR-038): a command `infrahub db ownership-report` in `cli/db.py`, with its queries in `core/ownership/report.py`. It lists the repository owners, the relationships whose links have owners, and the values with `is_protected` set. It runs before the upgrade, so it must not need the new graph version. Since 2026-12-01, the upgrade closes the link owners that it lists (D-9).
  - The command prints its lines from `cli/db_commands/ownership_report.py`.
  - Each list gives a count for each branch: the attributes of a kind that a repository owns, the links of a relationship identifier for each kind of owner, and the attributes of a kind with a protected value.
  - The queries read the open edges with the status "active" on every branch. They read no vertex and no edge that the upgrade adds. Not checked: a run on a database of the release before.
- Deprecations (FR-014, FR-039): `owner` on attributes, `is_protected` and its filter. Their behaviour does not change.
  - `is_protected` has its deprecation reason on `graphql/types/attribute.py::AttributeInterface`, so every attribute type gets it. The filter has it in `types.py::InfrahubDataType.get_graphql_filters`. `graphql/manager.py` does not change for `is_protected`.
  - Since 2026-12-14, also deprecated: the input `is_protected` of attributes (`graphql/mutations/attribute.py`), the input `_relation__is_protected` (`graphql/types/attribute.py`), and `is_protected` of `RelationshipProperty` (`graphql/manager.py`).

## R-11: Kind change and schema migrations

- Kind change (FR-040): `core/migrations/query/node_duplicate.py::NodeDuplicateQuery`, which `core/migrations/schema/node_kind_update.py::NodeKindUpdateMigrationQuery01` uses, copies the active edges of a node for each edge type of `GraphNodeRelationships`. It must copy the outgoing `HAS_OWNER` and `HAS_SOURCE` edges of the node, and the `HAS_LINEAGE_SET`, `HAS_TARGET_LINEAGE_SET` and `HAS_OWNER_SOURCE` edges.
  - Finding: the query reads only the latest edge between the node and each other vertex, of any edge type. When two edges of different types end at one vertex, it copies one. Two cases exist with node sources: an account group that is an owner and a source of the node (`HAS_OWNER` and `HAS_SOURCE`), and a template that is the origin of the owners and a source of the node (`HAS_OWNER_SOURCE` and `HAS_SOURCE`). This finding comes from a read of the query. No test proves it.
  - Finding: `GraphNodeRelationships` declares `HAS_OWNER` and `HAS_SOURCE` as incoming edges only, so the query does not copy the edges that start at the node.
  - Decision: add the new edge types to `GraphNodeRelationships`, declare `HAS_OWNER` and `HAS_SOURCE` in both directions, and change the query so that it reads the latest edge for each edge type between the node and each other vertex.
  - The prototype adds the new edge types to `GraphNodeRelationships`. No test proves that the copy is complete. A component test changes the kind of a node whose node owners and field owners include the same account group, and of a node that has the same account group as owner and as source.
- Object conversion: `graphql/mutations/convert_object_type.py::ConvertObjectType` keeps the owners and sources of the node.
- Attribute rename and removal (FR-041): `core/migrations/schema/attribute_name_update.py` and `node_attribute_remove.py` close the sets that profiles and templates give to the attribute. The query is in `core/migrations/query/lineage_set_attribute.py`.
  - The key of a set is a vertex property, which all branches share. So the migration changes the key of no set.
  - For a rename, the profile or the template gets an edge to a set with the new name on the branch of the migration. This set gets the owners of the old set. The migration reuses a set with the new name when the profile or the template already has one, as a write of owners does.
  - The own owners of an attribute need no change: the rename query copies every edge of the attribute vertex, and the removal query closes them.
- Relationship removal (FR-041): `core/migrations/schema/node_relationship_remove.py` closes the sets with the identifier and the direction of the relationship, on the nodes of the kind and on its profiles and templates. It does this also when the other side keeps the data of the relationship, because the key of a set holds the direction.
- Relationship rename: the key is the identifier and the direction, and the schema does not allow an update of the identifier. So a rename needs no migration.
- Relationship removal: `core/migrations/schema/node_relationship_remove.py` must close the edges of the `LineageSet` of the field.
- Node removal: `core/migrations/schema/node_remove.py` closes the owner edges of the node.
- Open (spec): whether the stored schema keeps a generated identifier when a kind is renamed, and what happens when the direction of a relationship changes.

## R-12: Activity log and events

- Decision: a change of owners or sources is part of the node changelog of the mutation, with the old and new owner IDs (FR-031). The event payload keeps the UUIDs.
- The activity log query resolves the display labels when it is read, so a renamed group shows its new name. Code: `graphql/queries/event.py::Events`. The code that formats the changelog of an event was not read.
- A change to the owners of a device sends one event for the device, not for its interfaces (E-4).
- Code: `core/changelog/diff.py` handles `DatabaseEdgeType.HAS_OWNER` as one `owner` property today. It must handle a list.

## R-13: Readers of the latest `HAS_OWNER` edge of an attribute

- Finding: three readers take the latest `HAS_OWNER` edge of an attribute. With several edges, each one returns only one owner.
  - The `owner` field of today: `core/attribute.py` and `core/query/attribute.py`.
  - The diff labels: `core/diff/enricher/labels.py`.
  - The changelog: `core/changelog/diff.py`.
- Decision: each reader handles several owners. The `owner` field returns the single own owner, or null.
- Task: search the code for more readers before step 3. Other files read `HAS_OWNER` today, for example `core/query/node.py`, `core/query/relationship.py`, `core/query/subquery.py` and `core/query/resource_manager.py`.
- Open (spec): what the `owner` field returns when its owner node is deleted.

## R-14: Change check

- Decision: an interface that Community owns, with one Community implementation (FR-042, FR-043). Contract in [contracts/change-check.md](contracts/change-check.md).
  - `permissions/change_check/interface.py::ChangeCheck` (abstract class)
  - `permissions/change_check/community.py::ChangeCheckCommunity`: allows everything, reads no owners
  - `permissions/change_check/models.py`: frozen dataclasses for the change set, the refusals and the report
  - `permissions/change_check/collector.py`: builds the change set from the user input and the node changelog
- Wiring: a `build_change_check()` function in `workers/dependencies.py`, with the `_singletons` pattern of `build_ldap_auth_service`. Tests replace the singleton with a test implementation.
  - The repository already has this split for other services: `ldap_auth/service.py::LDAPAuthServiceCommunity`, `proposed_change/approval_revoker.py::ApprovalRevokerCommunity`, `branch/merge_mutation_checker.py::BranchMergeMutationCheckerCommunity`.
  - Not checked: how the Infrahub Enterprise repository replaces a Community class. That repository is not on the dev VM.
- Call sites, all inside the transaction of the mutation, after the write and before the commit:
  - Update, and the update of an upsert: the end of `graphql/mutations/main.py::InfrahubMutationMixin.mutate_update_object`.
  - Create: the end of `core/node/create.py::_do_create_node`, after the template components. `create_node` gets an optional argument, and only the mutations pass it.
  - Relationship add and remove: `graphql/mutations/relationship.py::RelationshipAdd.mutate` and `RelationshipRemove.mutate`, after the write loop.
  - Delete: `graphql/mutations/main.py::InfrahubMutationMixin._delete_obj`, with every node that the cascade removes, before the delete.
  - IP prefix delete: `graphql/mutations/ipam.py::InfrahubIPPrefixMutation.mutate_delete`, which does not use the generic delete.
  - Object conversion: `graphql/mutations/convert_object_type.py::ConvertObjectType.mutate`, as a delete and a create.
- What the check receives (FR-044): the nodes, the action, the fields that the user sent and that changed, both ends of each link with the field on each end, the old and the new parent of a move, and, for a create, the node with the owners that apply after the creation.
- What does not call the check (FR-046): profile values applied to nodes, computed attributes, the components that a template creates, resource pool allocations, and merges. They are not in the user input.
- Refusal (FR-045): the check returns a list of refusals. The mutation raises one error that carries them, the transaction rolls back, and `graphql/error_formatter.py::format_graphql_errors` gives one entry for each refused item. This follows `errors/validation.py::MultiFieldValidationError`. Other mutations of the request still run. An object file load stops at the refused node.
- Rejected: a check in `Node.save`. It would also check the writes of FR-046.
- SC-008: the Community class does no database read, so the cost is the build of the change set.

## R-15: "Applies to", the action for changing owners, the global permission

- Decision (FR-047):
  - A new attribute `applies_to` on `CoreObjectPermission` in `core/schema/definitions/core/permission.py`: Text with an enum and the default `all_objects`.
  - A new enum `PermissionAppliesTo` in `core/constants/__init__.py`: `all_objects`, `owned_objects`, `objects_without_owners`.
  - A new value of `PermissionAction` for changing owners, which `any` does not include. The earlier draft named it `hand_over`.
  - A new value of `GlobalPermissions`. The earlier draft named it `manage_ownership`.
  - The human-friendly ID and the uniqueness constraint of the object permission include `applies_to`. The display label adds it only when it is not `all_objects`, so existing labels do not change.
  - A graph migration sets `all_objects` on every existing object permission, on every branch, and recomputes its stored human-friendly ID.
  - `core/account.py::AccountObjectPermissionQuery` and `AccountRoleObjectPermissionQuery` read `applies_to`. A missing value reads as `all_objects`.
- Decision (FR-048), fail closed:
  - Save time: `core/node/permissions.py::CoreObjectPermission` and `CoreGlobalPermission` call the change check to validate the permission. The Community class refuses `applies_to` other than `all_objects`, the action for changing owners, and the global permission to manage ownership. The message says that the value needs Infrahub Enterprise. This covers GraphQL, the SDK, object files and repository imports.
  - Load time: `permissions/manager.py::PermissionManager` drops every permission with such a value that allows. So such a permission gives no right.
  - A stored permission with such a value that denies stays, and denies for every node of its kind and action. Decision of 2026-11-16: this rule is decided.
- The names are proposals. The API review fixes them.

## R-16: Permission report of each node

- Decision (FR-049, proposal): `node_metadata { permissions { update delete hand_over fields(fields:) { field update } } }` on list and detail queries.
  - One call of the change check for each page gives the values. The same function decides the mutation, so the report and the mutation cannot disagree.
  - In Community, each value is the decision for the kind, as `permissions/resolver.py::PermissionResolver.get_branch_decision` gives it today. This function also applies the super administrator and the global permission of a kind, which `report_object_permission` does not apply (decision of task T090).
- No frontend change uses it in this plan. Infrahub Enterprise and a later frontend spec need it.

## R-17: Account group tree

- Decision (FR-051): a new setting on `config.py::SecuritySettings`, off by default. The earlier draft named it `account_group_tree` (`INFRAHUB_SECURITY_ACCOUNT_GROUP_TREE`).
  - `CoreAccountGroup` inherits the hierarchical `CoreGroup`, so it already has a parent and children.
  - With the setting on, the permission queries of `core/account.py` start from the direct groups of the account and add their ancestors. Membership counts downward only.
  - The groups that identify the user for owners come from the default branch, as for the global permissions. So a change of the groups or of the tree on another branch gives no owner rights on that branch. The object permissions read the groups and the tree on the branch of the request. The change check receives the groups of the default branch. Decision of the maintainer on 2026-12-17, from the review of pull request 3.
  - The groups load one time for each request, with the permissions.
- Report (FR-052): a command `infrahub db account-group-tree-report` in `cli/db.py`. It lists the users who would gain roles, and the roles. It reads the tree, so it works with the setting off.
- Sign-in does not change: it creates groups with no parent (spec, "Out of scope").

## R-18: Python SDK and object files

- Decision (FR-028): the object file parser of the SDK accepts `node_metadata` and field owners. Contract in [contracts/object-file.md](contracts/object-file.md).
  - The earlier draft changed `python_sdk/infrahub_sdk/spec/object.py` and `python_sdk/infrahub_sdk/node/node.py`. The submodule is not checked out in this worktree, so these paths were not checked.
- The change lands on the SDK repository first, on the branch `infrahub-develop`. The submodule pointer moves after that (`AGENTS.md`, "Submodules").
- The API review comes before the SDK change.
- Follow-up outside this repository: Infrahub Sync needs a setting to send its source through `node_metadata.sources`.

## R-19: Tests and measurements

- Unit tests: the resolution order, the input parsing, the change set collector, the Community change check.
- Component tests: storage, resolver, writer, filter, sources, each merge case of FR-030, each migration, the kind change.
- Functional tests through GraphQL: the scenarios of the user stories. These are the tests of the user-facing API.
- Query benchmarks in `backend/tests/query_benchmark/`: SC-001 to SC-006 and SC-008, on the reference data set.
- Integration Docker test in `backend/tests/integration_docker/`: a kind change and a field rename on nodes with owners. The constitution asks for this level for schema migrations.
- No E2E test. Decision of 2026-11-27: `tests/e2e/` is the browser suite, and the E2E tests come with the frontend work ([IFC-3638](https://opsmill.atlassian.net/browse/IFC-3638)), which is not part of these specs. The first build had API tests in `tests/e2e/ownership/`; they are removed.
- Spike, before the first pull request: SC-003 to SC-006, SC-009 and SC-010 with plain Cypher queries. A second measure of SC-009 and SC-010 uses a test implementation of the change check that reads owners.
- Not measured so far: the kind migration, concurrent writes, and a build without the ownership code for comparison.
- The existing permission tests must pass without changes (SC-007).

## R-20: Generated files, docs and changelog

- `schema/schema.graphql`: `uv run invoke schema.generate-graphqlschema`.
- Frontend GraphQL types: `cd frontend/app && pnpm codegen`. This regenerates files and is not a frontend change. CI fails if they are stale.
- Core schema and protocols: `uv run invoke backend.generate`.
- Reference docs: `uv run invoke docs.generate`, for the new setting, the CLI commands and the schema.
- Internal docs: `dev/knowledge/backend/database-schema.md` (the prototype has a draft), `permissions.md`, `mutations.md`.
- User docs in `docs/docs/`: owners, sources, the deprecations, the upgrade report, the group tree setting.
- Changelog fragments for each user-visible change (the prototype has two drafts).

## R-21: Concurrent writes and locks

- Requirement: FR-032. Two writes of owners or sources on one item must keep one owner state, which is the complete state of one of the writes. On one branch, the state of the last write stays (a proposal of the spec).
- Proposal: a mutation that writes owners or sources takes a lock for the node, with `lock.py::InfrahubMultiLock`. The lock name holds the node ID and no branch name.
  - Two writers on one branch run one after the other.
  - Two writers on two branches also run one after the other. The second one finds the `LineageSet` vertex of the first one and reuses it, because the vertex has no branch data.
  - Value writes take no owner lock.
- Open (spec): what the merge does when two branches leave two active edges between the same two vertices.
- A test runs two first writes of owners on one node at the same time, and merges two branches that each set the first owners of the same field.
- Rejected: a uniqueness constraint in Neo4j on the `LineageSet` key. The key is unique under one node only, and a constraint cannot express that.
- The lock was a proposal. Decision of 2026-11-16 (PD-2): the lock for the node stays, and the state of the last write stays.
- Decision of 2026-11-16 (PD-5), for two branches that create the same `LineageSet` vertex: the design is confirmed as built. Two branches reuse the same vertex, through the lock for the node.
- The maintainer made both decisions ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16").
- Decision of 2026-11-20, which replaces the proposal above and PD-2: no mutation takes `InfrahubMultiLock` for owners. A write lock in the database on the node vertex (`SET n.uuid = n.uuid`) makes two writes of one node run one after the other. `Node._update` and `Node.delete` take it at their start, and the owner queries take it before they write. The reasons are in [provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-20".
- Decision of 2026-12-08, which reverses a part of the decision of 2026-11-20: `Node._update` and `Node.delete` take no lock. Only the owner queries and the attribute rename migration take it. The reason and the risk are in [provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-08".
- Decision of 2026-12-09, which reverses the rest of the lock: the owner queries and the attribute rename migration take no lock. Two writes at the same time can create two sets for one key and can mix their states. The risk is in [provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-09".

## R-22: Open points that the tasks carry

- The names of the labels, edge types, fields, filters and object file keys (API review).
  - Decision of 2026-11-16 (PD-6), for the fields, the filters and the object file keys: the names of the two contract files, plus the field `name` on `MetadataNodeInput`.
  - Decision of 2026-12-02: `MetadataNodeInput` has no field `name` (provisional-decisions.md).
  - Decision of 2026-12-01, for the vertex of sets: `LineageSet`, with `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET` (R-23).
- The edition of the owner and source filters, and of the detailed refusals (Q-23). The plan assumes Community for the filters.
  - Decision of 2026-11-16 (PD-7): the filters are in Community.
- Whether one change in the history of a profile is enough for audits (D-6).
  - Decision of 2026-11-16 (PD-7): D-6 stays.
- The reference data set and the numbers of the success criteria.
  - Decision of 2026-11-16 (PD-7, PD-8): the reference data set is the one of the spec. The limit of the owner filter for SC-003 is accepted for this phase.
- Whether the `ownership` block gives the profile as origin node for a field whose node takes its owners from a profile (E-15).
  - Decision of 2026-11-16 (PD-7): E-15 stays as written.
- No limit on the number of owners of one item. A reviewer asked about a limit and pagination.
- The rule for conflicts between owner changes (FR-030, R-9).
  - Decision of 2026-11-16 (PD-1): whole-list compare for each holder.
- The result of two writes of owners on one item at the same time (FR-032, R-21).
  - Decision of 2026-11-16 (PD-2): a lock for the node, and the state of the last write stays.
- The depth limit of the walk to the parents, and the result beyond it (E-16, R-3).
  - Not decided. The engineering review decides. The value of 16 parents stays provisional (PD-3).
- Whether a change of owners or sources updates the audit metadata of the node (FR-053, R-5).
  - Decision of 2026-11-16 (PD-4): yes, for the changed node only.

The maintainer made the decisions of 2026-11-16 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16"). Only the depth limit stays open.

## R-23: Field sources

- Decision of 2026-12-01 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-12-01: field sources and pull requests"): an attribute holds several `HAS_SOURCE` edges from its vertex. The single source of today is one of them.
  - Today the attribute keeps one source: `core/attribute.py` has `source_id`, `set_source` and `clear_source`, and `core/query/attribute.py` reads the `HAS_SOURCE` edge as one property.
  - The owners of an attribute made the same change from one `HAS_OWNER` edge to several (R-13). The sources follow the same path: the holder framework of `core/ownership/` (`HolderKey`, `StoredOwnerState`, `OwnershipRepository`) with the `HAS_SOURCE` edge type.
- Decision of 2026-12-01, backend team meeting: a relationship of a node holds its sources on the vertex that holds its owners. The other option was a new vertex for each relationship of each node, between the node and its links, where the `IS_RELATED` edges of the relationship start.
- The vertex is renamed from `OwnerSet` to `LineageSet`, because it holds owners and sources. Its edges become `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`. The maintainer chose the name. The generics `LineageOwner` and `LineageSource` already use this word. `Lineage` is a reserved namespace (`RESTRICTED_NAMESPACES` in `core/constants/__init__.py`), and each node vertex carries its kind as a label (`core/schema/node_schema.py::get_labels`), so no kind of a user schema can have this label.
- A relationship field holds `HAS_SOURCE` edges from its `LineageSet` vertex (`HAS_LINEAGE_SET` from the node, key `identifier` and `direction`). Infrahub creates the `LineageSet` at the first owner, the first "no owner" or the first source of the field.
  - Product confirmed on 2026-12-01 that the sources belong to the whole field, not to each peer, and that a field with no peers can have sources. The `LineageSet` is reached from the node, so it holds the sources also when the field has no link.
- Profiles: `profiles/node_applier.py` sets the source of a value to the profile (`set_source`) and clears it when the profile stops giving the value (`clear_source`). `core/attribute.py` clears it when a user changes a value that a profile set. These calls keep their meaning on the list: the list becomes the profile alone, or empty.
- The diff, the merge, the conflicts and the changelog handle field sources with the owner path of R-9. The diff gives the source of an attribute as a JSON list of the sorted source IDs, as it gives the owner of an attribute.
- Not verified: how the kind migration and the schema migrations keep several `HAS_SOURCE` edges of one attribute, and the `HAS_SOURCE` edges of a `LineageSet`. Each gets a test (R-11).
- No new edge type and no new index: `source_branch` on `HAS_SOURCE(branch)` exists.
