# Idea brief: link schema operations to the migrations and validations they cause

**Status**: Ready for next step. Local working document, not committed.

**Seed**: Given the new logic that identifies individual schema operations during a direct schema
load, link every schema migration and every constraint validation caused by a schema change to one
or more specific operations. Ideally each one is tied to a precise change of a single value in the
schema.

## Summary

- Problem: a user who loads a schema file cannot view which change of the file caused each migration
  that ran. A refused load does not name the change that caused the failed constraint validation.
- Needed: under each operation of a schema change, the migrations it caused. In the refusal of a
  load or a schema check, the operation that caused each failed validation.
- Not decided: how many steps of schema processing must record what they derive, and whether this
  work or [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623) is merged first.

Statements marked "Claude recommendation" were proposed by Claude and not confirmed by the owner of
this work. Every other decision was confirmed by the owner.

## Users and value

- Who: a user who loads a schema file, and a user who reviews the schema change history of a branch.
- What they cannot do today:
  - View which operation caused which migration. A schema change lists its operations, and its
    application lists its migrations, with nothing between the two
    ([schema-changes.md](../../knowledge/backend/schema-changes.md), "The records and their edges").
  - Find, in the refusal of a load, the change of the file that caused a failed validation. The
    refusal is one error text built from the messages of the failing nodes
    (`_validate_migrations` in `backend/infrahub/api/schema.py`). When schema processing derived the
    validated value, no line of the file mentions it.
- What better looks like: under each operation, the user views the migrations it caused. In a
  refusal, the user reads which change of the file caused each failed validation.
- Purpose: explain what ran and why. The schema diff still decides which migrations and validations
  run.

## User journeys

### P1: view the migrations that each operation of a schema change caused

- Given a branch where `InfraDevice` has the attribute `serial`,
- when a user loads a file that sets `unique: true` on `serial` and queries `InfrahubSchemaChange`,
- then the operation on `unique` lists `attribute.unique.update` on `InfraDevice.serial` as `stated`
  and `node.uniqueness_constraints.update` on `InfraDevice` as `derived`.

### P2: find which change of a schema file caused a failed validation

- Given two devices that share a serial,
- when the user loads or checks the same file,
- then the refusal starts the failed `node.uniqueness_constraints.update` validation with a line
  that names the change of `unique` on `serial`.

Each journey can be delivered and tested without the other.

## Functional requirements (draft)

- FR-001: Every migration and constraint validation that an operation of a schema load causes MUST
  be linked to at least one operation of its schema change. Verify: FR-007.
- FR-002: A `stated` link MUST be found by matching the schema path of the item (kind, attribute or
  relationship, property) to the target of an operation. The migration name is used only where the
  path does not hold the property: `node.remove`, `node.inherit_from.update`, and the add and
  removal of an attribute or relationship. Verify: a migration name of the form
  `<type>.<property>.update` added to `MIGRATION_MAP` is linked with no change to the matching code.
- FR-003: A step of schema processing that derives a value MUST record the derived value and its
  source values. A derived item is linked, as `derived`, to each operation of the load that set one
  of those source values. An attribute or relationship that a kind inherits from a generic is
  derived. Verify: in a load that changes `label` and `human_friendly_id` of one kind,
  `attribute.unique.update` links to the `human_friendly_id` operation only.
- FR-004: An item with no stated operation and no recorded cause MUST have no link. A stored
  migration of that kind stays listed under its application, and Infrahub logs a warning that names
  it. Verify: a load whose processing derives a value without a record stores the migration with no
  link.
  - Claude recommendation: the `InfrahubSchemaChange` query gets no mark for such a migration. It is
    listed under the application and under no operation, and the warning is the only signal.
- FR-005: The refusal of a schema load and of a schema check MUST start each failed validation with
  one line that names the linked operation or operations, before the messages of today. When no
  cause is recorded, the line says so. The REST contract does not change. Verify: journey P2.
- FR-006: Each link MUST state how it was found: `stated` or `derived`. One item can have a `stated`
  link to one operation and a `derived` link to another. Verify: a load that sets
  `uniqueness_constraints` to `[name]` and `unique: true` on `role` gives
  `node.uniqueness_constraints.update` both.
- FR-007: A test matrix MUST load one change for each schema property whose change needs a migration
  or a validation, and each add and removal of a kind, an attribute and a relationship. It MUST fail
  when a migration or validation has no link. Verify: removing the record from one step of schema
  processing makes the matrix fail and name the item.
  - Claude recommendation: the matrix runs each change in these contexts: a node, a generic with an
    inheriting node, a node with a profile, a node with a template, and a hierarchical generic.
  - Claude recommendation: the first run of the matrix is the first task of the work, because it
    gives the list of steps that need a record.
- FR-008: Users MUST be able to read, through the `InfrahubSchemaChange` query, the migrations of
  each operation with the `stated` or `derived` value of each, paged and counted like the migrations
  of an application. Verify: journey P1.

## Decided approach (constraints for the plan)

These are decisions of the owner. The plan must not replace them with one of the rejected
approaches.

- Links are matched from the migrations and validations of the schema diff to the operations, by
  schema path. The diff stays the only source of what runs.
- Derived causes come from records written by the steps of schema processing themselves.
- A link means cause only: the change of value of the operation is the reason the migration or
  validation runs. An operation that a value only refers to is not linked.
- Rejected approaches:
  - A table, outside `process()`, of which value can derive from which. It goes out of date without
    an error when `process()` changes.
  - Applying the load once more without each operation and comparing the results. It runs
    `process()` once for each tested operation, about 275 ms each on the core schema.
  - Linking an item with no recorded cause to every operation on the same kind and its generics. It
    names operations that are not causes.
  - Calculating the migrations from the operations and comparing them with the diff. It copies
    `process_diff`, and it is needed only when operations decide what runs.

## Key entities

- Schema change operation: existing, unchanged.
- Migration record of an application: existing, unchanged.
- Link from an operation to a migration record: new. It holds `stated` or `derived`. One operation
  can link to several migrations, and one migration to several operations.
- Derivation record of schema processing: new, in memory only. It names a derived value and its
  source values for one processing run.
- Constraint validation: existing, not stored for a direct load.

## Edge cases

- A derived value whose source is inside an added definition, such as an attribute added with
  `unique: true`: the link goes to the `element_add` or `node_add` operation. It names the
  operation, not the field inside the definition.
- A new generic with an attribute, adopted by a node in the same load: `node.attribute.add` on the
  node links to both the `node_add` of the generic and the `inherit_from` operation.
- An existing generic adopted by a node: the migration of the inherited attribute links to the
  `inherit_from` operation only.
- An attribute added to a generic that a node already inherits from: the migration on the node links
  to the `element_add` on the generic only.
- `used_by` of a generic: the schema diff does not report it, so it has no operation, migration or
  validation.
- A file that adds an attribute and names it in `uniqueness_constraints`:
  `node.uniqueness_constraints.update` links to the `uniqueness_constraints` operation only, and
  `node.attribute.add` to the add.
- A migration that no operation of the load explains, such as one caused by an upgrade that changed
  schema processing: no link (FR-004).
- Claude recommendation: a path property rewritten after a rename or a removal records its cause as
  a step of schema processing does. One such case was measured (`human_friendly_id` with an
  attribute rename). How the rewrite records it has not been read.
- Claude recommendation: when a link cannot be written, the migration record is kept without it, as
  migration records are best effort today.
- Claude recommendation: deleting a branch removes the links with the records. A test confirms it.

## Success criteria (draft)

- SC-001: In the test matrix, every migration and validation that a load produces is linked to at
  least one operation. The number of unlinked items is 0.
- SC-002: In every matrix scenario where a validation fails, the refusal names the change of the
  file that caused it.
- SC-003: A step of schema processing added without a record cannot be merged: the matrix fails and
  names the unlinked item.
- SC-004: The time of a schema load and of schema processing is measured before and after the change
  with the existing benchmarks, the result is reported in the pull request, and the added time is
  kept as small as the design allows. No fixed limit is set.

## Constitution alignment

This section is Claude's assessment against [constitution.md](../../constitution.md).

- I. Schema-Driven Integrity: fits. The diff still decides which migrations and validations run.
- II. Branch-Safe by Default: fits with a stated limit. The link follows the existing record edges,
  which hold no `branch` property. A merge and a rebase store no records today, so they store no
  link until IFC-3623.
- III. Type Safety and Explicit Contracts: fits. The GraphQL field is defined before implementation.
- IV. Test Discipline: pushes back on one rule. The constitution asks for an E2E test of every
  user-facing feature. This work adds no front-end view, so its highest test is a component test of
  the stored link and the query.
- V. Query Performance and Efficiency: fits. The new field is paged and read through a loader. No
  new index is planned.
- VI. Security and Input Boundaries: fits. The refusal line shows values from the user's own file.
- VII. Simplicity and Maintainability: fits. One GraphQL field, two link values, and no fallback
  rule. The change to `process()` is the deviation to justify in the plan: it replaces a rule table
  and repeated processing.

## Governance gates crossed

The gates are the "Ask First" lists of `AGENTS.md` and `backend/AGENTS.md`.

- [x] Database schema or migration change: one new edge type between two existing records, with one
  property. No graph migration. It follows from journey P1 and was not approved as a separate item.
- [x] GraphQL schema modification: approved by the owner for one field, `migrations` on
  `InfrahubSchemaChangeOperation`.
- [ ] New database index: none planned.
- [ ] New dependency: none.
- [ ] CI/CD workflow change: none.
- [ ] Authentication or authorization change: none.
- [ ] New REST endpoint: none. The error text of two existing endpoints changes.

## Assumptions

- No backfill of stored records. No release tag contains the commit that stores schema changes
  (`f476721143`), checked with `git tag --contains`.
- Claude recommendation: the link is stored for every application that has migration records, which
  are a schema load and the core schema update of an upgrade.
- Claude recommendation: a dropdown or enum mutation has one operation and no migration record, so
  it gets no link and its errors do not change.

## Out of scope (v1)

- Operations that decide which migrations and validations run. It becomes a later issue in the epic
  [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590).
- A stored validation record for a direct load, and a stored link from a validation to its
  operation. IFC-3623 adds both with its validation record.
- An `operations` field on a migration.
- A link to an operation that a value only refers to.
- A structured field for the operation in the REST response.
- Merge and rebase.
- The front-end view.

## Open questions

- [NEEDS CLARIFICATION: how many steps of schema processing need a record. Known so far:
  `human_friendly_id`, `unique`, `uniqueness_constraints`, inheritance and the template
  relationship. The first run of the matrix gives the full list.]
- [NEEDS CLARIFICATION: which of this work and IFC-3623 is merged first. Tasks T039 and T040 of
  IFC-3623 change the same validation messages, and its data model moves migration records from an
  application to a step.]

## Measurements behind this brief

The 617 schema unit tests (`backend/tests/unit/core/schema_change` and
`backend/tests/unit/core/schema`) were run with a temporary pytest plugin that classifies each
migration and validation by the operation that states it. The tests gave 15 distinct operation
lists, the largest with 87 operations.

| Group | Migrations (47) | Validations (93) |
| --- | --- | --- |
| An operation states it | 36 | 82 |
| An operation on a generic states it, for each inheriting kind | 5 | 5 |
| Schema processing derives it | 6 | 6 |

The six derived migrations, each with a validation of the same name:

- `node.uniqueness_constraints.update`, caused by:
  - an operation on `unique` of an attribute;
  - an operation on `human_friendly_id`;
  - an operation on `human_friendly_id` together with an attribute rename.
- `attribute.unique.update`, caused by:
  - an operation on `uniqueness_constraints`;
  - an operation on `human_friendly_id`.
- `node.relationship.remove` on `object_template`, caused by an operation on `generate_template`.

Eleven more loads were run by hand through the candidate builder. They gave the edge cases on
attributes added with `unique`, on `uniqueness_constraints` and on generics, including a derived
`node.attribute.add` when a node adopts a generic.

Limits of these measurements:

- No case covers a profile, a hierarchy or a number pool parameter.
- The time of 275 ms is the existing benchmark of a device schema laid over the core schema and
  processed (`backend/tests/benchmark/test_schema_candidate_builder.py`), on one machine. Building
  the candidate of the same load takes 551 ms. No customer schema was measured.

The properties whose change needs a migration or a validation, counted from the schema models. A
derived item can exist only when schema processing writes one of them.

| Model | Properties |
| --- | --- |
| Node | `name`, `namespace`, `uniqueness_constraints`, `inherit_from`, `hierarchy`, `parent`, `children`, `generate_profile` |
| Generic | `name`, `namespace`, `uniqueness_constraints`, `hierarchical`, `generate_profile` |
| Attribute | `kind`, `name`, `optional`, `read_only`, `unique`, `choices`, `enum`, `min_length`, `max_length`, `regex`, `parameters` |
| Text parameters | `min_length`, `max_length`, `regex` |
| Number parameters | `min_value`, `max_value`, `excluded_values` |
| Number pool parameters | `start_range`, `end_range`, `ranges`, `allocation_scope` |
| Relationship | `name`, `peer`, `cardinality`, `optional`, `min_count`, `max_count`, `common_parent` |

## Pointers for the plan

Read in full:

- From the diff to migrations and validations: `process_diff` and `add_validator_for_migration` in
  `backend/infrahub/core/models.py`. The second adds a validation with the name and path of each
  migration that has a checker, so one link calculation serves both.
- Steps that derive uniqueness values: `_propagate_human_friendly_id_to_constraints` and
  `sync_uniqueness_constraints_and_unique_attributes` in
  `backend/infrahub/core/schema/schema_branch.py`.
- How a load builds its operations: `backend/infrahub/core/schema_change/operation_builder.py` and
  `backend/infrahub/core/schema_change/candidate.py`.
- Validations of a load and a check: `_validate_migrations` in `backend/infrahub/api/schema.py`.
- The records and their queries: [schema-changes.md](../../knowledge/backend/schema-changes.md).

Found but not read in full:

- `process_inheritance` and `manage_object_template_relationships` in `schema_branch.py`. The
  measured loads behave as if these steps derive the values.
- The rewrite of path properties after a rename:
  `backend/infrahub/core/schema_change/field_name_changes.py`.
- Where migration records are created: `SchemaChangeMigrationCreateQuery` in
  `backend/infrahub/core/schema_change/repository.py`.

Related work:

- The specification of IFC-3623, in `dev/specs/ifc-3623-replay-migrations-on-merge/` of the IFC-3623
  work, which is not in this branch.
  Its `data-model.md` defines the validation record, and its `spec.md` lists the stored link from a
  migration to its operation as out of scope. None of its 105 tasks is done.
- The storage of schema changes: [IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614).

The classifier used for the measurements is a starting point for the matrix of FR-007. It was a
temporary local file and is not part of this branch.
