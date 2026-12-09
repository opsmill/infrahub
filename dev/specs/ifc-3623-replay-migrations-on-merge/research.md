# Research: ordered schema changes at merge, with their records and a before-merge result

**Date**: 2026-11-25 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Each section states a decision, the reason, and the options that were not taken. Code is cited as
`module::symbol`. Paths are relative to `backend/infrahub/` unless they start with another
directory.

Sources read for this research:

- the idea brief, [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623), and projects B, E and
  F2 of the design document
  [INFP-719](https://app.notion.com/p/402228b830258193b43ed097d965f633);
- the front-end design and its
  [decision log](https://app.notion.com/p/41d228b8302581a281ebfb12501c15aa);
- `dev/knowledge/backend/schema-changes.md`, `merge-schema-checks.md`,
  `merge-failure-recovery.md`, `async-tasks.md` and `permissions.md`;
- the code at commit `4d6c485fd5`.

## How a merge handles schema changes today

`core/merge/orchestrator.py::BranchMergeOrchestrator.merge` runs in this order:

1. It sets the write protection, takes the merge timestamp, and sets the branch to `MERGING`.
2. `core/merge/graph_merger.py::GraphMerger.merge` updates the diff, refuses unresolved conflicts,
   validates constraints, and runs the graph merge. The graph merge copies every branch-aware
   vertex of the branch, the four schema kinds included, at the merge timestamp.
3. When the diff holds a change to a schema vertex, the orchestrator loads the schema that the
   graph merge wrote, calculates the migrations from the three-way difference
   (`core/merge/schema_analyzer.py::MergeSchemaAnalyzer.calculate_migrations`), and runs them at
   the merge timestamp, on every node of each kind, with `application_id=None`.
4. On any error it calls `core/merge/rollback_handler.py::MergeRollbackHandler.rollback` with the
   merge timestamp.

The merge stores no schema change record, and no code reads the records of the branch.

The functions of `MergeSchemaAnalyzer` are shared with the rebase
(`core/branch/tasks.py::rebase_branch`), except `has_schema_changes`, which only the merge calls.
`SchemaBranch.update`, the combined calculation of the candidate schema, has a third caller: the
Schema Integrity check (`proposed_change/tasks.py::run_proposed_change_schema_integrity_check`).

## R1. A step is a record of its own, between an application and a schema change

**Decision**: add the record `SchemaChangeStep`. The edges become:

```text
(SchemaChange)-[:SCHEMA_CHANGE_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_MIGRATION]->(SchemaChangeMigration)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_VALIDATION]->(SchemaChangeValidation)
```

The last edge holds the validations of the final check of a merge (R9), which belong to no single
schema change.

`SCHEMA_CHANGE_HAS_APPLICATION` and `SCHEMA_APPLICATION_HAS_MIGRATION` are removed. A load is an
application with one step.

**Reason**:

- The brief calls this entity "the link between an application and one of its schema changes" and
  gives it five facts: order, direction, timestamp, status and left-out operations. FR-009 also
  needs each migration record and each validation record to state its schema change. With a step
  record, a migration or a validation hangs from its step, so FR-009 holds by construction.
- A step whose every operation is left out has no copy on the default branch (FR-025). After the
  branch is deleted, an edge between the application and the branch's schema change would be
  deleted with it, and the kept application would lose the step. A step record stays.
- The before-merge result has "the same step shape as an application". With a step record, both
  parents hold the same record, and the GraphQL contract has one step type.
- The owner confirmed on 2026-11-25 that stored applications need no conversion, so the two
  existing edge types can be replaced.

**Alternatives considered**:

- Properties on the `SCHEMA_CHANGE_HAS_APPLICATION` edge. It changes fewer queries. It was not
  taken because a skipped step would be lost with the branch, and the before-merge result would
  need a second shape.
- Keeping the migration records on the application, with the position of their step. It was not
  taken because a page of the migrations of one step would then filter a list instead of following
  an edge.

**What it changes in merged code**: the migration flow reports to a step, not to an application.
`application_id` becomes `step_id` in `core/schema/update_coordinator.py::SchemaUpdateCoordinator.execute`,
`core/migrations/schema/models.py::SchemaApplyMigrationData`,
`core/schema_change/factory.py::build_migration_recorder`,
`core/schema_change/application_migration_recorder.py::ApplicationMigrationRecorder` and the
repository queries that create and update migration records.

Two queries also follow the removed edges to the link from an operation to a migration record
(`SCHEMA_OPERATION_CAUSED_MIGRATION`, see `dev/knowledge/backend/schema-change-causes.md`):

- `SchemaChangeMigrationCreateQuery` finds the operations of a cause through
  `SCHEMA_CHANGE_HAS_APPLICATION`. It finds them through the step's schema change instead. An
  application of a merge holds many schema changes, so the operations must come from the step's
  own schema change and not from every schema change of the application.
- `history_reader.py::SchemaOperationMigrationPageQuery` reads the migration records of an
  operation through `SCHEMA_APPLICATION_HAS_MIGRATION`, and orders them by the `at` and `uuid` of
  the application. It reads them through the step and its application instead, and orders them
  by the `at` and `uuid` of the application, the `position` of the step, then the `position` of
  the record.

## R2. What an application gains

**Decision**: `SchemaChangeApplication` gains three properties:

- `application_type`: `load`, `merge` or `rebase`;
- `source_branch`: the branch that is merged, for a merge. Not set for a load;
- `branched_from`: the `branched_from` of the branch before a rebase. No code sets it in this
  feature (FR-013).

Its statuses become `running`, `applied`, `refused`, `failed` and `rolled_back`. `skipped` moves to
the step (R1). The property `at` stays: for a merge it is the merge timestamp, which is the
timestamp of the graph merge.

**Reason**: the front-end decision log labels applications "Run 1" because no field says what
produced them. `source_branch` is the only way to find the application of a merge whose steps are
all in the direction "default branch on branch": that application is linked to no schema change of
the branch (R10, R3).

**Alternatives considered**: storing the ID of the merge's application on the `Branch` vertex, next
to `merge_started_at`. It was not taken because the deletion of a branch's records and the
replacement of a failed merge's application both select by branch name already, and a property on
the record with an index keeps that one access path.

The application of a dropdown or enum mutation and of the core schema update has the type `load`
(spec, Assumptions).

## R3. The default branch gets its copies in one write, when the merge has succeeded

**Decision**: during a merge, each step in the direction "branch on default branch" is linked to
the branch's schema change. After the last step succeeds, one statement:

- creates one schema change on the default branch for each applied step of that direction, with
  the operations that were applied as the planner moved them (`PlannedStep.operations`, in the
  default branch's names), the next versions of the default branch, the parent chain, the
  status `applied` and `applied_at` equal to the step's timestamp;
- moves each of those steps from the branch's schema change to the copy;
- moves the links of the migration records of each of those steps from the branch's operations to
  the copy's operations. Neo4j cannot change the start of an edge, so the statement deletes each
  link and creates it from the copy's operation with the same `cause`. The copy numbers its
  operations from 0; the applied positions of a step are the positions of its schema change
  without those in `left_out_operations`, in order, and the n-th applied position is position n
  of the copy;
- sets the application to `applied`.

Each step keeps the ID of the branch's schema change in `source_schema_change_id` and its summary
in `summary`.

**Why the copy holds the moved operations**: the links of the migration records were written from
the operations that the step applied, which the planner moved to the default branch's names, and
the cause linker read those names. The default branch's history then names each kind and element
as its schema does at that version. The copy's summary follows the rule of R26: it is built again
when the copy's first operation differs from the first stored operation of the branch's schema
change, because the planner moved it or left it out. Decided without the owner on 2026-12-07:
`complete_merge_application` builds the summary of every copy from the copy's operations, so the
count of a copy that leaves out a later operation also changes
(`testcar_model_update_and_2_more` becomes `testcar_hw_model_update_and_1_more`). `left_out_operations` keeps the branch's
stored form, because those operations never ran on the default branch.

**Reason**: the design document (project B, "Versions") gives the default branch its own copy of
each schema change, and deletes the copies of a failed merge. When the copies are created only
after the last step, a merge that fails in a step has no copy to delete. The statement is the last
write that can fail the merge, so a failure rolls the merge back as any other step does.

One window remains: the worker stops after this statement and before the branch is saved as
`MERGED`. Merge recovery handles it (R10).

**Why the links move with the step** (clarification of 2026-12-03): the migration records ran on
the default branch, so they belong to the copy. A branch whose merge succeeded has the status
`MERGED` and is not changed again, and the default branch holds what the merge ran. The branch's
schema change keeps the records of its own loads only, which matches its applications, because
its step moved too. The alternatives:

- Copying the links, so that both the branch's and the copy's operations are linked to the same
  records. Not taken: the branch's operations would list migrations of an application that their
  schema change no longer lists.
- Sharing the step between the branch's schema change and the copy. Not taken: it keeps the
  merge in the branch's history, which the owner does not need, because a user reads what a merge
  ran on the default branch, or through the query of FR-029.

**Alternatives considered**: creating each copy as `running` when its step starts, as a load does.
It was not taken because every failure path would then delete copies, the in-process rollback and
the recovery both.

**Not built**: the edge from a copy to the branch's schema change that the design document
describes (project B, "Names"). `source_schema_change_id` on the step gives the same link while the
branch exists, and no reader needs more in this feature.

## R4. The graph merge leaves out the schema vertices, and each step saves the schema as a load does

**Decision**:

- `core/diff/merger/merger.py::DiffMerger.merge_graph` takes the kinds `SchemaNode`,
  `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship` as `excluded_kinds` and gives them
  to the four bulk merge queries that read `excluded_node_uuids`. Each of those queries skips a
  vertex whose `kind` is one of them. The node lists of the metadata update and of the retirement
  of branch-agnostic fields come from `DiffRepository.get_affected_node_uuids` with
  `exclude_kinds`, which leaves out the diff nodes of those kinds.
- Each step in the direction "branch on default branch" builds its candidate schema by applying its
  operations to the default branch's schema in the registry, then saves it through
  `core/schema/manager.py::SchemaManager.update_schema_branch` with the difference of that step, at
  the step's timestamp. This is the save that a schema load uses.

**Reason**: FR-020 asks for a save "by kind and name, never by vertex ID". The applier finds every
kind and element by name in the default branch's own schema, and that schema holds the IDs of the
default branch's own vertices. An element that a step adds has no ID, so the save creates it with
a new ID. No ID comes from a record or from the branch. The save writes only what the difference
of the step names, which is the design document's "the save writes only what differs".

Because the save gives a new element its ID, each step builds its candidate from the registry
schema as the step before it left it, not from the schemas of the plan (R5). A later step that
changes an element added by an earlier step then finds the stored vertex.

The bulk merge queries do not read the diff: they select the open edges of the source branch. The
diff holds no node for a schema property that the branch changed and then set back, and the branch
still has an open edge for it. So a list of UUIDs read from the diff does not name every schema
vertex that the queries reach, and the queries test the kind of the vertex instead.

Four of the five bulk merge queries of `core/diff/query/bulk_merge.py` read
`MergeExclusionPlan.excluded_node_uuids`, which exists for a node conflict resolved in favour of
the default branch. Each of the four tests the kind of the same vertices next to that list: the
node `n`, the node `linked` to a relationship, and the `peer` of a relationship.
`BulkMergeCardinalityOneResolutionQuery` reads neither: it works from the three other lists of the
plan. So `core/diff/merger/exclusion_plan.py::MergeExclusionPlanBuilder` skips a diff node of a
schema kind when it fills those lists, and adds nothing for it.

**Risk**: the design document says that this combination was not run in either spike. The tests
of this decision are the first tasks of the plan.

**Alternatives considered**: a read of the UUIDs of the diff nodes of the four kinds, added to
`excluded_node_uuids`. It was not taken because the diff does not hold every schema vertex with
an open edge on the branch: after a change that the branch set back, the merge wrote the
branch's edge on a schema vertex of the default branch.

**Node events of the merge** (owner, 2026-12-06): `core/merge/orchestrator.py` builds the merge's
node events from the whole branch diff. The diff nodes of the four schema kinds are left out of
that collection, as they are left out of the graph merge: the default branch does not hold the
branch's vertex IDs, because a step gives each added element a new ID. Consumers of node events no
longer receive events for schema vertices on a merge; the merge event still carries the schema
difference. Whether a built-in trigger or webhook relies on those events is not known; T074 checks
it before the filter is added.

Checked on 2026-12-07 (T074): no built-in trigger relies on them. Of the 13 triggers of
`trigger/catalogue.py::builtin_triggers`, 7 match node events, each on fixed kinds:
`webhook-configure` (`CoreCustomWebhook`, `CoreStandardWebhook`), `webhook-keyvalue-invalidate`
(the two key value kinds), `action-trigger-setup-all` (the six action and trigger rule kinds) and
the three `computed-attribute-python-transform-*` triggers (`CoreTransformPython`, origin `live`
only). The other built-in triggers match `SchemaUpdatedEvent`, `BranchMergedEvent` and
`BranchDeletedEvent`. A webhook that a user configured for every node event, with no node kind,
received the events of the schema vertices of a merge until now and no longer does; a schema load
sends no node event for them either, only `SchemaUpdatedEvent`. The filter is in the changelog
collector that the merge is built with (contract, "Changes to existing components").

**The rebase is unchanged**: the graph rebase keeps the schema vertices until the following task.

## R5. One planner builds the steps of both directions before any write

**Decision**: a component without database access, `SchemaReplayPlanner`, builds a
`SchemaReplayPlan` from:

- the default branch's schema at `branched_from`;
- the default branch's current schema and the branch's current schema;
- the applied schema changes of the default branch whose `applied_at` is after `branched_from`,
  in version order;
- the applied schema changes of the branch, in version order;
- the resolved conflicts on schema vertices (R6).

The plan holds two lists of steps:

- direction "default branch on branch": the default branch's schema changes, applied to the
  branch's schema;
- direction "branch on default branch": the branch's schema changes, applied to the default
  branch's schema.

For each step the plan holds the operations to apply, the operations left out with their reason,
and a refusal text when the step cannot be applied.

**Why each direction starts from the other side's schema**: after the graph merge, the nodes that
came from the branch hold the data that the branch's schema describes. A migration of a default
branch's schema change must find them under the names that the branch gave. Example: the branch
renamed `model` to `hardware_model`, and the default branch changed the kind of `model`. Starting
from the default branch's history, the kind migration would look for `model` on the branch's nodes
and change nothing, with no error. Starting from the branch's schema, with the operation moved to
`hardware_model`, the migration finds the attribute.

**Names are followed through the renames of each side**: an operation names its kind and element
as they were on its own branch. `SchemaNameLineage` holds, for one side, the name that each kind,
attribute and relationship of the schema at `branched_from` has now, built from that side's
`node_rename` operations and its `element_property` operations on `name`. The planner uses it to
move an operation from one side's names to the other side's names. The design document asks for
this for conflicts ("the element is found by the kind and name it had at `branched_from`, followed
through the branch's renames"). The plan applies the same rule to every operation, because an
operation on an element that the other side renamed otherwise fails as "not found".

**The lineage reads one schema change at a time, with the function that IFC-3614 added**: inside
one stored schema change, an operation names its kind and element as they were before that
schema change was loaded, except the kind of a `node_add` and the element of an `element_add`,
which are new (`dev/knowledge/backend/schema-change-causes.md`, "Names before and after the
load"). A schema change that renames `model` to `hw_model` and changes the label of `model` stores
the label operation with the name `model`. Reading the operations of a side as one list, in order,
would move `model` to `hw_model` after the rename and then miss the label operation.

- `SchemaNameLineage` reads the schema changes of a side in version order, and the names after
  each one with `core/schema_change/operation_names.py::operation_names_after_load`. The cause
  linker and the refusal text of a schema load use the same function, so the three read a rename
  by the same rule.
- The lineage adds what that function does not hold: the chain across schema changes, the
  removals, and the name at `branched_from` of each current name.
- The mover moves an operation from the names of its side as they were before its schema change,
  which the lineage returns for each schema change.
- The planner gives the mover both lineages: the lineage of the target side, and the names of
  the operation's own side before and after its schema change. Each kind and element is found by
  the name it had at `branched_from`. It takes the target side's name when the target side
  renamed it, and keeps the operation's own name otherwise. Example: the branch renames
  `TestingTag` to `TestingLabel`, the default branch renames `description` of `TestingTag` to
  `summary`, and the branch's later change of the label of `description` is applied to `summary`
  of `TestingLabel`. The names inside the value of an operation are read with the own side's
  names after its schema change, because a value holds the names after the load: the branch
  renames `TestingSfp` to `TestingOptic` and sets a `peer` to `TestingOptic` in one schema change,
  the default branch renamed the kind to `TestingTransceiver`, and the `peer` is moved to
  `TestingTransceiver`.

Two more rules for names:

- A name inside a value is moved in the same way, for the values that name a kind or an
  attribute: `peer`, `inherit_from`, the other properties whose value names a kind (`parent`,
  `children` and `hierarchy` of a hierarchical kind, and any other that the schema definitions
  hold; owner, 2026-12-06), and the five path properties of
  `core/schema/basenode_schema.py::SCHEMA_PATH_PROPERTIES` (`uniqueness_constraints`, `human_friendly_id`,
  `display_labels`, `order_by`, `default_filter`). The full definition of an added kind or element
  is read for the same properties. Any other value is applied as stored.
- An attribute or relationship that a kind inherits from a generic has the key of the generic. A
  rename on the generic therefore moves an operation that names the inherited element on a kind.
  The kinds that inherit are read from `used_by` in the schema at `branched_from`, as
  `SchemaCandidateBuilder._kinds_with_the_attributes_of` does.

**Names from before a rebase**: the planner reads the default branch's renames since the current
`branched_from` only. A rename that the default branch made before the branch's last rebase is
applied to the branch's stored operations by that rebase (R26), so the planner never reads an
operation in older names.

**Operations left out**, each with a reason:

| Case | Reason stored |
| --- | --- |
| A removal of an element that the target side already removed (FR-006) | `already_removed_on_default_branch`, or `already_removed_on_branch` |
| A change to an element that the target side removed, when a later schema change of the same side also removes it (design document, skip rule) | `removed_on_default_branch`, or `removed_on_branch` |
| An addition of a kind that the target side already has, when its definition equals the target's (design document, project B, "An add whose target exists"; see "Additions that the target side already has"). The later operations of the same side on the kind are left out with it. When the definition differs, the earlier operations of the same side on the kind take the same reason, and the step of the side's last schema change on the kind holds the refusal (see "Choices where the rules above are open"). An attribute or a relationship that the target side already has is refused, and no operation takes this reason for it (owner, 2026-12-07) | `already_exists_on_default_branch`, or `already_exists_on_branch` |
| An addition of a kind or element that the target side already has, when a later schema change of the same side removes the element. The later operations of that side on the element, and the removal, are left out with it. For an attribute or a relationship, "already has" also covers a name that the target side gave another element by a rename (see "Two different elements under one name") | `added_and_removed_on_branch`, or `added_and_removed_on_default_branch` |
| A rename of a kind or element that the same side added with a name that the target side already has, when its last name is one that the target side does not have. The addition is applied with the last name (see "Additions that the target side already has") | `included_in_addition` |
| A rename of a kind that the target side also renamed, when both sides give it the same last name (FR-021). An attribute or a relationship that both sides renamed is refused, whatever the two names (owner, 2026-12-07 and 2026-12-08) | `already_renamed_on_default_branch`, or `already_renamed_on_branch` |
| An operation on a property whose conflict is resolved in favour of the other side (FR-024) | `conflict_resolved_for_default_branch`, or `conflict_resolved_for_branch` |

**Additions that the target side already has** (owner, 2026-12-03; FR-024): "already has" means
a kind or element that the target side added after `branched_from`, found through the target's
lineage and not by name in its current schema (owner, 2026-12-05). For an attribute or a
relationship, it also means a name that the target side gave another element of the kind by a
rename after `branched_from` (2026-12-08; "Two different elements under one name"). An element
that both sides have had since `branched_from` under the same name is not such an addition, so the
side's removal or rename of it and its later addition of the same name apply in order. Two cases
follow from it:

- "remove `serial`, then add `serial`" on the branch, with no change to `serial` on the default
  branch: the default branch ends with `serial` as the branch's addition defines it;
- "rename `serial` to `serial_no`, then add `serial`": the default branch ends with `serial_no`
  and the new `serial`.

Comparing with the target's current schema left the branch's addition out when it equalled the
old `serial`, so the removal ran and `serial` was lost with no error, or refused the merge when
it differed. The prototype found this, and both cases passed on the stack after the fix
(`prototype-findings.md`). These are rare cases, but the result without the rule is a silent loss.

The planner reads such an addition with the later operations of the same side on the kind or the
element, in the same schema change and in the later ones, and follows it through that side's
renames.

- When a later operation removes the kind or the element, the addition, the later operations on
  it and the removal are left out, and the target side keeps its own.
- When a later operation renames it to a name that the target side did not add (owner,
  2026-12-04), the addition is applied with the last name, the renames are left out with the
  reason `included_in_addition`, and the other later operations are applied, moved to the last
  name by the lineage. The target side keeps its own. Today's merge gives the same result: on
  2026-12-04, on a local stack, both branches added `asset_tag`, the branch renamed its
  `asset_tag` to `tag`, and the default branch held `asset_tag` and `tag` after the merge, each
  with its own vertex.
- Otherwise, for an attribute or a relationship, the merge is refused, whatever the two
  definitions (owner, 2026-12-07; below). The step that holds the addition gets the refusal, and
  no operation is left out.
- Otherwise, for a kind, the planner compares one definition with the target's: the definition
  that the addition states, with the values that the later operations set.
  - When the two are equal, the addition and the later operations on the kind are left out.
  - When they differ, the step of the side's last schema change that changes the kind gets a
    refusal, and the earlier operations on the kind are left out.
  - The `number_pool_id` in the `parameters` of a NumberPool attribute of the kind is not
    compared. The number pool synchronizer (`pools/schema_number_pool_synchronizer.py`) writes it
    into the stored schema of each branch and stores no schema change, so the target side holds
    an ID that the stored addition of the other side does not.

**An attribute or a relationship that both sides add is refused** (owner, 2026-12-07, after the
defect that T060 found): "we should really be blocking any merge that adds an attribute that
already exists on the default branch. Same with relationships. The design supports this in several
places as part of handling renames correctly, but we should really just block it. It's a rare edge
case, so this isn't going to break anyone's workflow."

The defect: each branch's migration wrote an attribute vertex of its own on every node of the
kind, and the graph merge copies the branch's vertex next to the default branch's. With the
comparison, the planner accepted the merge when the two definitions were equal.

What was run on 2026-12-07, at commit `97d6d2458e`, each case with a node that existed before the
branch, through the `BranchMerge` mutation, with `collect_graph_violations` after the merge:

| Case | Result before the refusal | The planner now |
| --- | --- | --- |
| Both branches add the optional Text attribute `asset_tag` to `TestingPerson` | Merged. The node held two `asset_tag` attributes on the default branch (`duplicate_attributes`) | Refuses |
| Both branches add the relationship `tags` to `TestingManufacturer`, and each branch adds one peer to the node | Merged. No violation, one relationship `tags` in the schema, and the node held both peers | Refuses, by the owner's rule |
| Both branches rename the attribute `material` of `TestingInterior` to `fabric` | Merged. The node held two `fabric` attributes on the default branch (`duplicate_attributes`) | Refuses |
| Both branches rename the relationship `persons` of `TestingTag` to `people` | Merged. No violation on `TestingTag`, and the node kept its peer. The check also read `TestingPerson`, and listed the violation that the first case left there | Refuses since 2026-12-08, by the owner's rule ("Two different elements under one name") |
| Both branches add `asset_tag` to `TestingCar`, and the branch then removes it | Merged. The node held one `asset_tag` attribute, and no violation | Not changed: this is a way out |
| Both branches add `serial` to `TestingCar`, the branch sets a value on the node and then renames its attribute to `serial_no` | Merged. The node held one `serial` and one `serial_no` attribute, and no violation | Not changed: this is a way out |

The rules that follow:

- The refusal does not depend on the two definitions: an equal definition is refused, and so is
  a definition that differs only by `number_pool_id`, `order_weight` or `id`.
- "Already has" keeps its meaning: the target side added the element after `branched_from`,
  found through the lineage. Both sides removing `weight` and adding `weight` again is therefore
  refused too.
- The text names the element, the kind and the ways out that were run:
  - "Both branches added the attribute 'asset_tag' of 'TestingDevice'. Remove it on the branch, or
    rename it on the branch.";
  - "Both branches added the relationship 'labels' of 'TestingDevice'. Remove it on the branch.".
- The text of a relationship does not name the rename. A relationship keeps its identifier when it
  is renamed, both relationships get the same identifier from their kind and their peer, and
  schema processing refuses one identifier twice on a kind ("Identifier of relationships must be
  unique for a given direction"). The rename still merges when the two relationships were added
  with different identifiers.
- An element is named as the target side names it. When the side renamed its addition to a name
  that the target side added, the text names that last name.
- One side adds an attribute under a name that the other side gave to another attribute by a
  rename: the merge was already refused, in both directions, by the applier's error ("Schema
  operation 0 (element_add) adds 'vendor' to the attributes of the kind TestingDevice, which the
  schema already has."). Since 2026-12-08 the planner refuses it with a text of its own ("Two
  different elements under one name").
- A kind that both sides add is not part of the decision, and keeps the comparison.

Example:

1. The default branch adds `asset_tag` as Text. The branch adds `asset_tag` as Number.
2. The merge is refused, and the text names `asset_tag`, the kind and the two ways out.
3. The schema owner loads a schema on the branch that changes `asset_tag` to Text. The merge is
   refused again with the same text. Until 2026-12-07 this load cleared the refusal.
4. The schema owner loads a schema on the branch that renames `asset_tag` to `tag`, or that
   removes `asset_tag`. The merge succeeds.

**Two different elements under one name** (owner, 2026-12-08; T060b): "we need to block two
different relationships having the same name, because every relationship needs a unique name on a
given schema. Otherwise, code that tries to update the relationship could be pointing at one of
two different relationship schemas." For a relationship that both branches rename to the same
name: "if [this case] is no longer handled by diff conflict detection, then we need to block this
or make a conflict that the user can resolve."

What was run on 2026-12-08, at commit `cb7786fb83`, before the change. Each functional case ran
through the `BranchMerge` mutation, with a node from before the branch that holds a peer through
the relationship. The conflicts were read from the diff of the branch, the `SchemaRelationship`
vertices from the database, and the graph was checked with `collect_graph_violations`:

| Case | Conflict in the diff | The planner before the change | Direct merge | The planner now |
| --- | --- | --- | --- | --- |
| A. The branch adds the relationship `links` of `TestingInterior`; the default branch renames `cars` to `links` | No | Refused both directions, with the applier's error | Refused. The default branch kept one relationship `links` | Refuses, with a text that names both relationships |
| A, other direction. The default branch adds `things` to `TestingPerson`; the branch renames `cars` to `things` | No | Refused both directions, with the applier's error | Refused. The default branch kept one relationship `things` | Refuses, with a text that names both relationships |
| B. The branch renames `cars` of `TestingTag` to `items`; the default branch renames `persons` to `items` | No | Refused both directions, with the applier's error | Refused. The default branch kept one relationship `items` | Refuses, with a text that names both relationships |
| B for attributes. The branch renames `color` of `TestingCar` to `info`; the default branch renames `description` to `info` | Yes: one conflict on the value of `info` for each car | Refused both directions, with the applier's error | Refused | Refuses, with a text that names both attributes |
| C. Both branches rename `customers` of `TestingManufacturer` to `clients`, and the branch adds a peer | No | Not refused: the renames were left out | Went through. One `SchemaRelationship` vertex `clients`, the node held both peers, no violation | Refuses |

The applier's error was "Schema operation 0 (element_add) adds 'links' to the relationships of the
kind TestingInterior, which the schema already has." for an addition, and the same text with
`element_property` for a rename. It names the kind and the name, and neither the second element
nor a way out.

How the schemas were built: a rename keeps the identifier of a relationship, and a kind cannot
hold one identifier twice for one direction, so the two relationships of each case have different
identifiers. In case A the added relationship has another peer than the renamed one
(`testinginterior__testingperson` and `testingcar__testinginterior`). In case B the two renamed
relationships have different peers (`testingcar__testingtag` and `testingperson__testingtag`).
No case was refused by the schema load of a branch.

The rules that follow:

- The planner refuses, in both directions and before any write, when a merge would leave two
  different attributes or two different relationships under one name on a kind:
  - one side adds the element and the other side renamed another element to that name (case A);
  - each side renamed a different element to that name (case B).
- "The target side gave the name" is read from the target's lineage and its current schema: the
  target side holds the element under that name, and either added it after `branched_from` or
  renamed another element to that name. An element that the source side removed, in the same
  schema change or an earlier one, does not count: the removal frees the name on the target side
  before the step, and the rule on an element that one side removed and the other changed decides
  that merge.
- The refusal lands on the step of the addition, or on the step of the rename to the name. A
  rename on the branch to another name afterwards does not clear the refusal of a rename, because
  the step of the first rename still cannot be applied.
- The text names the kind, the name, both elements and what each side did, the branch first, so
  both directions hold the same sentence:
  - "The branch added the relationship 'labels' of 'TestingDevice', and the default branch renamed
    the relationship 'spare_sfps' of 'TestingDevice' to 'labels'. Remove 'labels' on the branch, or
    rename it on the branch.";
  - "The branch renamed the relationship 'spare_sfps' of 'TestingDevice' to 'labels', and the
    default branch added the relationship 'labels' of 'TestingDevice'. Make the branch's changes
    again on a new branch without the rename.";
  - "The branch renamed the relationship 'spare_sfps' of 'TestingDevice' to 'items', and the
    default branch renamed the relationship 'tags' of 'TestingDevice' to 'items'. Make the branch's
    changes again on a new branch without the rename.".

  The texts for an attribute read "the attribute" in place of "the relationship".
- The ways out of the first text are the ways out of an addition that the target side already
  has: a later removal on the branch leaves the addition out (`added_and_removed_on_branch`), and
  a later rename on the branch applies the addition under its last name (`included_in_addition`).
  Before the change, neither cleared the applier's error. Both were run on 2026-12-08 with a node
  from before the branch: after the removal, `TestingInterior` held one relationship `links` and
  the node kept its peer; after the rename to `owners`, the kind held `links` and `owners`, each
  with its own identifier, and the node held its peer through each. The text names the rename
  for a relationship too, because the two relationships have different identifiers.
- A relationship that both sides renamed to the same name (case C) is refused as the attribute
  is, with the same text: "Both branches renamed the relationship 'customers' of
  'TestingManufacturer' to 'clients'. Make the branch's changes again on a new branch without the
  rename." The diff reports no conflict for it, because `core/diff/conflicts_enricher.py` reports
  no conflict when both sides set the same value, so no reviewer can select a side. The refusal
  in the planner was taken in place of a new conflict in the diff because it is the smaller
  change: one condition in the rule on a rename on both sides.
- A kind that both sides renamed to the same name is not part of the decision, and its renames
  are still left out.

**Refusals**:

- A change to an element that the default branch removed, when no later schema change of the
  branch removes it. The text tells the user to remove the element on the branch as well.
- An attribute or a relationship that both sides renamed, whatever the two last names, and a kind
  that both sides renamed, when the two last names differ (FR-021; owner, 2026-12-03, 2026-12-07
  and 2026-12-08). The planner finds this case from the two lineages, which hold the last name of
  each element on each side, so it does not depend on a conflict in the diff.
  - When the two last names differ, the text names the element and both new names.
  - When both sides gave an attribute or a relationship the same last name, the text names the
    element and the new name, and tells the user to make the branch's changes again on a new
    branch without the rename. For an attribute, each side's rename wrote an attribute vertex of
    its own, under the new name, on every node of the kind, and the merge left a node from before
    the branch with two (table above). A rename on the branch to the default branch's name
    therefore no longer clears the refusal. For a relationship, the merge left no duplicate, and
    the refusal follows the owner's rule of 2026-12-08 ("Two different elements under one name").
  - When both sides gave a kind the same last name, the renames are left out (table of the
    left-out reasons).
- A rename of an attribute or a relationship to a name that the target side gave another element
  of the kind, by an addition or by a rename, as "Two different elements under one name" states.
- An addition of an attribute or a relationship that the target side already has, whatever the
  two definitions, and an addition of a kind that the target side already has with a different
  definition, as "Additions that the target side already has" states. The text of a kind names
  the kind and the properties that differ. The design document leaves such an addition out
  without a comparison. The comparison was added because, without it, an attribute that one
  branch adds as Text and the other as Number merges with no migration and no error.
- A conflict on a schema vertex that is not resolved, or that cannot be resolved (R6). The step
  that holds the operation gets the reason, so the before-merge result shows it. When the branch
  removed an element that the default branch changed, the text names the two ways out (owner,
  2026-12-03): remove the element on the default branch as well, or make the branch's changes
  again on a new branch without the removal. After the removal on the default branch, the diff
  reports no conflict, because both sides have the same action on the vertex
  (`core/diff/conflicts_enricher.py`), and the branch's removal is left out (FR-006).
- A relationship that one side added with a `peer`, or a kind that one side added or changed
  with an `inherit_from`, that names a kind the other side renamed, when no later schema change of
  the adding side moves the reference (FR-036; owner, 2026-12-04; written on 2026-12-06). The step that
  fails is the rename, applied to the schema of the side that added the reference. The renaming
  side moved its own references in the same schema load, so its stored operations hold no
  operation for a reference that only the other side has. The mover (above) moves the adding
  side's operations into the renaming side's names, so the step of the other direction builds;
  it does not change the adding side's schema that the rename step starts from. The planner finds
  the case from the kinds that the step renames and, in the schema that the step starts from,
  every schema property whose value names a kind (at least `peer`, `inherit_from`, `parent`,
  `children`, `hierarchy`), listed from the schema definitions (T073c), before it builds the
  step's candidate. The text names the element, the old kind
  and the new kind, and says which side renamed it: "The relationship 'device' of 'InfraInterface'
  refers to the kind 'InfraDevice', which the default branch renamed to 'InfraHardware'. Rebase the
  branch." When the branch renamed the kind, the text ends "which the branch renamed to '<new>'.
  Make the branch's changes again on a new branch without the rename." (owner, 2026-12-08, T108).
  Whether the rebase clears the first text needs a rebase after a rename, which is settled in [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) (owner, 2026-12-06; FR-035;
  `tasks.md`, "Follow-up: the rebase after a rename"). The prototype checked the references only after schema
  processing failed, so an unrelated failure in the same step could be given this text; the
  check runs first for that reason.
- An addition of a `NumberPool` attribute to a kind that the other side renamed, in both
  directions (owner, 2026-12-06; R8, "The number pool path"). The step that holds the addition
  gets the refusal, before its candidate is built. The text names the attribute, the kind as it
  was at `branched_from` and its new name, and ends with the advice to rebase the branch: "The
  branch added the NumberPool attribute 'counter' to the kind 'TestingTag', which the default branch
  renamed to 'TestingMarker'. Rebase the branch." When the default branch adds the attribute, the
  text starts "The default branch added" and reads "which the branch renamed to '<new>'". A
  `NumberPool` attribute added to a kind that no side renamed is not refused.
- An addition of a `NumberPool` attribute to a generic when the other side renamed a kind that
  inherits from that generic, in both directions (owner, 2026-12-08, decision 6 of the
  implementation report; T032b). The migration of the attribute reaches the nodes of the
  inheriting kind, so the reason of the rule above applies. The planner reads the inheritance
  from the target side's schema as the merge found it, and names the first such kind in the order
  of its name at `branched_from`. The text names the attribute, the generic, the renamed kind as
  it was at `branched_from` and its new name, and ends with the advice to rebase the branch: "The
  branch added the NumberPool attribute 'counter' to the generic 'TestingInterface', and the default
  branch renamed the kind 'TestingPhysicalInterface', which inherits from it, to
  'TestingPhysicalPort'. Rebase the branch." Not covered: a kind that inherits from the generic on
  the adding side only, because that side made it inherit after `branched_from`.
- A rename of an attribute or a relationship of a kind that the other side renamed, or of a
  generic that such a kind inherits, in both directions (owner, 2026-12-08; commit
  `d9281be1b5`). The step that holds the rename of the field gets the refusal. Reason, run on
  2026-12-08: the branch renames `TestingTag`, which holds a node from before the branch, and
  changes the node's value; the default branch renames the attribute. The merge applied the kind
  migration and the rename to different vertices of the node, and the API then read the value
  from before the branch. The diff lists no field of a node whose kind the branch changed, so the
  first refusal of FR-034 (R29) cannot see the value change, and the rule refuses on the schema
  changes alone, also when no value changed. Text: "The default branch renamed the attribute
  'description' of 'TestingTag' to 'summary', and the branch renamed the kind 'TestingTag' to
  'TestingLabel'. Make the branch's changes again on a new branch without the rename."; for a
  generic: "..., and the default branch renamed the kind 'TestingPhysicalInterface', which inherits
  from 'TestingInterface', to 'TestingPhysicalPort'. ...". A rename of a field of a kind that no
  side renamed is not refused.
- An operation that the applier refuses for another reason. The text is the applier's error. The
  position in that text is the place of the operation among the operations that the step
  applies, which differs from its stored position when the step leaves out an earlier operation.

**Choices where the rules above are open** (prototype, 2026-12-05; owner, 2026-12-06):

- When the addition of a kind differs from the target's, the earlier operations of the same side
  on the kind are left out with the reason `already_exists_on_default_branch` or
  `already_exists_on_branch`; the step of the side's last schema change on the kind holds the
  refusal. The reason shows in the before-merge result only, because the merge is refused.
- The definitions of two kinds are compared on their processed values, ignoring `order_weight`
  (each side places a new element after its own elements), `id` (each side's vertex has its own)
  and `number_pool_id` (above). Each attribute of the kind is compared with the parameters of its
  own kind, as a schema read from the database holds them (2026-12-07, found by T060): a schema
  in memory keeps the parameters of the first kind of an attribute whose kind a later load
  changed (`core/schema_change/replay/schema_reader.py::ReplaySchemaReader.definition`; commit
  `8a05e9c41e`).
- The refusal of FR-021 lands on the step of the branch's first rename of the element: it is the
  first step that cannot be built, because the element's name at `branched_from` no longer exists
  on the default branch. The later steps are "not checked". The refusal of an attribute or a
  relationship that both sides add lands on the step of its addition, for the same reason. The
  rule for a kind that both sides add refuses on the last schema change instead, because there
  the earlier steps can be built.

Decided without the owner while implementing the planner (2026-12-07), for the owner to verify:

- The name mover takes the names of the operation's own side as a second argument (above, "Names
  are followed through the renames of each side"). The contract stated one lineage and two
  meanings for it.
- Refusal texts that R5 describes without a wording:
  - "The default branch removed the attribute 'weight' of 'TestingDevice', which the branch
    changed. Remove it on the branch as well.";
  - "The branch removed the attribute 'weight' of 'TestingDevice', which the default branch
    changed. Remove it on the default branch as well, or make the branch's changes again on a new
    branch without the removal.";
  - "Both branches renamed the attribute 'manufacturer' of 'TestingDevice': the branch to 'maker',
    the default branch to 'vendor'. Make the branch's changes again on a new branch without the
    rename.";
  - "Both branches added the kind 'TestingRack' with different values of: attributes, label. Set
    the same values on the branch, or rename the kind on the branch.";
  - "The conflict on the property 'label' of the attribute 'manufacturer' of 'TestingDevice' is not
    resolved. Select the branch to keep for this conflict in a proposed change, and merge the
    proposed change.". `SchemaPropertyResolution` holds no difference between a conflict that is
    not resolved and one that cannot be resolved, so both get this text.

  The advice of the last three texts, the past tense and the quoted kind names were set by the
  owner on 2026-12-08 (T108). A kind is named "the kind 'TestingTag'", and a relationship "the
  relationship 'device' of 'TestingInterface'". Each element is named as it was at `branched_from`, except an added element,
  which is named as the target side names it.
- A conflict on the vertex itself (`property_name` is `None`) is matched to no operation. The
  rule on an element that one side removed and the other changed gives the refusal for it.
- A conflict on a property refuses, or leaves out, an operation on that property and an
  operation on a property nested in it: a conflict on `parameters` covers an operation on
  `parameters.max_length`.
- When one step has refusals from several rules, it holds the first one in this order: an
  addition that the target side already has, a change to a removed element, a rename on both
  sides, a rename to a name that the target side gave another element, a conflict, a
  `NumberPool` attribute on a renamed kind, a reference to a renamed kind, a rename of a field of
  a renamed kind.
- Nodes of a renamed kind (owner, 2026-12-08; T073h; the fix in the graph merge is [IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712)). Not a rule of the planner: `MergeSchemaGate`
  runs `RenamedKindNodeChangeDetector` after the plan, together with the detector of FR-034 (R29),
  and before the data conflict gate. It refuses a merge in which one side renamed a kind and the
  other side changed, after `branched_from`, a node of that kind that was on the default branch at
  `branched_from`. The graph merge (`BulkMergeNodeExistenceQuery`) closes only the edges of the
  node's old vertex that the renaming side deleted, so the other side's later edges stay on the
  old vertex, where no read reaches them. Runs of 2026-12-08:
  - the branch renamed the kind: the default branch adding an attribute and setting it left two
    active attributes of that name; adding a peer, or adding a relationship and setting a peer,
    lost the peer; deleting the node brought it back under the new kind, with no value and no
    peer. All are refused. Changing the value of an attribute that existed at `branched_from`
    merged correctly, and is not refused. Removing an attribute through a schema change merged
    correctly too: the merge replays the removal on the new vertex. It is not refused, so a
    deleted `HAS_ATTRIBUTE` edge of the default branch does not count (owner, 2026-12-08);
  - the default branch renamed the kind: the branch adding an attribute and setting it lost the
    value, and is refused. Setting a peer, adding a relationship and setting a peer, deleting the
    node and changing a value merged correctly, and are not refused.

  Texts, with the first `SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES` IDs and the total:
  "The branch renamed the kind 'TestingTag' to 'TestingLabel', and the default branch deleted,
  added an attribute to or changed the peers of 1 node of that kind
  (<ID>). Make the branch's changes again on a new branch without the rename." and "The default
  branch renamed the kind 'TestingTag' to 'TestingLabel', and the branch added an attribute to 1
  node of that kind (<ID>). Make the branch's changes again on a new branch created after the
  rename." The second advice does not say to rebase: whether a rebase after a kind rename keeps an
  attribute that the branch wrote on the node's old vertex is not known (FR-035, IFC-3697).

  Decided without the owner (T073h), for the owner to verify: a node that the other side created
  after `branched_from` is not counted, because no run covered it; when the default branch renamed
  the kind, an attribute that the branch removed is not counted, for the same reason; only edges
  on the default branch, not on the global branch, are read for the default branch's side.
  When one schema change adds several elements that the target side already has, the step names
  the first one in the stored order of its operations.
- The rule on a rename on both sides reads the name that the element has on the side after its
  last schema change. A side that renamed an element and then gave it its first name again is
  still compared with the other side's name.
- An operation in the schema change of an addition, placed after the addition and naming the
  added element, belongs to that addition when the side held no element of that name before the
  schema change. Otherwise it names the earlier element, as "Names before and after the load"
  states.
- An addition whose kind the same side removes in a later schema change is left out with
  `added_and_removed_on_*`, with the later operations on the added element. The removal of the
  kind is applied.
- With the direction `direct`, the schema changes are read as the branch's, and the schema as
  the default branch's (R28).
- `plan_direction` receives no schema of the default branch, so each candidate is built with the
  schema that its step starts from as the default branch's schema. Schema processing then does
  not compare a new `NumberPool` attribute with the scoped pool of the default branch.
- `SchemaReplayPlan.final_schema` is `None` when a step of either direction is refused, and the
  default branch's schema as given when the branch has no schema change.

Decided without the owner while implementing the refusal of an attribute or a relationship that
both sides add (2026-12-07, T060a), for the owner to verify:

- The three texts: the two texts of "An attribute or a relationship that both sides add is
  refused", and "Both branches renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor'.
  Make the branch's changes again on a new branch without the rename.".
- The text for an attribute that both sides renamed to the same name does not tell the user to
  rebase. Whether a rebase clears this refusal is not known: a rebase after a rename on the
  default branch is delivered with [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697).
- The text for an attribute that both sides renamed to different names named no way out. Its way
  out until 2026-12-07, a rename on the branch to the default branch's name, now gives the second
  text. Since T108 (owner, 2026-12-08) it tells the user to make the branch's changes again on a
  new branch without the rename.
- The refusal reads "the target side added the element" from the lineage, as the comparison did,
  and not "the schema at `branched_from` did not hold the name", which is how T060a states the
  rule. The two differ in one case: both sides remove an attribute and add it again. The lineage
  refuses it; before, the planner left the second addition out when the two definitions were
  equal. No functional test ran this case.
- The ways out in the two texts are actions on the branch only. The planner also accepts the
  same sequences on the default branch (a unit case for each).
- A kind that both sides added or renamed is not changed. A relationship that both sides renamed
  to the same name was not changed by T060a, and is refused since T060b.
- No left-out reason was removed: a kind that both sides add still gives `already_exists_on_*`,
  and a kind that both sides renamed to the same name still gives `already_renamed_on_*`.

Decided without the owner while closing the remaining ways to two elements under one name
(2026-12-08, T060b), for the owner to verify:

- The four texts of "Two different elements under one name". The first names the element to
  remove or to rename ("Remove 'labels' on the branch"), where the text of an element that both
  sides add reads "Remove it on the branch".
- The rule covers attributes as well as relationships: the same planner code decides both, and
  the applier's error for an attribute named neither the second attribute nor a way out.
- The meaning of "already has" is wider for an attribute and a relationship ("Additions that the
  target side already has"). It gives the first text its two ways out, which the applier's error
  did not have: before, the merge stayed refused after the branch removed or renamed its
  addition.
- When the default branch adds the element and the branch renamed another element to its name,
  the text tells the user to make the branch's changes again on a new branch without the rename.
  The planner also accepts a later removal or rename of the addition on the default branch (a
  unit case for each, for a relationship). The text does not name it, as the texts of T060a name
  actions on the branch only.
- A rename of an element that its side added, to a name that the other side also added, is
  refused with the text of an element that both sides add, because both sides added an element
  under that name.
- Not changed, and not part of the owner's rule: one side adds an attribute and the other side
  adds a relationship of the same name. Schema processing refuses the step: "TestingDevice: Names
  of attributes and relationships must be unique : ['labels']" (read from the planner on
  2026-12-08, not run through a merge).
- Not changed: the description of the reasons `already_renamed_on_*` in the GraphQL schema reads
  "Both sides renamed the element, and gave it the same last name." Since T060b only a kind takes
  these reasons. Changing the description changes the generated GraphQL schema, so it is left
  for the owner.
- The functional scenario for a relationship that both branches renamed to the same name did not
  use a proposed change: the diff reports no conflict, so there is nothing for a reviewer to
  select.

Decided without the owner while implementing the refusal for a reference to a renamed kind
(2026-12-07, T073c), for the owner to verify:

- The list of the properties whose value names a kind is complete. Checked against
  `core/schema/definitions/internal.py`: `inherit_from`, `hierarchy`, `parent` and `children` of a
  node, `used_by` of a generic, `peer` and `hierarchical` of a relationship. `menu_placement`
  names a menu item, not a kind, and no property of an attribute names a kind.
- The refusal does not check `used_by`. Schema processing calculates it again from
  `inherit_from` in each step, so a rename never leaves it naming a missing kind. Example: the
  branch adds the generic `TestingPluggable` and makes `TestingPhysicalInterface` inherit from it,
  and the default branch renames `TestingPhysicalInterface`. `used_by` of `TestingPluggable`
  names the renamed kind on the branch only, and both directions build. With `used_by` checked,
  this merge would be refused. The name mover still moves `used_by`.
- The refusal does not check a relationship that a kind inherits from a generic. Schema
  processing copies it again from the generic, with the `peer` that the renaming side set there.
- Which references are refused: a value of the target side's schema that names a kind the other
  side renamed, when the schema at `branched_from` does not hold the same value on the same kind
  or relationship (found through the target side's lineage, so a holder that the target side
  renamed is still found). The side that renamed the kind moved every reference that the schema
  at `branched_from` held. This covers a relationship or a kind that the target side added, and a
  property that the target side changed (`inherit_from` of an existing kind, `peer` of an
  existing relationship).
- The planner reads the target side's schema as the merge found it, which is the schema that the
  first step of the direction starts from, and not the schema after the earlier steps of the
  same direction. The two hold the same references of the target side; the second also holds the
  references that the renaming side added itself, which its own rename moves.
- The step that holds the refusal is the first schema change of the renaming side that renames
  the kind. The text names the last name that this side gave the kind. A kind that the side
  renamed and then removed, or renamed back to its first name, gets no refusal from this rule;
  the applier's error refuses the step.
- The text names one kind or one relationship: the first in the order of the kinds' names, the
  properties of a kind before its relationships. A kind is named "The kind 'TestingShelf' refers
  to the kind 'TestingInterfaceHolder', which the default branch renamed to 'TestingChassis'.
  Rebase the branch." When the branch renamed the kind, the text ends with the advice to make
  the changes again without the rename (owner, 2026-12-08, T108): "... which the branch renamed to
  'TestingChassis'. Make the branch's changes again on a new branch without the rename."

The steps after a refused step are marked "not checked", because their schema cannot be built.

**Checks of each step**: the planner builds the schema of each step with
`core/schema_change/candidate.py::SchemaCandidateBuilder.from_operations`, which processes the
schema, runs `validate_node_deletions` and `validate_update`. `from_operations` gains the argument
`enforce_update_support`, which is off for a schema change whose source is `core_schema_update`
(spec, Edge Cases).

**Alternatives considered**:

- Building the steps of the direction "default branch on branch" from the default branch's own
  history. Rejected for the reason above.
- Refusing every operation whose target is not found. Rejected because a rename on the default
  branch would refuse a merge that changes only the label of the same attribute.

## R6. Resolved conflicts are read from the diff and mapped by name

**Decision**: `SchemaConflictResolutionReader` reads the conflicts of the branch's diff
(`core/diff/repository/repository.py::DiffRepository.get_all_conflicts_for_diff`) on the four
schema kinds. For each one it returns the kind and element that the vertex had at `branched_from`,
the property, and the selected branch. It finds the kind and element by looking up the vertex ID in
the schema at `branched_from`. The planner then works with names only.

The reader also returns the conflicts on schema vertices that are not resolved or that cannot be
resolved, and the planner gives the step of the operation a refusal with that reason. A before-merge
result therefore never reads "Passes" for a schema change that FR-024 refuses.

The data conflict gate of the entry point (R11) handles the conflicts on data. It runs after the
plan.

A conflict on a property that no operation names, such as the calculated `used_by`, selects
nothing and refuses nothing, whether it is resolved or not: the final value comes from processing
the schema (owner, 2026-12-05). Example: each side adds a different kind that inherits from the
same generic, and the diff reports a conflict on `used_by` of the generic's vertex. The merge of a
proposed change still asks the reviewer to select a branch for it, as today, and the selection
changes nothing.

**Reason**: the diff identifies a schema vertex by its ID, and the operations identify an element
by its name. The schema at `branched_from` holds both for every element that can conflict, because
only an element that existed on both branches can be changed on both.

**Not tested in the spikes**: the design document says that the second spike mapped conflicts by
vertex ID. The plan has unit tests for the mapping and one functional test for a conflict resolved
in favour of each branch.

## R7. A step's nodes are described by a small scope, and resolved where the work runs

**Decision**: a step runs on a `MigrationNodeScope`. The direction of the step and the branch
support of the data that each migration writes decide the nodes (owner, 2026-12-04, for the
branch support).

| Direction | Data that the migration writes | Nodes | Scope |
| --- | --- | --- | --- |
| Branch on default branch | branch-aware | created on the default branch after `branched_from` and before the merge | a window `[branched_from + 1 microsecond, merge timestamp)` on the `from` of the `IS_PART_OF` edges of the default branch |
| Branch on default branch | of a branch-agnostic kind | created after `branched_from` and before the merge | the same window, on the `IS_PART_OF` edges of the global branch |
| Branch on default branch | branch-local: a branch-local kind, or a branch-local attribute or relationship on any kind | every node of the kind on the default branch | no scope, as today's merge |
| Default branch on branch | any | every node that the merge copied from the branch, created or changed | the nodes of the branch's diff, without the four schema kinds |

Branch-local data is rare, and the check costs no query: the flow reads the branch support from
the schema of each migration. When no migration of a step writes branch-local data, every
migration of the step runs on the scope.

The rule for branch-local data applies to the direction "branch on default branch" only. In the
direction "default branch on branch", every migration uses the nodes of the diff: the branch's
branch-local data is never merged, and a node copied from the branch that lacks the default
branch's branch-local data is in the diff. A branch-agnostic attribute on a branch-aware kind
follows the first row: its nodes are found by their `IS_PART_OF` edge on the default branch.

A step holds one scope. The flow `core/migrations/schema/tasks.py::schema_apply_migrations`
resolves it to node IDs with one read, passes the IDs to its tasks inside `quote()`, and runs a
migration whose data is branch-local with no scope. The branch support comes from the new schema
of the migration: the kind's `branch` for a migration of a node, and the `branch` of the
attribute or relationship for a migration of an element, which schema processing sets from the
kind when the schema file leaves it out. `SchemaApplyMigrationData` gains `node_scope`. The
validations take no scope: the before-merge result and the final check of a merge read every node
(R9).

**What the test of 2026-12-04 showed**: a local stack, with today's merge. A branch added an
attribute with a default value to a branch-aware, a branch-agnostic and a branch-local kind, and
in a second run a branch-local attribute to a branch-aware kind. The diff was read after
`DiffUpdate` with `wait_until_completion`.

| Node | In the branch's diff | In the window on the default branch | What wrote the attribute on the default branch |
| --- | --- | --- | --- |
| Branch-aware, existed before the branch | yes | no | the merge |
| Branch-aware, created on the branch | yes | no | the merge |
| Branch-aware, created on the default branch after the branch's load | no | yes | the merge's migration |
| Branch-local kind, existed before the branch | no | no | the merge's migration only; the branch's migration wrote on the branch |
| Branch-aware, existed before the branch, branch-local attribute | no | no | the merge's migration only; the branch's migration wrote on the branch |
| Branch-agnostic, existed before the branch | no | no | the branch's load, on the global branch |
| Branch-agnostic, created after the branch's load | no | no; its `IS_PART_OF` edge is on the global branch | the merge's migration only |

The last three rows, without the decision above, are nodes that no step runs on.

**Reason**:

- The first set is the one that the second spike ran (design document, F2, "Node set for each
  step"). Nodes that existed before `branched_from` are not in it: the branch's migrations ran on
  them on the branch, and the graph merge copied the result. This holds for branch-aware data
  only. The diff reads no branch-local data (`core/query/diff.py`), so no graph merge copies it,
  and a migration of an attribute on a branch-agnostic kind writes on the global branch when the
  branch loads its schema (`core/migrations/query/attribute_add.py`).
- For a branch-local kind, every node of the kind is branch-local, so no set smaller than every
  node of the kind is correct. For a branch-local attribute or relationship on a branch-aware
  kind, no node on the default branch holds the element, so every node of the kind needs it. The
  rule is applied to each migration and not to the step, so the other migrations of the step keep
  the window. A node on which a migration runs a second time keeps its data
  (`test_migration_second_run.py`).
- The second set is wider than the spike's, which held only the nodes created on the branch. The
  owner chose it on 2026-11-26. Example: the branch renames `model` to `hardware_model`, and the
  default branch changes the kind of `model`. A device that existed before the branch gets
  `hardware_model` with its old value from the branch. With the spike's set, the kind change runs
  only on the devices created on the branch, and the older device keeps a value of the old kind.
  With the wider set it runs on both.
- The nodes of the diff are the nodes that `DiffMerger.merge_graph` already reads for its metadata
  update (`DiffRepository.get_affected_node_uuids`). The diff stays readable until the merge marks
  it as merged, which happens after the last step.
- `dev/guidelines/backend/prefect-payloads.md` forbids a parameter of a flow whose size grows with
  the data, and says that `quote()` does not protect a flow parameter. Both forms of the scope are
  a few values. The task `schema_path_migrate` already documents that its `node_ids` arrive inside
  `quote()`.
- A kind migration replaces a node's vertex and keeps its UUID
  (`core/migrations/query/node_duplicate.py`). The closed `IS_PART_OF` edge of the replaced vertex
  keeps its `from`, so the window still finds the UUID in a later step.

The window form leaves out a node whose UUID has an `IS_PART_OF` edge on the branch that starts
before the window. Such a node existed before `branched_from`, and a kind migration of the default
branch replaced its vertex inside the window. A node that was created and deleted inside the window
is returned: each migration selects active nodes only.

A scope that resolves to no node changes no node: each migration record of the step is
`applied` with a count of 0. Each migration still sends its query, which selects no node (T038
passes the empty list of IDs to the migration; no task skips the query).

**Not run in a spike**: the wider set. It has its own functional test, with a node that existed
before the branch.

**Not verified**: a node of a branch-agnostic kind created from the branch is stored on the global
branch. Whether the branch's diff lists it, so that the default branch's schema changes reach it
in a step "default branch on branch", is not known. The functional test of FR-001 includes it.

**A migration of the default branch can run a second time on a node** that it already changed on
the default branch, when the branch also changed that node. Each migration leaves the data
unchanged on a second run (`test_migration_second_run.py`). SC-003 counts the runs inside one
merge, and each node still goes through a migration once in the merge.

**Alternatives considered**: reading the node IDs once, before the graph merge, and passing the
list to every step, as the second spike did. Rejected because of the payload rule.

**Limit**: a node that existed before `branched_from`, and that only the default branch changed
after it, is in neither set. The design document leaves that case to
[IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603) and
[IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632).

## R8. How one step runs

**Decision**: `SchemaReplayStepRunner.run` does this for one step, with the timestamp `at` that
its caller, `MergeSchemaStepApplier`, creates for the step, so the caller holds the timestamp of a
step that fails:

1. Stores the step's timestamp and the status `running`. This write is required: when it fails,
   the step does not start. Merge recovery reads the timestamp from here (R10).
2. Takes the step's candidate:
   - direction "branch on default branch": builds it again by applying the step's operations to
     the registry schema of the default branch, as the step before it saved it (R4), with the
     step's stored positions, so each cause names its stored operation (see "Why the causes are
     mapped" below);
   - direction "default branch on branch": uses `PlannedStep.candidate` as the planner built it.
     Its base was the branch's schema, then the schema of the step before it, which the planner
     already held in memory, and its causes are already at the stored positions.
3. Direction "branch on default branch": saves the schema and runs the migrations through
   `SchemaUpdateCoordinator.execute`, with `manage_rollback=False`, the step's `node_scope`, and
   `operation_ats` equal to the merge timestamp and the timestamps of the earlier steps.
4. Direction "default branch on branch": runs the migrations only, through the new
   `SchemaUpdateMigrationRunner.run`. The default branch's stored schema already holds these
   schema changes, and the registry schema of the default branch must not take the branch's names.
   The migrations of such a step must therefore read only the schemas they are given (FR-031).
5. Stores the status `applied`.

A step with no operation to apply is stored as `skipped` and runs nothing. A step validates no
constraint (R9).

**The previous schema of a step "default branch on branch"** (decided without the owner on
2026-12-07, while implementing T069): the migrations of such a step compare the step's candidate
with the schema that the step starts from, which is the branch's schema for the first step and
the candidate schema of the step before it for the others. No registry holds that schema, and
`SchemaReplayStepRunner.run` receives none, so the planner puts it on each step as
`PlannedStep.origin_schema`, and the step runner passes it to `SchemaUpdateMigrationRunner.run`.
The alternative, a schema argument of `run` that the caller tracks from step to step, was not
taken: a step that saves the schema would not read it.

**Order**: the graph merge, then the steps "default branch on branch" in the default branch's
version order (FR-002), then the steps "branch on default branch" in the branch's version order
(FR-001).

**Why `operation_ats`**: `dev/knowledge/backend/merge-failure-recovery.md`, invariant 5. A vertex
that two steps stamp must keep, as its previous value, the value from before the merge.
`core/migrations/schema/tasks.py` builds `MigrationInput` without `operation_ats` today, so
`SchemaApplyMigrationData` gains the field and the flow passes it on.

**Why the causes are mapped**: `SchemaCandidateBuilder.from_operations` runs the cause linker, so
each migration of a step's candidate holds its causes. A cause names its operation by
`operation_position`, the index of the operation in the list that the candidate was built from.
`SchemaChangeMigrationCreateQuery` matches that number against the stored `position` of the
operations of the schema change. The two numbers differ when a step leaves out an operation:
a step that leaves out operation 1 of 3 builds its candidate from the stored operations 0 and 2,
so the migration caused by stored operation 2 names position 1 and would be linked to the
left-out operation, with no error. `PlannedStep.operation_positions` holds the stored position of
each operation that the step applies. The causes belong to the candidate, so the candidate
builder maps them: `SchemaCandidateBuilder.from_operations` gains `operation_positions`, and sets
each `operation_position` of each migration and constraint of the candidate to the stored
position. The planner passes it when it builds the candidate, so `PlannedStep.candidate` holds
stored positions and the validation runner maps nothing. The step runner passes the same argument
for the candidate it builds again for the direction "branch on default branch".

**Why a step "branch on default branch" builds its candidate again**: its base is the registry
schema that the step before it saved, not the planner's schema in memory. The save gives each
added element a vertex ID, and the next save finds the elements of the default branch's stored
schema from the registry schema. Whether the planner's candidate could be saved as it is, which
would remove this build too, is not tested; T021 tests the save of a candidate built on the
saved schema.

**The schema save keeps today's node write queries** (owner, 2026-12-04). The save of a step
writes schema vertices through `core/node/__init__.py::Node.save` and `Node.delete`. Their queries
set `updated_at` and `updated_by` directly, without the previous value, at two sites of
`core/query/node.py`, five of `core/query/attribute.py` and nine of `core/query/relationship.py`
(counted on 2026-12-04). After a rolled-back merge, the rollback then writes an empty or older
value on a schema vertex that a step saved. The edges of the vertex are reverted correctly, so the
schema is the one from before the merge.

This feature does not change those queries: they run for every node write, and the plumbing from
the schema save to them is the same work for a fix as for a flag that turns the stamp off. The
schema save therefore receives no `operation_ats`; only the migrations of a step do.

**The merge copies the metadata of the schema vertices once** (owner, 2026-12-04; FR-033). The
constitution requires `updated_at` and `updated_by` for every change on the default branch, and
today's merge restores them, because its graph merge writes the schema vertices with the queries
of `core/diff/query/merge.py`, which keep the previous value. Once for each merge, after the gate
and before the first step that saves the schema, `SchemaVertexMetadataCopyQuery` copies `updated_at` and `updated_by` into
`previous_updated_at` and `previous_updated_by` on every vertex of the four schema kinds and on
their attribute and relationship vertices. It writes no edge and takes no timestamp.
`MergeSchemaStepApplier` runs it through `SchemaVertexMetadataRepository.copy_previous_metadata`.

- The query writes in batches, with `CALL { ... } IN TRANSACTIONS OF $batch_size ROWS` and a named
  batch size, and in a plain form when `db.is_transaction` is set, because `IN TRANSACTIONS` needs
  an auto-commit transaction (`dev/knowledge/backend/query-pattern.md`). A copy that stops part way
  is harmless: a vertex whose `previous_*` was not copied was not saved by a step yet, because the
  copy runs before the first save.
- The rollback restores `previous_*` only on a vertex whose `updated_at` is one of the merge's
  timestamps (`core/query/rollback.py`), so a vertex that no step saved keeps its values, and the
  in-process rollback and the merge recovery need no change.
- A save overwrites `updated_at` and leaves `previous_*` alone, so a vertex that two steps save
  keeps the value from before the merge.
- The copies are not cleared. On a vertex that the merge saved, `previous_*` then holds the value
  from before the merge, as a migration leaves it. On the others it equals `updated_at`, which no
  reader uses and the next write that keeps a previous value replaces.
- Copying every schema vertex needs no prediction of the vertices that a save writes. On a local
  stack with the core schema, on 2026-12-04, the copy covered about 18,000 vertices (746 schema
  vertices, 16,992 attribute vertices and 642 relationship vertices), and a read of them took
  about a second. The benchmark (R23) prints its duration.
- A merge with no step that saves the schema runs no copy.

A later issue ([IFC-3698](https://opsmill.atlassian.net/browse/IFC-3698)) fixes the failed schema load, either by this copy before each load's save or by making the node write queries keep the previous value with
`core/query/vertex_metadata.py::stamp_vertex_metadata`. Today the rollback of a failed schema
load writes an empty or older value on the schema vertices.

**What a migration reads** (owner, 2026-12-04; FR-031): a migration receives the previous and the
new schema, but some migrations also read the schema that the branch they write holds in memory:

- `core/migrations/query/attribute_remove.py::AttributeRemoveQuery`, for the profile and template
  kinds and for `used_by`;
- `core/migrations/schema/node_relationship_remove.py::NodeRelationshipRemoveMigration`, for the
  kinds that still declare the relationship and for `used_by`;
- `core/migrations/schema/attribute_supports_generated_schema.py`;
- `core/migrations/schema/node_attribute_add.py::NodeAttributeAddMigration`, which reloads the
  schema of the branch before it creates a number pool, and passes the schema manager to
  `SchemaNumberPoolUpserter`.

**The number pool path** (found while implementing T038a, 2026-12-06; decided by the owner on
2026-12-06). The planner refuses, before any write and in both directions, a merge in which one
side adds a `NumberPool` attribute to a kind that the other side renamed (R5, "Refusals"; T032a),
or to a generic that a kind that the other side renamed inherits (owner, 2026-12-08; T032b).
The migration keeps the two reads below.

Whether each direction would run without the refusal (read from the code on 2026-12-07, not run:
the step runner does not exist yet):

- "default branch on branch": no. The step runs the migration on the default branch with the
  branch's name of the kind, and `NodeManager` raises `SchemaNotFoundError`, as the component
  test below shows.
- "branch on default branch": yes, as far as the code shows. The step saves the default branch's
  schema, which holds the default branch's name of the kind and the new attribute, before the
  migration runs. `update_branch_registry` then loads that schema, and `NodeManager` finds the
  kind in it. The steps "default branch on branch" ran before, so the nodes that came from the
  branch already carry the default branch's name of the kind. The refusal still covers this
  direction (owner, 2026-12-06). A test on a stack can confirm it once the step runner exists.

The migration receives the new schema of the flow's payload as `MigrationInput.new_schema_branch`,
and three of the four reads above moved to it. For a `NumberPool` attribute,
`NodeAttributeAddMigration` now gives that schema to `SchemaNumberPoolUpserter`, but two reads of
the schema that the branch holds in memory remain:

- `update_branch_registry`, called before and after the pool is created. It reloads the schema of
  the branch from the database into the registry, so that a worker that still holds the schema
  from before the load can read the nodes;
- the allocation of a number to each existing node (`ExistingNodeNumberAllocator`), which loads
  and saves the nodes through `NodeManager`. `NodeManager` reads the schema of each node's kind
  from `db.schema`, which is the schema that the branch holds in memory. A component test ran the
  migration on the default branch for a kind that only the given schema holds: the pool was
  created, then `NodeManager` raised `SchemaNotFoundError` ("Unable to find the Schema associated
  with <node ID>", `core/manager.py`).

No parameter of the node layer takes a schema, so this read cannot move to the given schema as
the three others did. The prototype put the given schema on the database session of the
migration (`db.add_schema`), after it processed a copy of it under the branch's name, because a
schema rebuilt from the flow's JSON payload lacks what schema processing registers. The tasks do
not state that mechanism, and it changes what a schema load reads on a worker. The planner's
refusal keeps a merge from reaching the allocation with a kind that the branch renamed.

On the default branch, in a step "default branch on branch", that schema does not hold the
branch's names. A component test of 2026-12-04 ran `NodeAttributeRemoveMigrationQuery01` on the
default branch for a kind that only the given schema holds, as after a rename on the branch, and
it raised `SchemaNotFoundError` ("Unable to find the schema 'TestVehicle' in the registry"). The
same test with `NodeRelationshipRemoveMigration` raised no error, so the task checks every
migration type. Each of these reads moves to the given schemas: the new schema for what the
migration writes, the previous schema for what it removes. The ordered application at rebase
needs the same.

**Lock**: the steps run under the merge lock and the write protection, as the migrations of a
merge do today. The statement of R3 runs under the global schema lock, which
`MergeSchemaStepApplier` takes from its injected lock registry
(`InfrahubLockRegistry.global_schema_lock()`), because the statement takes versions of the default
branch.

## R9. What the before-merge result and the merge validate

**Decision** (owner, 2026-11-26 for rules 1 and 2, 2026-12-01 for rules 3 and 4):

1. The constraints of a schema change are the ones of the validation of its candidate
   (`SchemaUpdateValidationResult.constraints`, with
   `add_validator_for_migration(validator_map=CONSTRAINT_VALIDATOR_MAP)`). The before-merge result
   validates them for each step of the direction "branch on default branch", on every node (R13).
2. The before-merge result does not validate a constraint that a later schema change of the same
   direction replaces. A constraint is replaced when the candidate of a later step changes the
   value at the constraint's `target_path`, followed through the renames of the steps between
   them, or when a later step renames or removes the element or its kind. The planner marks these
   constraints on each step, from the candidates it already builds.
3. A step of a merge validates no constraint. Before any write, a failed validation of the
   before-merge result refuses the merge (R11).
4. After the last step, the merge validates once, on every node, with `is_isolated=True` and no
   node scope, the difference between the default branch's schema at `branched_from` and its
   schema after the last step. A failure rolls the merge back. The records of this final check
   hang from the application.

**Reason for rule 2**: a branch sets `max_length: 10` on `name`, then `max_length: 50`, and holds
a device with a 30-character name. Without the rule, the first schema change fails on that device
in the before-merge result, and the branch can never merge, although the final schema allows the
device.

**Why the rule reads the later candidates, not their operations**: schema processing derives values
that no operation states (`dev/knowledge/backend/schema-change-causes.md`). A branch sets
`unique: true` on `serial`, then makes it not unique. The first candidate holds
`attribute.unique.update` on `serial` and `node.uniqueness_constraints.update` on the kind, because
processing adds `serial__value` to the uniqueness constraints, and each has its own checker. To
make `serial` not unique, the second schema change sets `unique: false` and removes `serial` from
`uniqueness_constraints` and `human_friendly_id`: three operations. A load with `unique: false`
alone stores no operation, because processing keeps `serial` unique from the other two properties
(prototype, 2026-12-05; owner, 2026-12-06: today's schema loads behave the same). The rule does
not depend on how the second schema change states it: a rule that compares operations would have
to match operations to checkers one by one, and a property that processing derives has no
operation of its own. With two devices that share a
serial, the before-merge result would then refuse the merge every time, although the final schema
has no uniqueness. The second candidate changes both values, so a rule that compares candidates
skips both. A rename is covered the same way: the rename of `serial` to `sn` rewrites the uniqueness
constraints of the kind.

**Reason for rule 3**:

- The before-merge result already shows, for each of the branch's schema changes, the constraints
  that fail on the data that the merge would write, and a failure refuses the merge before any
  write (FR-004). The merge holds the write protection from its gate to its end, and uses the
  stored result only when neither branch changed since it was calculated (R14).
- A validation at a step would read nodes whose data does not match the step's schema: after the
  graph merge, the nodes that came from the branch already hold the data of the branch's last
  schema change.
- A checker that does not set `reads_listed_nodes`
  (`core/validators/interface.py::ConstraintCheckerInterface`), such as the unique check of an
  attribute, reads every node. At each step it would repeat the read that the final check makes.

**Reason for rule 4**: the final check reads every node in its final shape, under the final names.
It finds what the before-merge result cannot (FR-015):

- a value that a migration of the merge writes. Example: a branch adds `asset_tag` with a default
  value, then makes it unique, and the default branch created two devices after `branched_from`.
  The before-merge result reports Passes, because the two devices hold no `asset_tag` yet. The
  first step gives both devices the default value, and the final check finds the duplicate;
- a constraint that rule 2 leaves out. Example: a branch makes `serial` unique, then renames it to
  `sn`. Rule 2 leaves the unique check of the first schema change out, and the final check finds a
  duplicate between a node of each branch.

**Why the final check starts from the schema at `branched_from`**: the difference then holds the
schema changes of both branches. The before-merge result covers the branch's schema changes only.
The default branch validated its own schema changes against its own data when it loaded them, but
not against the nodes that the merge copies from the branch. The validation of the data diff
(R11, item 4) refuses such a node before any write when a field that the branch changed breaks the
constraint. A value that a migration of the merge writes is found by the final check only.
Example: the default branch, which holds no device, adds `asset_tag` with a default value and then
makes it unique, and the branch creates two devices. The first step "default branch on branch"
gives both devices the default value. The planner already reads the default branch's schema at
`branched_from` (R5).

**Cost**: the final check validates again, on the default branch's nodes, the default branch's
schema changes that those nodes already passed when they were loaded. Its checks read every node,
as the schema-change checks of today's merge do.

**What is attributed to a schema change**: each failure of the before-merge result is recorded on
its step, so a refused merge names the schema change, the constraint and the number of failing
nodes (SC-006). A failure of the final check is recorded on the application only; linking it to a
schema change is out of scope (spec, clarification of 2026-12-01).

**The before-merge result follows rules 1 and 2 only** (R13). It has no final check, because it
reads the branch's data in its final shape next to the default branch's data in its current
shape, and the two can use different names for the same attribute (FR-015).

**Alternatives considered**: each step validates its constraints on its own nodes, and the final
check validates the branch's schema changes only. Rejected by the owner on 2026-12-01: the
before-merge result already attributes each failure to a schema change before any write, and the
checks that read every node would run at each step and again at the final check.

## R10. Rollback and recovery read the step timestamps

**Decision**:

- `MergeRollbackHandler.rollback` takes the merge timestamp and the timestamps of the steps that
  started, and `DiffMerger.rollback` passes all of them to
  `core/rollback.py::GraphRollbacker.rollback` with `RollbackScope.SINCE_TIMESTAMP`. The rollback
  already accepts several timestamps.
- After the graph rollback, the merge sets its application to `rolled_back`. Each applied step
  becomes `rolled_back`, the running step `failed`, and each waiting step `not_reached`. The
  migration records follow the rule of a failed load: applied becomes `rolled_back`, waiting
  `cancelled`, running `failed`.
- When the in-process rollback does not complete, the application is set to `failed`.
- `core/merge/failure_recoverer.py::MergeFailureRecoverer` finds the application whose
  `source_branch` is the branch and whose `at` equals the branch's `merge_started_at`. It reads
  the timestamps of its steps, and adds them to `merge_started_at`. When no application matches,
  it rolls back with `merge_started_at` alone and changes no record: a branch can reuse the name
  of a branch that was merged and deleted, whose `applied` application is kept. After the graph rollback it deletes the copies of R3 when the application is
  `applied`, moves the steps back to the branch's schema changes with the links of their
  migration records, mapped back to the stored positions, and sets the application and its steps
  as above.

**What the user reads** (owner, 2026-12-04; FR-032): every failure after the first write, in the
graph merge, a step, the final check or `complete_merge_application`, ends with
`MergeFailedError` once the rollback has run, chained to the error that caused it. The
orchestrator builds it from two internal errors of `MergeSchemaStepApplier`, neither of which is
a `MergeFailedError` or reaches the user: `MergeSchemaStepFailedError`, raised when a step or
`complete_merge_application` fails, and `MergeFinalCheckFailedError`, which holds the failed
outcomes of the final check. Both hold the timestamps of the steps that started, which the
rollback needs.
`MergeFailedError` gains an optional reason that its text appends to "Failed to merge branch
'<name>'":

- a step: the summary and version of its schema change, and the save or the name and schema
  path of the migration that failed. The error that it raised goes to the task log only, because
  a database error can describe the database (constitution, principle VI);
- the final check: "the final check failed.", then one sentence for each failed validation, as
  the refusal text of R11 writes them, and no value of a node.

The orchestrator builds the error after the rollback, because its last sentence depends on it
(owner, 2026-12-08, T108): when the rollback succeeded, "The merge was rolled back and the default
branch is unchanged. Fix the cause and merge again."; when it did not run (the application of
the merge could not be read after a step may have started) or failed, "The merge could not be rolled back. An administrator
runs `infrahub recover merge`." The error that the graph merge raises gets the same advice and
is chained to it. Example: "Failed to merge branch 'tag-color': the schema change
'testingtag_color_add' (version 2) failed in the migration node.attribute.add on
schema/TestingTag/color. The merge was rolled back and the default branch is unchanged. Fix the
cause and merge again."

`proposed_change/tasks.py::_merge_branch_for_proposed_change` already returns the message of a
`MergeFailedError` as it is, so its code does not change (FR-018). Today a failed migration of a
merge keeps its own error, which a proposed change reports as "Merge failure when trying to
merge" with a traceback in its log. That text changes, so the change gets a changelog fragment. No
error that the user reads is added for the final check; the internal error that carries the failed
outcomes is `MergeFinalCheckFailedError` (review, 2026-12-06). Which part failed does not matter to
the user (owner, 2026-12-04), and the final check's records on the application say which
constraints failed.

**Reason**: FR-012. On the global branch, the rollback reverts an edge only when its timestamp is
exactly one of the timestamps given, so a step whose timestamp is missing leaves its
branch-agnostic writes in place.

**Records are not reverted by the graph rollback**: their edges have no `branch` property
(`dev/knowledge/backend/schema-changes.md`). The code that handles the failure updates them.

**The schema of the default branch at `branched_from` is read from the database** (checked on
2026-12-07): `core/initialization.py::first_time_initialization` stores the internal and core
schema in the database before any other branch exists, and every start of a server reads the
schema of the default branch from the database. So the read of `MergeSchemaPlanBuilder` always
finds the core schema in a deployment. The test applications register the core schema in the
registry only, to save its write; today's merge reads the same schema at `branched_from` and
reads the schema of the default branch again after the merge, so the tests that merge a schema
change already store the generics that their kinds need. No shared test setup was changed.

**Decided without the owner while implementing the merge (2026-12-07, T074)**:

- The orchestrator reads the application of the merge once for every failure, before the
  rollback. When the error holds no step timestamps (a cancellation, an error after the steps),
  it takes them from the stored steps (decision 30 of the run ledger).
- When that read fails after a step may have started (the gate stored an application), the merge
  is not rolled back in the process and stays protected, as after an in-process rollback that did
  not complete: the step timestamps are not known, and a rollback without one of them leaves that
  step's writes on the global branch. When no step can have started (the gate stored no
  application, or the error came before the steps), the merge is rolled back with no step
  timestamp and the branch returns to `OPEN`; the gate's application, which cannot be closed,
  stays `running` until the next merge of the branch deletes it (review fix `2f42e34877`).
- A merge that fails or is cancelled after the copies are written and before `MERGED` deletes
  the copies in the process (`undo_merge_completion`), then closes the application. It does so
  whether the graph rollback completed or not, because the records do not depend on the graph.
  The recovery can call `undo_merge_completion` again: it changes nothing the second time.

**Decided without the owner while implementing the recovery and the detection (2026-12-07, T076
and T076a)**, for the owner to verify:

- The detection sets the application to `failed` only when it is `running` or `applied`. An
  application that the checks before the merge set to `refused` keeps that status, as it does in
  the in-process failure path.
- The detection can set an `applied` application to `failed` (a worker that stopped after the
  copies were written and before `MERGED`). The status then no longer says whether the copies
  exist. So the recovery calls `undo_merge_completion` for every application that it closes
  (`running`, `applied` or `failed`), not only for an `applied` one. The call changes nothing
  when no copy exists.
- The recovery leaves a `refused` or `rolled_back` application as it is. A second run of the
  recovery therefore writes no record.
- The recovery keeps the error that the application already holds (the text of the failed merge,
  or the text of the detection). When it holds none, the recovery stores "The merge did not end,
  and the merge recovery rolled it back." The detection stores "The worker that ran the merge
  stopped before the merge ended."
- The recovery and the detection write the records as the user `SYSTEM_USER_ID`, because neither
  runs for a user.
- A failure to write the application in the detection is raised by the scan, after the branch is
  `MERGE_FAILED` and the write protection is set. The recovery then finds the application still
  `running` or `applied` and closes it.

**Re-evaluation list of the knowledge document**: this feature changes two items of "Re-evaluate
recovery if any of these change": writers now stamp at several timestamps, and each receives the
earlier ones. The plan updates `merge-failure-recovery.md`.

## R11. What refuses a merge before any write

**Decision**: inside `GraphMerger.merge`, under the diff lock and before `merge_graph`, in this
order:

1. the plan (R5): a refusal text on any step refuses the merge. The plan comes before the conflict
   gate, so the reviewer reads the error of FR-021 or FR-024 and not a request to resolve a
   conflict whose resolution cannot help. `MergeSchemaGate` also refuses the two cases of FR-034
   here (R29);
2. the data conflict gate of the entry point (below);
3. the validations of the before-merge result (R13): a failed validation refuses the merge;
4. the constraints that the data diff raises, as today, validated against the schema of the last
   planned step in place of `MergeSchemaAnalyzer.get_candidate_schema`. The diff names a kind and
   a field as the branch does, and that schema names them as the default branch does after the
   merge. `core/validators/determiner.py::ConstraintValidatorDeterminer` skips a kind that the schema does
   not hold and builds no constraint for a field that it does not hold, so a field or a kind that
   the default branch renamed is not validated here. The final check validates it after the last
   step (R9, rule 4) (owner, 2026-12-04; R24). For a field whose value the branch changed, FR-034
   refuses the merge before this check, in `MergeSchemaGate.check` (R29; owner,
   2026-12-05); a kind that the
   default branch renamed still relies on the final check.
   The check leaves out the diff nodes of the four schema kinds, as the graph merge does (R4); the
   plan and the final check validate the schema (owner, 2026-12-05). Without this, a merge that
   the plan accepts can be refused on a schema vertex. Example: both sides add the same kind with
   the same definition. The plan leaves the branch's addition out, but the diff holds one
   `SchemaNode` vertex of that kind from each side, and the uniqueness constraint of `SchemaNode`
   refuses the merge (`test_schema_duplicate_merge.py`: with the exclusion, the merge succeeds and
   `main` holds one `SchemaNode` vertex for each kind). The example of 2026-12-05 was an attribute
   that both sides add, the branch first as Number and then as Text; on the stack, with the
   exclusion, that merge passed and `main` held one `SchemaAttribute` vertex for `asset_tag`
   (`prototype-findings.md`). Since 2026-12-07 the plan refuses that merge (R5; T060a), because a
   node from before the branch then held two `asset_tag` attributes.

**The conflict check of the `BranchMerge` mutation** (owner, 2026-12-05): before the merge
starts, `graphql/mutations/tasks.py::merge_branch_mutation` refuses every conflict of the diff,
because a direct merge cannot record a selection. Without a change, item 1 never runs for a branch
with a conflict on a schema vertex, and the user reads "Branch <name> contains conflicts with the
default branch" in place of the error of FR-021 or FR-024. The same holds for FR-034: a value
changed on a field that the other side renamed shows as a data conflict, and the mutation has no
plan to give FR-034's message.

The check moves into the merge (owner, 2026-12-06): the mutation no longer checks conflicts, and
for a direct merge the gate of item 2 refuses every conflict, resolved or not, as the mutation's
check does today. It runs after item 1, so the plan gives the errors of FR-021, FR-024, FR-034
and FR-036 first, and a conflict on a schema vertex is refused by the plan as "not resolved" (R6).
Any other data conflict is refused with today's text. One component produces each message, for
the mutation, for a proposed change and for the before-merge result. No component crosses a flow
boundary (`dev/guidelines/backend/prefect-payloads.md`), so the flow
`core/branch/tasks.py::merge_branch` builds the conflict gate at its top from a plain value, its
`proposed_change_id`: `RefuseEveryConflictGate` when it is not set, as for the `BRANCH_MERGE`
workflow that the `BranchMerge` mutation submits, and `RefuseUnresolvedConflictGate` when
`merge_proposed_change` sets it. It passes the gate through `_do_merge_branch` to
`build_branch_merge_orchestrator`, which injects it into `MergeSchemaGate`. The prototype skipped the
conflicts on the four schema kinds in the mutation instead, and the stack showed the errors of
FR-021 and FR-024 through the mutation (`prototype-findings.md`); moving the check gives the same
result for those conflicts.

The merge of a proposed change keeps its gate
(`proposed_change/tasks.py::merge_proposed_change`: a data check with a conflict and no selected
branch refuses the merge). There the reviewer can select a branch for a conflict on a schema
vertex, and the plan applies the selection (R6).

A branch that was not rebased after the upgrade never reaches this gate: its status
`NEED_UPGRADE_REBASE` refuses the merge in both entry points, as today (FR-027). No check of the
branch's graph version is added (owner, 2026-12-04). `infrahub db migrate` run on its own marks no
branch, but the upgrade documentation describes it as a tool for investigating a failure, and the
next `infrahub upgrade` marks the branches.

The refusal of items 1 and 3 raises a new error, `MergeSchemaChangesRefusedError`, whose text
lists each refused step, and each failing validation as a sentence with its schema change, its
constraint, the element that it checks, its total and its causes, then a last line with the
advice "Fix the nodes that fail these validations, and merge again." (owner, 2026-12-08,
T108; the first text, "Fix the nodes that the merge application lists", named a list that a
refused application does not store, so the owner changed it the same day: commit `189a802170`).
The failing nodes of a refused merge are stored with the before-merge result (T095a, Phase 8). Example: "Schema change 'testingwidget_name_update_and_1_more' (version 2): The validation
attribute.parameters.max_length.update of the attribute 'name' of 'TestingWidget' failed for 1
node. Cause: the change of 'parameters.max_length' on the attribute 'name' of 'TestingWidget'." The application of the merge is stored as `refused`, with that text and its
steps as `not_reached`. A refusal by item 2 stores no application, and runs no validation of
item 3 (owner, 2026-12-04).

**Naming the causes in the text** (owner on 2026-12-03; built on 2026-12-08, T108): the line of
each failed validation names the operations that caused it with the phrases of
`core/schema_change/validation_refusal.py::ValidationRefusalRenderer`, which writes the refusal of
a schema load, for example "Cause: the change of 'unique' on the attribute 'serial' of
'InfraDevice' (derived by schema processing)". The phrases moved to
`core/schema_change/validation_phrases.py::OperationPhraser`, which the renderer and the merge
texts share; the merge texts quote the kind names, the refusal of a schema load does not. The
error reaches them through `ValidationOutcome.describe`, because `exceptions.py` cannot import a
module of `infrahub.core`. The causes are on the validation outcomes of each step (R12) and index
the stored operations of its schema change. The final check names no cause, because its
validations belong to no schema change.

Decided without the owner while writing the sentence of a validation (2026-12-08, T108), for the
owner to verify: the sentence does not say what the change did or what the failing nodes hold, as
in the owner's example "The attribute 'serial' of 'InfraDevice' became required, and 12 nodes have
no value.". Two checkers report under the same constraint name for different reasons:
`AttributeOptionalChecker` and `NumberPoolScopeChecker` (whose failing items are pools whose scope
breaks) both report `attribute.optional.update`, and the outcome does not say which one failed,
nor whether the attribute became required or optional. The sentence therefore names the
validation, the element and the total: "The validation attribute.optional.update of the attribute
'serial' of 'InfraDevice' failed for 12 nodes.", and the causes say what changed.

**The merge of a proposed change** (owner, 2026-12-04): `MergeSchemaChangesRefusedError` is a
`MergeRefusedError`. `proposed_change/tasks.py::_merge_branch_for_proposed_change` already returns
the message of that class, so this feature does not change it, and the refusal writes nothing to
the Schema Integrity check (FR-018). Today's merge writes the constraint failures of the branch's
schema changes to the check through `MergeConstraintsViolatedError`. After this feature, the
before-merge result and the merge's application hold them. Item 4 still raises
`MergeConstraintsViolatedError`, which is written to the check as today.

"Before any write" means before the first write to the graph of the default branch. The branch is
already `MERGING`, as it is today when the constraint validation refuses a merge.

**A refusal by item 4 after the gate created the application** (decided without the owner on
2026-12-07, T074): the gate creates the application as `running` when item 3 passes, and item 4
runs after it. When item 4 refuses the merge, the orchestrator sets the application to `refused`
with the text "The merge was refused before its first write, after the checks of its schema
changes passed.", and its steps to `not_reached`. The violations of
`MergeConstraintsViolatedError` are not stored on the application, because their text holds
values of nodes; the user still reads them in the error of the merge and, for a proposed change,
on the Schema Integrity check.

**Reason**: FR-004. Item 4 stays because a data change of the branch can break a constraint that
no schema change touches, and that check is not part of the combined calculation.

**The application of the previous failed merge** of the branch is deleted when the merge starts
its gate (FR-011), with its steps and their migration and validation records.

## R12. Validation records, and what the validators return

**Finding**: no checker builds its own message.
`core/validators/aggregated_checker.py::AggregatedConstraintChecker.render_error_request` builds
each message from the `DataPath` of the checker: a prefix that names the constraint and the kind,
the node's label, and a detail when the path holds a field. The detail holds:

- the offending or duplicated value, for the checks of kind, regular expression, enumeration,
  choices, number, number pool and uniqueness;
- the ID of a peer, for the checks of peer kind, parent and hierarchy;
- a count, for the relationship count check;
- nothing, for the checks of length, optional attribute, optional relationship, attribute
  addition, relationship addition and profile generation;
- a reason text, for the three number pool checkers (`number_pool.rename`, `number_pool.scope`,
  `number_pool.overlap`), whose failing node is the number pool and not a node of the checked
  kind.

**Decision**:

- `SchemaViolation` gains `detail: str`, the part of the message after the node: the text that
  follows `The error relates to field`, without the final period.
  `AggregatedConstraintChecker.render_detail` returns it, `run_constraints` builds the violation
  with it, and `render_error_request` builds the end of the message from it.
- `SchemaValidatorPathResponseData` gains `error: str | None`. A checker that raises sets it, and
  the response holds no violation. Today the exception becomes one violation with the node ID
  `unknown` (`core/validators/tasks.py::schema_path_validate`). The response gains one accessor,
  `has_failed`, and `get_messages` returns the error when it is set, so no caller can read an
  error as a pass. The callers that read violations use them, with the same text as today:
  - `core/schema_change/validation_refusal.py::ValidationRefusalRenderer.render`, which writes the
    refusal of a schema load and of a schema check. It keeps only the responses that hold a
    violation, so without `has_failed` it would read a validation that raised as passed. With
    `has_failed`, a validation that raised gets the line that names its causes, followed by the
    error text;
  - `core/merge/constraints.py::build_merge_constraint_result`;
  - `core/branch/tasks.py::_validate_rebase_constraints`;
  - `cli/db.py::update_core_schema`.

  The list is checked again with a search for `.violations` and `get_messages` when the task
  starts. "Today's text" of a schema load is the text of the renderer: one line for each failed
  validation, then its messages.
- A `SchemaChangeValidation` record holds one response: its constraint name, the schema path,
  the result (`passed`, `failed` or `error`), the error text, the total of distinct failing nodes,
  and two lists of the same length, `failing_node_ids` and `failing_node_details`, limited to
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES = 1000`.
- A node with several violations in one response counts once, and its details are joined with
  `; `, each distinct detail once (decided without the owner on 2026-12-07).
- A `SchemaChangeValidation` record of a step, of a merge application in this pull request and
  of a before-merge result in the following one (R13), is linked to each operation that
  caused it, by a new edge `SCHEMA_OPERATION_CAUSED_VALIDATION` with the property `cause`
  (`stated` or `derived`). `StepValidationRunner` takes a schema and a validation result, not a
  candidate, so that the steps and the final check use the same runner. It matches each response
  to the constraint of the validation result with the same name, path type, kind, field name and
  property name, as `ValidationRefusalRenderer` does, and takes the constraint's causes, which the
  planner already mapped to the stored positions with `PlannedStep.operation_positions` (R8). The
  final check of a merge passes the result of `validate_update` between the default branch's
  schema at `branched_from` and after the last step, which no candidate built and the cause
  linker never read, so its records have no link.

**Reason**: FR-010 and the clarification of the spec.

**Why the link to an operation**: the clarification of 2026-12-03. When schema processing derived
the validated value, the schema change alone does not tell the reviewer which of its operations to
change: a failed `node.uniqueness_constraints.update` comes from the operation that set `unique` on
an attribute, and no operation states `uniqueness_constraints`. The causes are already on the
candidate of each step, so the link adds one write and no calculation. One response holds the violations of every
checker that accepts its constraint name, so one record is one constraint on one schema path.

**Why 1,000**: the front-end design lists 10 nodes, then 100 more on request, and renders the
total. 1,000 IDs with their details are about 200 kB on one vertex in the worst case.

**One case changes its result**:
`core/validators/node/attribute.py::NodeAttributeAddChecker` raises a `ValueError` when a number
pool is smaller than the number of nodes. It is stored as an error, not as failing nodes.

## R13. The before-merge result is a record with steps, replaced by each calculation

**Moved to a following pull request** (owner, 2026-12-07; `tasks.md`, "Scope without Phase 8"):
the stored before-merge result, its calculation, its mutation
`SchemaChangeBeforeMergeResultCalculate` and its query `InfrahubSchemaChangeBeforeMergeResult`.
R13, R14 and R15 describe that later work. This pull request holds the `SchemaChangeImpact`
record, its edge `SCHEMA_IMPACT_HAS_STEP` and the deletion of a branch's impacts; no code writes
an impact. A merge runs the validations of each step of the direction "branch on default branch"
itself, before any write, and stores their outcomes on its application only
(`core/merge/before_merge_check.py::UnstoredBeforeMergeCheck`, R11).

**Decision**: the result is stored as a `SchemaChangeImpact` with the type `before_merge`, one for
each branch and type (R28). It holds `branch`, `calculated_at`, `resolutions_hash`, and the facts that the out-of-date mark is read from: the highest applied
version of the branch, the highest applied version of the default branch, and `branched_from`,
all three as they were at the calculation. Its steps are `SchemaChangeStep` records of the
direction "branch on default branch", each with:

- the status `passes`, `would_fail`, `conflict`, `not_checked` or `skipped`;
- the operations left out;
- one migration record for each migration that the step would run, with the status `planned`,
  linked to the operations that would cause it, at the stored positions (R8) (clarification of
  2026-12-03). The migrations of an operation in the history read only the records under a step
  of an application, as the query of IFC-3614 reads only the records under an application, so an
  operation never lists a migration that has not run;
- one validation record for each validation.

`BeforeMergeResultCalculator.calculate`:

1. updates the diff of the branch, which the conflicts are read from. This happens before the
   calculator takes its lock (R15). The merge skips this step, because it has already updated the
   diff and holds the diff lock;
2. builds the plan (R5);
3. for each step, runs the step's constraints, without the ones that a later schema change
   replaces (R9, rule 2), with `schema_validate_migrations` on the branch, with
   `is_isolated=False` and no node scope. This is the merge view of
   `dev/knowledge/backend/merge-schema-checks.md`, which is FR-015's "the data the merge would
   write";
4. stores the new result and deletes the one before it, in one transaction.

Neither branch is changed.

**The out-of-date mark is calculated when the result is read**: the resolver compares the three
stored facts with their current values. FR-016's conditions are exactly these: a new schema change
on either branch raises a highest applied version, and a rebase moves `branched_from`.

**Reason for reading the mark, not writing it**: writing it would add a write to every schema
load, every dropdown or enum mutation, the core schema update and the rebase, and a schema load on
the default branch would have to mark the result of every open branch.

**Alternatives considered**: storing the result as an application with a type "preview". Rejected:
an application is something that was applied to a branch, and the retention rules of FR-011 do not
apply to a result.

## R14. When the merge uses the stored result

**Decision**: the merge uses the stored result when all of these hold:

- `core/query/diff.py::get_num_changes_in_time_range_by_branch` returns 0 for the branch, the
  default branch and the global branch between `calculated_at` and now. This is the test that
  `core/diff/coordinator.py::DiffCoordinator` uses to skip a calculation, with the global branch
  added, because a branch-agnostic attribute is written there;
- the three facts of R13 equal their current values;
- `resolutions_hash` equals the hash of the current resolutions of the conflicts on schema
  vertices.

Otherwise the merge calculates and stores a new result. In both cases the merge builds the plan
again in memory, because the plan reads no node data. What the merge takes from the stored result
is the outcome of the validations.

**Reason**: FR-005. The resolution of a conflict is stored with the diff and not in the graph of
either branch, so the count of changes does not move when a reviewer changes a resolution. The
hash covers that case.

**Limit**: a write that was stamped before `calculated_at` and committed after the calculation
read the data is not counted. The diff calculation has the same limit.

## R15. One calculation for a branch at a time

**Finding**: no workflow has a limit for each branch. `WorkflowDefinition.concurrency_limit`
applies to all runs of a workflow. No code returns the running task to a second request. The
closest code is `git/writeback/runs.py::PrefectDeliveryRunQuery`, which finds the runs of a
workflow by tag and state.

**Decision**:

- The calculation is the workflow `SCHEMA_CHANGE_BEFORE_MERGE_CALCULATE`, submitted with the tags
  `WorkflowTag.BRANCH` of the branch and a new `WorkflowTag.SCHEMA_BEFORE_MERGE_CALCULATION`.
- The mutation takes the lock `lock.registry.get(name=<branch>, namespace="schema-before-merge-request")`
  around two actions: read the runs that are scheduled, pending or running for the branch, of the
  calculation and of the three merge workflows; submit a run when there is none.
- When a run exists, the mutation submits nothing and returns that run's ID, with `started: false`.
- The run finder ignores a run that is `Pending` and older than the time to live of the
  calculation lock, because a worker that stops between claiming a run and starting its flow
  leaves the run `Pending` for good (`dev/knowledge/backend/task-workers.md`). It matches only the
  runs created after the branch's `created_at`, because a run tagged with a branch name outlives
  its branch. The calculation lock still prevents two calculations at once.
- The calculator takes the lock `lock.registry.get(name=<branch>, namespace="schema-before-merge")`
  for the plan, the validations and the write of the result. The merge calls the calculator as a
  method, under the same lock, so two calculations for one branch never run at the same
  time. The merge calls the calculation with the diff that it already holds, and does not update
  the diff a second time, so it never asks for the diff lock that it holds. The result that it
  stores is the same as the one of a requested calculation.
- Lock order: no code holds the calculation lock while it asks for a diff lock. A requested
  calculation updates the diff first and releases the diff locks, then takes the calculation
  lock. The merge holds the diff lock and then takes the calculation lock.
- Both locks have a time to live, from two named constants in `core/schema_change/constants.py`,
  which the following pull request adds with the calculation (T089) and the mutation (T092).
  A worker that stops during a calculation then cannot block the next merge of the branch. The
  merge recovery also clears the calculation lock of the branch
  (`MergeFailureRecoverer._clear_stale_locks`).
- The mutation checks the status of the branch that it receives, not of the branch of the
  request: it refuses a branch that is `MERGED`, `MERGE_FAILED`, `NEED_UPGRADE_REBASE` or being
  deleted, and the default branch.
- The runs that the mutation looks for do not include the Schema Integrity check of a proposed
  change of the branch, which stores no result (R17).
- When the branch is `MERGING` and no run is found, the mutation submits nothing and returns
  `started: false` with no task.

**Reason**: FR-017. The lock around "read, then submit" makes two requests at the same time see
each other. The second lock covers the callers that do not go through the mutation.

The mutation is added to `graphql/middleware.py::ALLOWED_MUTATIONS_DURING_MERGE`, because it must
answer with the running task while the branch is merging and not with the error of the write
protection.

## R16. Who can request and read the result

**Scope of this pull request**: the query and the mutation of the before-merge result moved to a
following pull request (R13). The rules on failing nodes below hold for the validations of a merge
application, which the query `InfrahubSchemaChangeMergeApplication` and the schema change history
return; that query is in `QUERIES_REQUIRING_AUTHENTICATION`.

**Decision**:

- The query `InfrahubSchemaChangeBeforeMergeResult` is added to
  `graphql/schema.py::QUERIES_REQUIRING_AUTHENTICATION`, and its resolver refuses a session that
  is not authenticated, as `InfrahubSchemaChange` does.
- The mutation `SchemaChangeBeforeMergeResultCalculate` needs an authenticated account and no
  other permission. It is added to
  `graphql/auth/query_permission_checker/default_branch_checker.py::DefaultBranchPermissionChecker.exempt_operations`,
  as `DiffUpdate` is, because it writes no data of a branch.
- The failing nodes of a validation resolve in three steps: read the current kind and stored
  display label of the stored IDs with `core/manager.py::NodeManager.get_stored_labels`, first on
  the branch whose data the validation read, which the resolver chooses from the record and never
  from the branch of the request, and then on the default branch for the IDs not found; keep the nodes
  whose kind the account can view, with
  `permissions/types.py::define_object_permission_from_branch` and
  `PermissionManager.has_permissions`; page the kept nodes.
- The view permission is checked on the branch whose data the validation read, never on the
  branch of the request (owner, 2026-12-06). A check on one branch other than the default branch
  cannot stand in for the default branch: an account that holds the permission with
  `ALLOW_OTHER` only passes it (`dev/knowledge/backend/permissions.md`). So:
  - a failing node of a merge application (the gate and the final check) needs the permission on
    the default branch;
  - a failing node of a before-merge result needs the permission on the default branch and on
    the result's branch, because the validation read both branches.
  An account that holds the permission with `ALLOW_OTHER` only therefore reads the totals of a
  before-merge result and no node.
- The response gives `total` (every failing node), `count` (stored nodes that the viewer can
  view), `hidden_count` (stored nodes on a kind that the viewer cannot view), and the page.
- A node that no longer exists has no kind. It is returned with its ID and no kind, label or
  detail.

**Decided without the owner while implementing the read side (2026-12-07, T080)**, for the owner
to verify:

- A node that no longer exists is returned with its ID to every authenticated viewer, because no
  kind is left to check a permission on. It counts in `count`, not in `hidden_count`. The
  component test of the account with `ALLOW_OTHER` only asserts this for a deleted node. Owner: accepted (2026-12-08).
- The nodes not found on the branch of the validation are read on each branch on which the
  permission is checked, in their order, which is the default branch in both cases above.
- The page is cut after the filter, in memory, from the stored IDs of one validation (at most
  1,000). The three numbers need the kind of every stored node, so no page of the database can
  give them.
- The failing nodes of a validation of an application are read on the branch of the application,
  and the permission is checked on the default branch and on that branch. For a merge both are
  the default branch.
- The details are in [contracts/internal-interfaces.md](contracts/internal-interfaces.md),
  `FailingNodeViewFilter`.

**Reason**: FR-017 and the Key Entities of the spec. The detail text can hold a value of the node,
so it is hidden with the ID.

**Finding**: no resolver filters the nodes of a list by the view permission of their kind today.
`graph_traversal/planning/permissions.py::KindPermissionCache.can_view` is the closest code; it
caches one decision for each kind. The new resolver does the same for the kinds of one request.

## R17. The Schema Integrity check keeps its calculation

**Decision** (owner, 2026-12-04):
`proposed_change/tasks.py::run_proposed_change_schema_integrity_check` keeps today's calculation.
It builds its candidate with `SchemaBranch.update`, validates the constraints of the schema
difference and of the data diff on the branch with `is_isolated=True`, and records the failures
through `ObjectConflictValidatorRecorder`. This feature changes no code of the check, of the
pipeline of a proposed change, or of the merge of a proposed change (FR-018), with one exception.

**The exception** (owner, 2026-12-05):
`proposed_change/tasks.py::_get_proposed_change_schema_integrity_constraints` builds the
constraints of the data diff from the diff summary with no filter on kind. It leaves out the diff
nodes of `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship`, as item 4 of
R11 does for the merge. The constraints of the schema difference, which the same check builds,
still validate the branch's schema changes. Example: both sides add `asset_tag` to `InfraDevice`
with the same definition. The diff holds one `SchemaAttribute` vertex named `asset_tag` from each
side, and the uniqueness constraint of `SchemaAttribute` can fail the check although the merge
leaves one vertex on `main`, and the reviewer has no way to clear it.

**Result of T064b (2026-12-07)**: the check failed this way before the filter. The functional
test `tests/functional/proposed_change/test_schema_integrity_with_ordered_merge.py` ran the
pipeline of a proposed change for that example, and the Schema Integrity validator concluded
`failure` with four checks, each with one conflict of `node.uniqueness_constraints.update` on
`SchemaAttribute`: two on the name `asset_tag` and two on the ID of the kind, one for each of the
two vertices. With the filter the validator concludes `success` with no conflict.

Two facts the test showed (decided without the owner, for the owner to verify):

- The check records a result only when it has at least one constraint to validate. With no
  constraint it calls `ObjectConflictValidatorRecorder.clear_failure`, which creates no validator.
  With the filter, a branch whose only changes are schema changes that the default branch also
  holds therefore gets no Schema Integrity validator from its pipeline. The functional test
  creates one node on the branch so that the check has a constraint.
- The filter is in `_get_proposed_change_schema_integrity_constraints`, as in
  `core/merge/constraints.py::MergeConstraintValidator.validate`, and not in the shared
  `ConstraintValidatorDeterminer.get_constraints`: the third caller, the rebase
  (`core/branch/tasks.py`), keeps the schema vertices of its diff (R19). The other validators of a
  proposed change (data, artifact, generator, repository, user) build no constraint from the
  diff summary (`dev/guidelines/checks-pipeline.md`).

**Reason**: the design document gives the check to project M, and states that it "keeps today's
calculation until M". The questions that the change raises have no answer yet (spec, "Out of
scope").

**What follows from it**:

- The check and the merge calculate differently, so the Checks tab and the merge can give
  different results for the same branch, in both directions. The check can already pass while the
  merge is refused (`dev/knowledge/backend/merge-schema-checks.md`, "Limits").
- `proposed_change/tasks.py::merge_proposed_change` does not merge a proposed change that has a
  failing validator. A merge that this feature newly accepts stays refused through a proposed
  change when the combined calculation fails on it. Which cases fail is not known. One
  functional test runs the check for one case. A one-time run of all the cases of SC-001 and the
  cleared refusals of FR-021 and FR-024 records their conclusions in the pull request description
  and in `merge-schema-checks.md`; they are not kept as tests, because project M changes the
  check (owner, 2026-12-06).
- A merge of a proposed change that items 1 and 3 of R11 refuse writes nothing to the check
  (R11).
- The check reads the responses of the validators through
  `core/merge/constraints.py::build_merge_constraint_result`. R12 changes what a validator that
  raises returns. That function therefore gives a response with an `error` the conflict that the
  check records today: the ID `unknown`, the kind of the schema path, and the error text.
- The check stays the third caller of the combined calculation (R19).

**What project M reuses** is in R28.

## R18. Branches that are open at the upgrade

**Decision** (owner, 2026-11-26):

1. This feature adds one graph migration, `m085_rebase_open_branches_for_schema_changes`, and
   `GRAPH_VERSION` becomes 85. The migration changes no data.
2. The rebase of a branch whose `graph_version` is lower than 85, the version that this migration
   introduces, or is not set, ends with one more step: it replaces the branch's stored schema changes with one or two
   applied schema changes, with the source `upgrade` and no application (see "How the operations
   are built"). The number is the named
   constant `SCHEMA_CHANGE_RECORDS_GRAPH_VERSION` of `core/schema_change/constants.py`, which the
   migration imports for its version. A later upgrade does not run this step for a branch that already has version 85 or
   higher, so a branch created after this upgrade keeps its schema changes as they were loaded. Its operations are the difference between the default
   branch's schema at the rebase and the branch's schema after the rebase. A branch whose schema
   equals the default branch's gets no schema change.
3. The merge refuses the branch until its rebase, through the status `NEED_UPGRADE_REBASE` that
   the upgrade sets (R11).

FR-022 said that "the upgrade migration" creates this schema change. The record is now created by
the rebase that the upgrade forces.

**Why a graph migration with no data change**: `cli/db.py::mark_branches_needing_rebase` sets a
branch to `NEED_UPGRADE_REBASE` when its `graph_version` differs from `GRAPH_VERSION`, and
`cli/upgrade.py` calls it as its last step. On 2026-11-26 `GRAPH_VERSION` is 84 on `develop` and
on `stable`: commit `d80a8c9d97` removed the graph migration of the schema change indexes. Without
a new version, an upgrade marks no branch. A merge would then find no stored schema change for a
branch that changed its schema before the upgrade, apply none, and leave the default branch
without the change, with no error. The migration number is the next one free on `develop` when the
work is rebased.

**Why the record is created at the rebase and not in the migration**: example.

1. Before the upgrade, a branch changes the label of `model`. Nothing is stored.
2. The default branch renames `model` to `hw_model`. Nothing is stored.
3. The upgrade runs. A migration would store the branch's change as "attribute `model`, set
   `label`", in the names of step 1.
4. The forced rebase should move that operation to `hw_model` (R26), but the rename of step 2 has
   no record.
5. The merge fails with "attribute not found".

After the rebase, the branch's schema holds `hw_model` with the new label. The difference with the
default branch's schema is "attribute `hw_model`, set `label`", in current names.

**How the operations are built**: `SchemaDifferenceOperationBuilder` turns the branch's schema
into a schema file in which every kind and element that the default branch's schema has and the
branch's lacks is stated as absent, and passes it to
`core/schema_change/operation_builder.py::SchemaOperationBuilder`. Both schemas hold the IDs of
their vertices, so a rename is found by ID. Its test applies the operations to the first schema
and compares the result with the second, kind by kind.

**Two schema changes, and a refusal for a swap or a chain** (owner, 2026-12-06): a rename followed
by a change of a property (kind, `optional`, `read_only`, `unique`) fails in one schema change,
because the migration of the property looks up the new name in the schema before the step and
fails with "Unable to find the attribute" (`dev/knowledge/backend/schema-changes.md`, lines
334-339). The builder therefore returns two groups of operations, and the rebase stores two
schema changes: the first holds every rename, the second every other operation. A branch with no
rename gets one schema change, and a branch with only renames gets one. The first also holds the
operations that move a reference to a renamed kind, and the removal of an element whose name a
rename takes, because the renames cannot be applied without them (decided without the owner on
2026-12-07; contracts, `SchemaDifferenceOperationBuilder`). A swap or a chain of
renames across the branch's loads, such as `a` to `b` and `b` to `a`, or `a` to `b` and `b` to
`c`, cannot be applied in one rename phase, and a load can reach the wrong attribute
(`dev/knowledge/backend/schema-changes.md`, lines 160-175). The builder refuses it before any
write, with an error that names the kind and the attributes, and the branch stays
`NEED_UPGRADE_REBASE`. The error is `SchemaAttributeRenameChainError`, which the updater raises
again as `RebaseSchemaChangeRecordsError` (decided without the owner on 2026-12-07; contracts,
`SchemaDifferenceOperationBuilder`). The rebase's text states what the branch did and ends with
"Make the branch's changes again on a new branch, and make each rename that reuses a name in a
separate schema load." (owner, 2026-12-08, decision 91, commits `754cbd5578` and `c9ad053330`;
constant `REUSED_NAME_REBASE_ADVICE` in `rebase_updater.py`), because such a swap made across
several schema loads of a new branch, through a temporary name, merges correctly with this
feature: the graph merge copies the branch's final attribute vertices under their final names, and
the steps rename only the nodes created on the default branch after the branch point. Before this
feature, the merge ran the net renames on every node and left the values under the old names
(component test `test_merge_of_renames_that_reuse_a_name.py`, commit `97ff29cc4b`).
The same holds for `SchemaNameReusedError`, which now names the reused name, as a schema load
reports it. [IFC-3642](https://opsmill.atlassian.net/browse/IFC-3642), which would allow a schema load to
chain or swap attribute renames, would allow lifting the refusal later. Combining the branch's
schema changes at the one-time upgrade stays acceptable as long as the schema ends in the same
state (spec, clarifications).

**Why "replaces"** (owner, 2026-12-04): a branch in `NEED_UPGRADE_REBASE` can still load a schema
before its rebase, because `branch/status_checker.py::BranchStatusChecker` refuses writes for
`NEED_REBASE` only. Refusing those loads was rejected: a conflict that blocks a rebase until both
branches agree (`docs/docs/branches/resolve-conflicts.mdx`) can need a schema load on the branch,
for example the removal of an attribute that the default branch removed. Keeping the loads with
a status of their own was not taken, because the upgrade to this version happens once. That
load stores a schema change. The schema changes of the rebase hold every difference, that load
included, so the stored ones are deleted with their steps and records.

**The source `upgrade`** lets a reader tell this record apart: it is built from two processed
schemas, so it holds values that processing calculated, which a schema change of a load leaves
out. The design document accepts this for branches open at the upgrade (project B, "Upgrade
database migration").

**A branch whose difference cannot be built** fails its rebase with the error, and stays
`NEED_UPGRADE_REBASE`. The upgrade itself does not fail: `RebaseSchemaChangeUpdater` raises
`RebaseSchemaChangeRecordsError`, a subclass of `ValidationError`, `from` the error of the
difference builder or of the record write, and the loop of the upgrade
(`cli/db.py::trigger_rebase_branches`) catches only `ValidationError` and `MigrationFailureError`
before it rebases the next branch. The errors that building the difference can raise, such as the refusal of a swap or a chain of renames,
`SchemaNameReusedError` and `SchemaNotFoundError`, are not `ValidationError`.

**Where the rebase reads the schema**: the updater writes with the session of the rebase
transaction, and reads the branch's rebased schema with that transaction after `Branch.rebase`,
only for a branch whose graph version is lower than 85.

**The upgrade rebase still uses today's calculation** (FR-023), which gives FR-007 its case: a
branch that today's rebase produced, then merged with the ordered application.

**Alternatives considered**:

- A step of `infrahub upgrade` that marks only the branches whose schema differs. Rejected by the
  owner: it needs a stored marker that says it already ran.
- No status, and a refusal at the merge that compares the branch's graph version. Rejected by
  the owner on 2026-12-04: the status `NEED_UPGRADE_REBASE` already refuses the merge (R11).

## R19. What is removed from the merge, and what the rebase keeps

**Removed from the merge**:

- the calls to `MergeSchemaAnalyzer.get_candidate_schema`, `calculate_validations`,
  `calculate_source_validations`, `calculate_migrations` and `has_schema_changes` in
  `core/merge/graph_merger.py` and `core/merge/orchestrator.py`;
- `MergeSchemaAnalyzer.has_schema_changes`, which has no other caller;
- the `schema_diff_constraints` and `source_constraints` arguments of
  `core/merge/constraints.py::MergeConstraintValidator.validate`, which then validates the data
  diff constraints only.

**Kept**:

- for the rebase: `MergeSchemaAnalyzer` with its other functions, and
  `core/merge/constraints.py::without_constraints`;
- for the rebase and the Schema Integrity check of a proposed change (R17): `SchemaBranch.update`;
- for the merge and the Schema Integrity check: `build_merge_constraint_result` and
  `gather_conflicted_fields` of `core/merge/constraints.py`.

**Limit that goes away**: `dev/knowledge/backend/merge-schema-checks.md` lists "a merge whose only
schema changes are to generics runs none of the schema-change checks". The merge now decides from
the records, so the plan removes that item and the others that describe the merge.

## R20. The GraphQL contract changes shape before its first release

**Decision**: see [contracts/schema-change-merge.graphql](contracts/schema-change-merge.graphql).

- `InfrahubSchemaChangeApplication` gains `type`, `source_branch`, `branched_from`,
  `steps(limit, offset)` and `final_validations(limit, offset)`, the validations of the final
  check of a merge (R9), and loses `migrations`.
- `InfrahubSchemaChangeStep` is new and holds `migrations(limit, offset)` and
  `validations(limit, offset)`.
- `SchemaChangeApplicationStatus` loses `SKIPPED` and gains `REFUSED`.
- `SchemaChangeMigrationStatus` gains `PLANNED`. `SchemaChangeSource` gains `UPGRADE`.
- `InfrahubSchemaChangeOperation.migrations` keeps its shape. It lists and counts the migration
  records under every step of an application of the schema change, so it now also lists the
  records of the steps of a merge (R1).
- The query `InfrahubSchemaChangeMergeApplication(source_branch)` is new (FR-029). It returns
  the latest merge application of a branch with `MergeApplicationRepository.get_latest_merge_application`,
  from a request on any branch, because the records belong to no branch. While a branch with that
  name exists, it returns only an application whose `at` is not earlier than the branch's
  `created_at`, so a new branch never reads the merge of an earlier branch with the same name
  (spec, Edge Cases). The earlier merge stays readable through the default branch's history. Any
  authenticated user can read it, as the before-merge result (R16).
- `InfrahubSchemaChangeValidation` and `InfrahubSchemaChangeMigration` gain `causes`: the
  operations that caused the validation or the migration, each with its `cause`, in one type,
  `InfrahubSchemaChangeCause` (R12, R13). A step of a before-merge result can only show the
  operation of a planned migration from the migration, because the migrations of an operation
  leave out planned records. The list is not paged, because it holds at most the operations of
  one schema change. It reuses the enumeration `SchemaChangeMigrationCause`. Moved to a following
  pull request (owner, 2026-12-07): this pull request has no `causes` field and no type
  `InfrahubSchemaChangeCause`; the validation records are linked to their operations in the graph
  only.
- `InfrahubSchemaChangeLeftOutOperation.operation` keeps the type `InfrahubSchemaChangeOperation`,
  so the front end shows an applied and a left-out operation the same way (clarification of
  2026-12-03). A left-out operation is read from `left_out_operations` and is not a stored
  operation, so its `migrations` resolver has no schema change ID and returns an empty page. The
  result is also true: the step ran nothing for the operation. Looking up the operation at the
  same position of `source_schema_change_id` was not taken: it returns the migrations of the
  branch's own load, and nothing after the branch is deleted.
- The query `InfrahubSchemaChangeBeforeMergeResult` and the mutation
  `SchemaChangeBeforeMergeResultCalculate` are new. Both moved to a following pull request
  (owner, 2026-12-07; R13).

**Reason**: the front-end developer needs one response shape for a merge before it runs, while it
runs and after it ends (spec, Context). The step type is that shape. Moving `migrations` under the
step is a breaking change of a contract that no release contains and that the front end does not
read yet: the prototype reads mock data (front-end design, Open questions).

`schema/schema.graphql` and the generated front-end types are regenerated.

## R21. Indexes

**Decision**: six range indexes are declared in `core/graph/index.py`:

| Index | Read that starts from it |
| --- | --- |
| `SchemaChangeStep(uuid)` | creating and updating the migration and validation records of a step, and their pages |
| `SchemaChangeApplication(source_branch)` | the application of a branch's merge: replacement, recovery, branch deletion |
| `SchemaChangeImpact(uuid)` | the pages of the steps of an impact, and its validations |
| `SchemaChangeImpact(branch)` | finding the impact of a branch and type, replacing it, and deleting the impacts of a branch |
| `SchemaChangeValidation(uuid)` | the page of the failing nodes of one validation |
| `SchemaChangeMigration(uuid)` | the causes of a migration record, read by its ID (`list_migration_causes` and the `causes` loader) |

`SchemaChangeApplication(uuid)` stays for the pages of the steps of an application.

This pull request declares five of them: `SchemaChangeImpact(uuid)` moved to the following
pull request with its reads (review fix, 2026-12-08; T088). The reads of `SchemaChangeImpact(uuid)` and
`SchemaChangeMigration(uuid)` moved to the following pull request with the before-merge result and
the `causes` field (R13, R20): no query of this pull request selects an impact or a migration
record by its ID. `SchemaChangeImpact(branch)` serves the deletion of the impacts of a branch.

**Reason**: `dev/knowledge/backend/database-indexes.md`: a query that selects vertices by a
property needs an index on it. The API server creates declared indexes when it starts, so they
need no graph migration.

New indexes are an "Ask First" item of `backend/AGENTS.md`. The brief records the gate.

## R22. Tests

| Tier | What it proves |
| --- | --- |
| Unit, no database | the name lineage, the planner (each left-out reason, each refusal, both directions), the conflict mapping, the detection of FR-034 and its two messages, the difference builder, the record serializer, the step runner, the merge's gate and step applier with recording doubles, and the error texts |
| Component, database | the repository and reader queries, the node scope query, the graph merge without schema vertices, the step save, the rollback at several timestamps with the records updated, the rollback of the orchestrator at each point where a failing double fails (SC-004), the GraphQL query and mutation, the permission filter, the rebase that updates the stored operations, the rebase of a branch open at the upgrade |
| Functional, `backend/tests/functional/schema_change/`, `functional/merge/` and `functional/proposed_change/` | each acceptance scenario of the spec through the API, the cases of SC-001, the text that the `BranchMerge` mutation returns for a failed merge (FR-032), the agreement of the result and the merge (SC-005), and the refusals of FR-021, FR-034 and FR-036 through the `BranchMerge` mutation, in `functional/merge/test_merge_rename_refusals.py` |
| Integration Docker, `backend/tests/integration_docker/` | a worker stopped during a step, then the recovery (FR-012), next to `test_merge_kill_recovery.py` |

One end-to-end test in `tests/e2e/`: a proposed change whose branch holds a schema change that
fails on the default branch's data. The merge is refused with the text of R11. The test does not
assert the Checks tab, because the Schema Integrity check keeps its calculation (R17). The feature adds
no view, but it changes what a refused merge shows, and the constitution asks for an end-to-end
test of a user-facing change. This test is not written: the owner left it out of this pull request
on 2026-12-07, because the front end is still changing (`tasks.md`, T097).

The tests of the mutation, of the stored before-merge result and of SC-005 moved with that result
to the following pull request (R13).

SC-003 is asserted by counting, for each migration record of a merge, the nodes that its query
selected (`MigrationSelectionQuery.count_changes`) against the node sets of R7. The data of the
test holds no change of an attribute's kind on a generic and on its inheriting kinds, which is
the exception of SC-003: that schema change converts the nodes of the inheriting kinds twice.

The tests of the save (R4) and of the planner are written before the code that depends on them,
as the Jira task asks.

`backend/tests/helpers/schema_change.py` gains one helper that loads a schema through the API and
returns the stored schema change, which the research found missing.

## R23. Measuring the duration of a merge

**Decision**: one benchmark in `backend/tests/benchmark/intensive/`, so that it does not run in
the CI run of every pull request, merges the same branches with 0, 1, 3 and 10 schema changes,
and with two numbers of nodes created on the default branch after `branched_from`, because each
step resolves and sends the IDs of those nodes. It times the whole merge on this branch and on
the commit before this feature, for the comparison. On this branch only, it also prints the
duration of each part, because the parts do not exist on the commit before: the checks of the
schema changes (the plan and the validations of each step before the first write), the candidate
builds, the metadata copy, the graph merge, each step's save and
migrations, the final check, and the final record write. The pull request reports both and names
the slowest part.

**Reason**: SC-007. The numbers go in the pull request and not in a document, because they depend
on the machine (`dev/guidelines/documentation.md`).

**The cost of building a candidate**: since IFC-3614, each candidate that
`SchemaCandidateBuilder.from_operations` builds also builds the derivation records of schema
processing and runs the cause linker, and `SchemaChangeApplier.apply` processes the schema it
returns (`dev/knowledge/backend/schema-change-causes.md`, "Where the records come from"). The
IFC-3614 brief measured one processing run of the core schema at about 275 ms. A merge builds the
candidate of each step in the planner, and builds the candidate of each step "branch on default
branch" again in the step runner, from the registry schema (R4, R8). A step "default branch on
branch" uses the planner's candidate. A merge that calculates its before-merge result would build
the plan a third time; that calculation moved to the following pull request (R13), and a merge of
this pull request builds the plan once, in its checks before the first write. The
benchmark therefore prints the time of the candidate builds of a merge as one part, next to the
graph merge and the migrations.

**Flow calls for each step** (owner, 2026-12-06): today's merge calls the flow
`schema_apply_migrations` once, with two whole schemas, and `schema_validate_migrations` once.
This feature calls the migration flow once for each step and the validation flow once for each
planned step and for the final check, each with whole schemas as parameters; the migrations
themselves are the same tasks (`schema_path_migrate`), about as many as today. The cost of the
added calls, which grows with the number of steps, is accepted. The benchmark prints the time
spent in these flow calls outside the migrations and validations, and the size of their
parameters. When that time is a large part of a merge, the merge calls the code behind the flows
in the same process (`MigrationExecutor.DIRECT`) instead. The owner decides which share counts as
large from the numbers of the benchmark (tasks.md, T098).

## R24. Limits that this feature keeps or adds

- The check of the data diff before the merge does not validate a field or a kind that the
  default branch renamed and the branch changed (R11, item 4). FR-034 refuses such a merge before
  that check matters (R29).
- A node that existed before `branched_from`, and that only the default branch changed after it,
  runs through no step (R7).
- A validation in the before-merge result can miss or report a node whose data is under a name
  that another schema change of the same merge changes (FR-015). At a merge, the final check
  covers it (R9).
- A branch open at the upgrade can bring back calculated values that are out of date, as today's
  merge does (design document, project B).
- A merge is longer when the branch holds more schema changes, because each step runs its own
  migrations (design document, Assumptions).
- The `number_pool_id` of a NumberPool attribute that the branch added reaches the default
  branch after the merge, not in a step (owner, 2026-12-04). The pool is stored on the global
  branch. The step's migration of the attribute finds it by kind and attribute
  (`pools/schema_number_pool_upserter.py::SchemaNumberPoolUpserter.upsert_number_pool`) and gives
  numbers to the default branch's nodes from it, and the flow `branch-merged` runs the
  synchronizer, which writes the ID on the default branch. On 2026-12-04, on a local stack, a
  schema load on the default branch of an attribute that a branch had added got the branch's
  pool, and no second pool was created. Recording the synchronizer's write as a schema change was
  not taken, because the synchronizer already gives the default branch the same pool.
- The dropdown choices that only the default branch still holds: the design document says "F2
  handles a list that main changed after the branch was created" and does not say how. An
  `element_property` operation on `choices` sets the whole list. When both branches changed the
  list, the diff reports a conflict on that property, and FR-024 applies: the reviewer selects one
  list. The owner confirmed this on 2026-11-26. A merge of the two lists is not built.

## R25. Generated files and documents

- `schema/schema.graphql`: `uv run invoke schema.generate-graphqlschema`.
- Front-end GraphQL types: `cd frontend/app && pnpm codegen`.
- `dev/knowledge/backend/schema-changes.md`: split first, because it is close to the size limit
  of a knowledge file. It keeps the records, the edges, the indexes, the statuses, the deletion of
  a branch and the reads. A new `dev/knowledge/backend/schema-change-merge.md`, linked from it,
  takes the merge application, its steps, the copies and the before-merge result. In this pull
  request it states only that the `SchemaChangeImpact` record and its deletion rule exist and that
  nothing writes an impact (R13).
- `dev/knowledge/backend/branch-status.md`: branch creation refused during a merge that applies
  schema changes, the new mutation allowed during a merge (moved with the mutation to the
  following pull request, R13), a `MergeRefusedError` subclass raised
  after `MERGING`, the conflict refusal of the direct merge after `MERGING`, and the row of
  `NEED_UPGRADE_REBASE` corrected to the code.
- `dev/knowledge/backend/merge-schema-checks.md`: which constraints a merge runs and where.
- `dev/knowledge/backend/merge-failure-recovery.md`: invariant 3, the re-evaluation list, and
  under invariant 5 the copy of the schema vertices' metadata before the first save (R8).
- `docs/`: the pages that describe a merge of a branch with schema changes.
- One changelog fragment for each change that a user can notice, created with the
  `creating-changelog-entries` skill.

## R26. A rebase updates the names in the branch's stored operations

**Decision** (owner, 2026-11-26): today's rebase gains one step. It reads the schema changes that
the default branch applied after the branch's old `branched_from` and at or before the new one,
builds their `SchemaNameLineage`, and rewrites the stored operations of the branch's applied
schema changes: the kind, the element name, and the names inside values, with the rules of R5. It
also updates the summary of a schema change whose first operation changed.

The write runs in the transaction in which `core/branch/models.py::Branch.rebase` moves
`branched_from`, so the stored names and `branched_from` change together. The rebase builds the
updater at the top of the flow with a factory that builds its store on a session, and passes the
transaction's session to `update`.

**Reason**: example.

1. A branch changes the label of `model`. The stored operation is "attribute `model`, set `label`".
2. The default branch renames `model` to `hw_model`.
3. The branch is rebased. The diff reports no conflict, because the two branches changed different
   properties of the attribute (`core/diff/conflicts_enricher.py`). The branch now holds
   `hw_model` with the new label.
4. The merge reads the default branch's renames since the rebase and finds none. Without this
   step, it applies the stored operation to `model`, which the default branch no longer has.

With this step, the operation of step 1 reads "attribute `hw_model`, set `label`" after step 3.

**What a viewer reads**: the branch's schema change history shows the new name in that operation.

**Shared code**: the planner moves an operation to the names of the other side with the same
rules. One component, `SchemaOperationNameMover`, does both.

**Not changed by this step**: an operation on an element that the default branch removed. Today's
rebase refuses a branch that changed an element that the default branch removed
(`dev/knowledge/backend/diff-conflicts.md`). When both branches removed it, the operation stays,
and the merge leaves it out (R5).

**The rest of the rebase is unchanged**: the combined calculation, the graph rebase with its schema
vertices, and the migrations.

## R27. A branch cannot be created while a merge applies schema changes

**Decision** (owner, 2026-11-26): `BranchCreate` is refused, with the error of a merge in
progress, while a merge that has at least one step is running. A merge without a step allows it,
as today.

**Reason**: each step has its own timestamp. A branch created between two steps reads the steps
before it and not the steps after it, and the nodes that came from the merged branch already hold
the data of every step. Today every write of a merge has one timestamp, so a branch created during
the merge reads the whole merge.

**How the creation knows**: `core/merge/start_gate.py::MergeStartGate.block_writes` stores, in
the value of the write protection, whether the merge applies schema changes. It is true when the
branch has an applied schema change, or the default branch has one applied after the branch's
`branched_from`. Both are read from the records before the merge timestamp is taken.
`BranchDelete` stays allowed.

**When the value has no flag** (owner, 2026-12-06): two writers set the value without the flag:
the change of a merge to `MERGE_FAILED` (`core/merge/failure_identifier.py`) and the rebuild of the
value after a cache flush (`_reconcile_protection_key`). When a merge is in progress and the value
holds no flag, or cannot be read, `BranchCreator.create` refuses the creation, as for a merge that
applies schema changes. A merge with no schema change then also refuses creations after a cache
flush or while it is `MERGE_FAILED`, which today's merge allows. The owner chose this, the
simplest rule, because a cache flush during a merge is rare.

**Where the creation is refused** (owner, 2026-12-04): in
`core/branch/creator.py::BranchCreator.create`, which the workflow `BRANCH_CREATE` runs. A check
in the mutation alone does not hold:

- `BranchCreate` with `background_execution` or without `wait_until_completion` submits the
  workflow and returns (`graphql/mutations/branch.py`), so the creation runs later, possibly
  during a merge;
- without it, a merge can start between the check of the mutation and the write of the branch;
- the import of a Git branch creates the branch through the SDK, which calls the same mutation
  (`git/base.py::create_branch_in_graph`).

A distributed lock, with a fixed name from a named constant, makes the check and the write one
step:

- `MergeStartGate.block_writes` holds it in exclusive mode while it writes the protection;
- `BranchCreator.create` takes it in shared mode before its lock on the branch name, reads the
  protection, refuses with the error of a merge in progress when `applies_schema_changes` is set,
  and writes the branch before it releases its share (T077a, owner, 2026-12-08: a shared lock,
  `lock.registry.get_shared`, so creations do not wait for each other).

Neither holds another lock when it takes this one. The mutation keeps its check, which only gives
the error before a workflow is submitted. A refused import of a Git branch fails for that branch;
whether the next synchronization of the repository creates it is checked by a test.

**What the next synchronization does** (read from the code and tested on 2026-12-07, T059): the
import of a Git branch calls the `BranchCreate` mutation through the SDK
(`git/base.py::create_branch_in_graph`). The check of the mutation refuses it, and
`git/repository.py::_collect_new_branch` raises the `GraphQLError` again, because it only handles
the text "already exist". `collect_pending_imports` then raises, so the synchronization of that
repository fails for this cycle, and the branches that it had not collected yet wait too. No
branch is created in the graph or in the local clone. The next synchronization finds the same
remote branch as new, creates it and queues its import
(`backend/tests/integration/git/test_sync_branch_during_merge.py`).

**Decided without the owner while implementing the refusal (2026-12-07, T077)**, for the owner to
verify:

- The merge is the holder of the merge lock when it takes the branch creation lock. The creation
  never takes the merge lock, so the two cannot wait for each other. The sentence "Neither holds
  another lock when it takes this one" is true for the creation only.
- No stored protection means no merge in progress, as for every other write: the creation is
  allowed. After a cache flush during a merge, a creation is therefore allowed until the scan
  writes the value again without the flag.
- When the cache lookup raises, the rule reads the database: a branch with the status `MERGING`
  or `MERGE_FAILED` refuses the creation.
- A protection with the state `MERGE_FAILED` refuses the creation with
  `MergeRecoveryRequiredError` and the text of the other writes ("... an administrator runs
  `infrahub recover merge` ..."), not with the error of a merge in progress, because a retry
  cannot succeed before the recovery.
- The rule lives in `BranchStatusChecker.check_branch_creation`, which the creation and the
  mutation both call, and `BranchCreator` takes the checker as a constructor argument.
- Every creation of a branch now waits for the same distributed lock, where only two creations
  of the same name waited for each other before. Owner (2026-12-08): accepted, refined by T077a:
  creations share the lock, and only the start of a merge takes it alone.

**As built (T077a, 2026-12-08):**

- A creation waits for a merge start that holds the lock, then reads the protection that the
  merge wrote and is refused (component test).
- A merge start waits for every creation that holds a share. When shares remain after
  `exclusive_lock_wait_secs` (setting `INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS`, 30 seconds by
  default), `block_writes` raises `LockWaitTimeoutError`, sets no write protection, and the merge
  writes nothing: the branch stays `OPEN`. The user of the `BranchMerge` mutation reads the text
  of the error, read from the code and not run through the mutation: "The lock
  merge_branch_create was still held in shared mode after 30 seconds;
  INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS sets this wait limit". The text names an internal lock
  and a setting, and does not say that the merge can be retried; no change was made (open for the
  owner).
- An API server or a worker of the release before this one cannot parse a value with the flag.
  Its write gate then falls back to the branch statuses of the database, which block the same
  writes, and a merge that it starts ends with an error until the merge in progress ends. This
  only happens when two releases run at the same time.

## R28. What project D1 and project M reuse

**Decision** (owner, 2026-12-04): this feature does not build project D1, staging, and does not
change the Schema Integrity check of a proposed change, which is project M of the design document
(R17). Each one is a later issue with its own design. The records and components of this feature
serve both without a change of shape (FR-030): a later issue only adds a record field, an edge
type, an enumeration value, a GraphQL field or a component. It renames, removes or gives another
meaning to none that this feature defines.

**One record type for every impact** (owner, 2026-12-04): the before-merge result is stored as
`SchemaChangeImpact` with `impact_type = before_merge`, one for each branch and type. D1 stores
the impact of the staged schema change of a branch, the default branch included, as a second
impact of the same branch, with the type `staged` and the same steps, migration records,
validation records and failing nodes.

**Alternative considered**: a record type for each kind of impact, which keeps the name
`SchemaChangeBeforeMergeResult`. Rejected because every reader, the branch deletion and the rules
on the parent of a step and of a validation would then list each record type. No release holds
the record, so the name costs nothing to change.

**What D1 reuses** ([design document](https://app.notion.com/p/402228b830258193b43ed097d965f633),
D1):

| D1 needs | What this feature provides |
| --- | --- |
| A schema change with the status `staged` | `SchemaChangeStatus.STAGED` already exists in `core/schema_change/enums.py` |
| A staged schema change on any branch, the default branch included | An impact names one `branch`. A step with the direction `direct` names no second branch. The step's `target_version` and the status `conflict` are described for the target branch of the step |
| The migrations of the staged schema change, with their causes | Planned migration records, linked to the operations that would cause them |
| The constraints checked, including the ones that passed, and the failing nodes of each, in pages, each named only to a viewer who can view its kind | Validation records, a passed one with a total of 0; failing node IDs with a detail text; `FailingNodeViewFilter` (R16), which takes the permissions of the viewer |
| Conflicts with the branch's current schema: an element that the branch no longer has, or a property that the branch changed after staging | `plan_direction` refuses an operation on a removed element, and a property that `SchemaConflictResolutions` holds with no selection. D1 builds those entries by comparing the `previous_value` of each stored operation with the branch's current value, where a merge builds them from the diff |
| The impact is out of date when the branch's schema changes or the branch is rebased | The facts that an impact stores: a `staged` impact stores `branch_version` and `branched_from`, and no `default_branch_version` |
| The calculation of the impact | `SchemaChangeImpactBuilder`, which builds an impact from planned steps. It takes the branch whose data the validations read, the data view and the impact type, and reads no diff and no default branch |
| One calculation at a time for a branch | The lock of R15, with a namespace of its own |

Scope of this pull request (owner, 2026-12-07; R13): the rows that name the impact calculation,
`SchemaChangeImpactBuilder`, the step's `target_version`, the lock of R15 and the planned migration
records describe the following pull request. This pull request holds the `SchemaChangeImpact`
record with `branch_version` and `default_branch_version`, the validation records, the failing
nodes, `FailingNodeViewFilter` and `plan_direction` with `SchemaConflictResolutions`.

**What D1 passes to `plan_direction`**: one call with the direction `direct`, the branch's current
schema as `base_schema` and as `target_schema`, no `target_changes`, and the staged schema change
as `changes`. D1 stores the operations of a staged schema change and not the schema that it was
staged on, so it has no other `base_schema`. With these inputs, the rules that read the target
side's schema changes find none, and an operation that the current schema cannot take gives the
step a refusal. A unit test of the planner makes this call with the default branch's schema.

**This feature never reads a staged schema change**: the planner, the copies of a merge, the name
update of a rebase and the version of the next schema change select the status `applied`
(data-model.md). A schema change that D1 stages on either branch therefore changes nothing in a
merge or a rebase.

**What D1 adds**. Each one is an addition:

- the type `staged`;
- a link from the impact to the staged schema change, when the link from the step to its schema
  change is not enough;
- a calculation status (D1 lists `running`, `done` and `failed`, and an impact of this feature is
  stored only when its calculation ends);
- node counts and deletion counts on the planned migration records (also C2);
- an application type for an apply;
- left-out reasons that name one side, when D1 leaves an operation out;
- the deletion of one impact by its ID, for an apply and a discard;
- the refusal of a merge, a schema load and a dropdown or enum mutation while a schema change is
  staged on the branch.

**Where D1 and this feature differ, and D1 decides**:

- A checker that raises: D1 marks the whole calculation failed. This feature stores the
  validation with the result `error` (R12), from which a failed calculation can be read.
- D1 stores the kind of each failing node. This feature reads the kind when a page is read, so
  that a renamed node shows its current label and the permission is checked on its current kind
  (FR-010). A stored kind is one more list on the validation record.
- This feature stores at most 1,000 failing nodes for each validation. D1 states no limit. More
  nodes than the limit need one record for each failing node, next to the two lists.
- The apply. D1's apply stops on a failing node and rolls back completely, as a schema load does.
  `SchemaReplayStepRunner` validates no constraint, never rolls back and requires a node scope.
  The schema load path, `SchemaUpdateCoordinator.execute`, validates and rolls back. D1 decides
  which one it uses; with the step runner, it adds "no node scope" to `run`.
- Who views an impact. D1 lets anyone who can read the schema view it. The query of the
  before-merge result needs an authenticated account (R16). D1's query sets its own rule.
- The names in a staged schema change after a rebase. A rebase updates the names in the applied
  schema changes of the branch only (R26). D1 decides whether a rebase also updates a staged
  schema change, or whether the old name is reported as a conflict.

**What project M reuses**. The open questions on the Checks tab of a proposed change move to that
issue (spec, "Out of scope").

- `BeforeMergeResultCalculator.calculate` is the only code that stores a `before_merge` impact.
  The request mutation and the merge reach it, so the checks of the open proposed changes of a
  branch can be written after it in one place.
- Every read of the steps, validations and failing nodes of an impact starts from the ID of the
  impact, so a conversion to conflicts can run after any calculation, and after a merge ends.

**What project M adds**. Each one is an addition:

- the conversion of a stored impact to `SchemaConflict` records. A validation record stores no
  kind of a failing node and no full message (R12), and a `SchemaConflict` holds both today. The
  conversion therefore reads the kind when it runs, and builds its text from the constraint and
  the detail;
- an edge from an impact to a validation record, and a GraphQL field that reads it, for the
  constraints that the branch's data changes break, which belong to no schema change. This feature
  defines neither;
- the call of the calculator from the pipeline of a proposed change, and the Schema Integrity run
  in the runs that `BeforeMergeRunFinder` looks for (R15);
- the write of the checks of a merge. Where the merge of a proposed change writes them is not
  decided.

**The ordered application at rebase** also calls `plan_direction`: main's schema changes on the
branch, then the branch's own.

## R29. A value changed on a field that the other branch renamed

**What the prototype showed** (2026-12-05, local stack, [prototype-findings.md](prototype-findings.md)):

- The default branch renames `serial` to `serial_no`, and the branch changes `d1.serial` from `S1`
  to `S9`. The diff reports no conflict. The graph merge writes `S9` on the `serial` attribute
  vertex, whose edge the rename closed on `main`; the step "default branch on branch" that renames
  `serial` finds no open `serial` on `d1`. After the merge `d1.serial_no` is `S1`.
- The branch renames `serial`, and the default branch changes `d1.serial` to `S9`. The diff reports
  a conflict (default branch `updated`, branch `removed`), and `BranchMerge` refuses with its
  generic text.
- Today's rebase fails for any branch after the default branch renamed an attribute: "Unable to
  find the field serial_no", raised by `MergeSchemaAnalyzer.calculate_validations`, because
  `get_candidate_schema` lays the branch's whole schema over the default branch's
  (`SchemaBranch.update`, a two-way merge), which undoes the rename. A rebase that lays only the
  kinds, elements and properties that the branch changed since `branched_from` completes (about 50
  lines in `MergeSchemaAnalyzer`, on the branch `ifc-3623-prototype`). That rebase then loses the
  branch's value the same way as the merge.

**Decision** (owner, 2026-12-05; FR-034, FR-035):

- The merge refuses both cases before any write. Detection: the default branch's renames from the
  planner, intersected with the fields that `get_node_field_summaries` lists as changed on the
  branch, for the first case; the conflicts of the diff on a field that the branch renamed, for
  the second. No query on the nodes.
- The before-merge result runs the same detection, through the same component as the merge,
  `RenamedFieldChangeDetector`, and lists the refusal in the refusals of the merge as a whole, not on a step (FR-014). In every case of
  the test set, the result and the merge agree (SC-005). Ideally the checks before the merge find
  every case, but the owner expects that a few cases outside the test set may still be found only
  by the merge; none is known.
- The rebase gets the fix above and the same refusal for the first case, as a bug in IFC-3590
  with priority High, fixed after this feature and stacked on it, in the same release (owner,
  2026-12-06; first decided as a fix on `develop` before this feature). Stacked on this feature,
  the fix may build the rebase's schema from the planner's steps "default branch on branch",
  which already follow the renames, in place of a separate calculation; not checked. Its
  detection compares the schema at `branched_from` with the default
  branch's schema (same element ID, another name), so it needs no planner and no record.
- Carrying a value to the new name, in the rebase and in the merge, is not built; it belongs with
  IFC-3692.

**Decided without the owner while implementing the detector (2026-12-07, T073a and T073b)**, for
the owner to verify:

- The two messages. FR-034 describes them and gives no wording. With one node, and with more
  nodes than `SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES`:
  - "The default branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and
    the branch changed its value on 1 node (<node ID>). Rebase the branch, then set the value
    again under the name 'vendor'.";
  - "The branch renamed the attribute 'manufacturer' of 'TestingDevice' to 'vendor', and the
    default branch changed its value on 11 nodes (the first 10: <node ID>, ...). Set the value of
    'manufacturer' on the default branch back to its value when the branch was created, then set
    it under the name 'vendor' on the branch.".

  The second message gives the only known way out, because the exit of FR-034 is not built
  (owner, 2026-12-08, decisions 26 and 29 of the implementation report; T108). A relationship is
  named "the relationship 'spare_sfps' of 'TestingDevice'". The node IDs are
  listed in the order of their IDs. Both messages list at most 10 nodes.
- `RenamedFieldChangeDetector` takes a second collaborator, `SchemaNameLineageBuilder`. It reads
  the renames of each side with the lineage builder, so a field that a side renamed twice gives
  one refusal with its last name and the schema change of the last rename, and a field that a
  side renamed and then removed gives none.
- The names that the detector compares with the diff:
  - first case: the applied operations of the steps "default branch on branch"
    (`PlannedStep.operations`), which name each kind and field as the branch does;
  - second case: the stored operations of the branch's schema changes. The conflict is matched
    by the name that the field had before the branch's rename, on a node whose kind is the kind
    of the field before or after the branch's schema changes.
- A rename made on a generic covers the nodes of the kinds that inherit it. The detector reads
  `used_by` from the branch's schema: the schema that the first step "default branch on branch"
  starts from, or `SchemaReplayPlan.final_schema` when the default branch has no step. A profile
  or a template of the kind is not covered.
- The diff is read only when a side renamed a field: the field summaries once, the nodes that
  the branch created only when the field summaries list a change on a field that the default
  branch renamed, and the conflicts only when the branch renamed a field.

**Decided without the owner on 2026-12-07 (T073e)**, for the owner to verify: the first case
leaves out the nodes that the branch created. Owner: accepted (2026-12-08).

- Why: `get_node_field_summaries` lists every field of a created node as changed and does not
  give the action of the node, so the detector refused a branch that only created nodes of a kind
  whose field the default branch renamed. A merge of such a node loses no value: the step
  "default branch on branch" renames the field on it (FR-002, R7).
- The read: `DiffRepository.get_created_node_uuids(diff_branch_name, tracking_id) -> list[str]`,
  which `BranchDiffReader` declares with keyword-only arguments. Its query,
  `DiffCreatedNodeUuidsQuery` (`core/diff/query/created_node_uuids.py`), reads the stored diff
  only: the `DiffNode` vertices of the unmerged `DiffRoot` of the branch with the tracking ID. It
  runs no query on the nodes. It returns each UUID once, in the order of the UUIDs.
- A created node is a UUID that the diff holds with the action "added" and with no other action.
- Superseded by T073f below. A node whose kind a migration of the branch changed is not a
  created node, and the first case still refuses it when the field summaries list the renamed
  field on it:
  - the diff stores it as two `DiffNode` vertices with one UUID: "removed" under the kind before
    the migration, "added" under the kind after it (seen in the diff of
    `backend/tests/component/core/diff/merge/test_merge_without_schema_vertices.py`, where the
    branch renames the kind `TestingManufacturer`);
  - the node existed before the branch, and the diff does not say whether the branch changed the
    value of the field, so the detector keeps the refusal;
  - not verified: whether a merge of such a node loses the value. The migration copies the edges
    of the node to the new vertex (`core/migrations/query/node_duplicate.py`), so the step
    "default branch on branch" may find the field under its old name on the new vertex and rename
    it. No test ran this case. If it loses no value, this refusal is not needed for these nodes.
  Owner (2026-12-08): task T073f tests it and leaves these nodes out if the value is kept.

**Done by T073f (2026-12-08), corrected the same day:** the first case leaves out the nodes that
the branch created only.

- Run (functional, through `BranchMerge`): the branch renames `TestingTag`, which holds a node
  from before the branch, without changing the node's value, and the default branch renames an
  attribute of it. The merge kept the value. The detector did not refuse it: the stored diff holds
  the node as "removed" (old kind) and "added" (new kind), and neither diff node lists any
  attribute, also when the branch changed the value (seen with a debug read of the diff during
  the merge, 2026-12-08).
- Commit `e52487a97c` made the detector also leave out such nodes (`get_added_node_uuids`). That
  changed nothing, because the diff lists no field for them, and it was reverted by
  `034a5fc007`: the read is `get_created_node_uuids` again.
- The case with a value change merged with a wrong result (investigation of 2026-12-08, run on
  this branch and on `74e9e30f93`): the branch renames the kind and changes the value, and the
  default branch renames the attribute after `branched_from`. On this branch the merge succeeded
  and the API read the value from before the branch: the new node vertex held the branch's value
  under the new name, and the old vertex, whose `IS_PART_OF` the merge closed, kept an active
  `HAS_ATTRIBUTE` edge that the default branch's rename created; the attribute read
  (`NodeListGetAttributeQuery`) does not check `IS_PART_OF`. On `74e9e30f93` the same merge
  failed with `SchemaNotFoundError` and wrote nothing. Without the rename on the default branch,
  the value was kept on both. This case is now refused by the planner (R5, "A rename of an
  attribute or a relationship of a kind that the other side renamed"; commit `d9281be1b5`).
- Not run: other writes of the default branch to the old vertex after `branched_from` while the
  branch renames the kind (an attribute added and set, a peer added). The graph merge
  (`BulkMergeNodeExistenceQuery`, `core/diff/query/bulk_merge.py`) closes only the edges of the
  old vertex that the branch deleted.
- Why a new query and not `DiffRepository.get_affected_node_uuids`: that read filters the diff
  nodes by action and returns the UUID of a node whose kind a migration changed for "added" and
  for "removed", so it needs two reads to tell a created node. It also reads the merged diffs of
  a branch, which the field summaries leave out.
- The read leaves out a merged diff (`is_merged`), as `get_node_field_summaries` does. A branch
  that was merged and then changed again has two `DiffRoot` vertices with the same tracking ID,
  one merged and one not.
- The second case does not use the read.

**Open issues that the owner must decide** (found on 2026-12-07; the detector takes the simplest
reading of the contract for each):

- The exit of the second case is not built. FR-034 says that the refusal clears when the
  branch's value under its name equals the default branch's value. The two reads of
  `BranchDiffReader` do not give the branch's value under the new name, so the detector cannot
  compare the two values, and it refuses each conflict on a field that the branch renamed.
  Setting the value on the branch does not remove the conflict from the diff either
  (`core/diff/conflicts_enricher.py::ConflictsEnricher` compares the attribute under its old
  name: "updated" on the default branch, "removed" on the branch), so the conflict gate of a
  direct merge (`RefuseEveryConflictGate`, T073) would still refuse the merge after the exit.
  The functional scenario of T073b for this exit cannot pass until the owner decides how the
  refusal clears: for example by a read of the branch's value from the diff, or by a selection
  of the branch for the conflict in a proposed change.
  Owner decision (2026-12-08): this pull request keeps the refusal without an exit, as a known
  limit. A follow-up ticket builds the exit:
  [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711) (bug, under IFC-3590). Until then, the only way out is to set the value on
  the default branch back, so that the diff holds no conflict (not tested).
