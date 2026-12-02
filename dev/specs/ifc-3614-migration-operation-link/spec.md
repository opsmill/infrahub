# Feature Specification: Link each migration and failed validation of a schema load to the operation that caused it

**Feature Branch**: `ifc-3614-migration-operation-link`

**Created**: 2026-12-01

**Status**: Draft

**Input**: The idea brief [idea-brief.md](idea-brief.md), written with the owner of this work. Its
sources are:

- the storage of schema changes, [IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614), in the
  epic [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590);
- [dev/knowledge/backend/schema-changes.md](../../knowledge/backend/schema-changes.md);
- the specification of [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623), which lists the
  stored link from a migration to its operation as out of scope;
- measurements on the 617 schema unit tests, reported in the brief under "Measurements behind this
  brief".

Every decision was confirmed by the owner, in the brief or in the clarifications of 2026-12-01,
except four statements that Claude proposed in the brief. Each is marked "Proposed in the brief.
The owner raised no objection on 2026-12-01", which is when the owner was told that each is kept
as written.

## Context

A user loads a schema file on a branch. The load stores a schema change: the list of operations
that the file makes, and, under its application, the list of migrations that ran. Nothing connects
the two lists. The user cannot view which change of the file caused each migration.

When the data of the branch refuses the load, the user receives one error text, built from the
messages of the failing nodes. The text does not name the change of the file that caused the failed
constraint validation. When schema processing derived the validated value, no line of the file
mentions that value, so the user cannot find the cause by reading the file.

Example: a file sets `unique: true` on the attribute `serial` of `InfraDevice`. Schema processing
adds `serial__value` to the uniqueness constraints of `InfraDevice`. The load runs
`node.uniqueness_constraints.update` on `InfraDevice`, and refuses the file when two devices share
a serial. The file does not contain the text `uniqueness_constraints`.

This feature adds the connection:

- under each operation of a schema change, the user views the migrations that the operation caused;
- in the refusal of a schema load or a schema check, the user reads which change of the file caused
  each failed validation.

The purpose is to explain what ran and why. The schema diff still decides which migrations and
validations run.

### The people who use this feature

- **A user who loads a schema file**: needs to find, in a refusal, the change of the file to
  correct or the data to fix.
- **A user who reviews the schema change history of a branch**: needs to view what each operation
  of a schema change ran on the data.

## Clarifications

### Session 2026-12-01

- Q: Which of this work and IFC-3623 is merged first? → A: This work. The plan is written against
  the code as it is today.
- Q: When a derived value was calculated from one entry of a list, does a derivation record name
  the entry or the list? → A: "Either is acceptable. 1 is better but not required if too hard to
  determine", where 1 is the entry. A record names the entry where the step knows it, and the list
  otherwise.
- Q: How does a step of schema processing report its derivation records? → A: The step returns
  them, and schema processing returns the records of all its steps. A step does not write them to
  an object that it receives.
- Q: Which form does the line of a failed validation take in a refusal? → A: The validation name
  and its schema path, then each cause in words, with "(derived by schema processing)" after a
  derived cause. Example: "node.uniqueness_constraints.update on InfraDevice failed. Cause: the
  change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing)."
- Q: Where is the `stated` or `derived` value in the `InfrahubSchemaChange` query, and under which
  name? → A: On the edge between an operation and a migration, in a field named `cause`. One
  migration can be `stated` for one operation and `derived` for another, so the value is not a
  field of the migration.
- Q: How do the causes reach the place where the migration records are written? → A: Each
  migration and each validation of the schema diff carries its causes.
- Q: Could the migrations be determined from the individual operations? → A: Not in this work. The
  schema diff decides what runs, as the brief states.
- Q: SC-003 says that a step added without a record cannot be merged, and the matrix detects such
  a step only when a scenario reaches it. Is SC-003 reworded, or is a guard added? → A: Two guards
  are added. In every matrix scenario, each value with a migration or a validation that schema
  processing changed must be the derived value of a record. One test fails for a step of schema
  processing that neither returns records nor is on a reviewed list of steps that derive nothing.
- Q: Are the links written with the migration records or in a second write? → A: With the
  records, in one write. A write that the database rejects stores neither, as today. The owner
  noted that this case is unlikely: the other database queries of the load would have to keep
  working while this one fails.
- Q: Does the query mark a migration that no operation caused? → A: No. The existing `migrations`
  field of an application lists every migration, with or without a cause.
- Q: Are the links stored for the core schema update of an upgrade? → A: Yes. It records its
  migrations through the same code as a schema load.
- Q: Which contexts does the test matrix run? → A: All six, for every change that loads in the
  context: a node, a generic with an inheriting node, a node with a profile, a node with a
  template, a hierarchical generic, and a kind without a human-friendly ID. "More tests are better
  in this case", and the profile and hierarchy contexts must be tested.
- Q: Does the calculation of the migrations and the validations move out of the schema diff? → A:
  No. It stays where it is, and its six item names that are written by hand become named
  constants, so the code that finds the causes does not copy them.
- Q: How is SC-002 verified? → A: In the test matrix, for every validation of every scenario, the
  line of the refusal is rendered and must name an operation. One test against a database checks
  then loads a file whose two validations fail, one with a stated cause and one with a derived
  cause, and asserts the refusal text of both requests.

## Terms

- **Operation**: one change that a schema load makes to the schema of a branch, for example
  "set `unique` to `true` on the attribute `serial` of `InfraDevice`". A schema change stores its
  operations in order.
- **Migration**: one data migration that a schema load runs, identified by its name and its schema
  path, for example `attribute.unique.update` on `InfraDevice.serial`.
- **Constraint validation**: one check of the data of the branch against one constraint of the new
  schema, identified by its name and its schema path, for example
  `node.uniqueness_constraints.update` on `InfraDevice`.
- **Item**: a migration or a constraint validation.
- **Schema processing**: the step of a load that calculates values of the schema from the values
  that the file states, for example the uniqueness constraints of a kind from the `unique`
  attributes of that kind.
- **Stated link**: a link from an item to an operation whose target is the schema path of the item.
  The file states the value that the item acts on.
- **Derived link**: a link from an item to an operation that set a source value from which schema
  processing calculated the value that the item acts on.
- **Derivation record**: what one step of schema processing notes when it calculates a value: the
  derived value and the source values it read. It exists in memory, for one processing run.
- **Cause**: the value of a link, `stated` or `derived`. It is also the name of the field that
  holds that value in the `InfrahubSchemaChange` query.
- **Refusal**: the error text that a schema load or a schema check returns when the data of the
  branch fails a constraint validation.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - View the migrations that each operation of a schema change caused (Priority: P1)

A user reviews a schema change in the history of a branch. Under each operation, the user views the
migrations that the operation caused, and for each migration whether the file states the migrated
value (`stated`) or schema processing derived it from the value that the operation set (`derived`).

**Why this priority**: the history lists operations and migrations without a connection between
them. This story is the stored part of the feature, and the front-end view of a later task reads
it.

**Independent Test**: on a branch where `InfraDevice` has the attribute `serial`, load a file that
sets `unique: true` on `serial`. Query `InfrahubSchemaChange` and read the migrations of the
operation. The test needs no failed validation and no change to the refusal text.

**Acceptance Scenarios**:

1. **Given** a branch where `InfraDevice` has the attribute `serial`, **When** a user loads a file
   that sets `unique: true` on `serial` and queries `InfrahubSchemaChange`, **Then** the operation
   on `unique` lists `attribute.unique.update` on `InfraDevice.serial` as `stated` and
   `node.uniqueness_constraints.update` on `InfraDevice` as `derived`.
2. **Given** a kind with the attributes `name` and `serial`, **When** a user loads a file that
   changes `label` and `human_friendly_id` of the kind, **Then** `attribute.unique.update` is
   listed under the `human_friendly_id` operation only, as `derived`, and not under the `label`
   operation.
3. **Given** a kind with the attributes `name` and `role`, **When** a user loads a file that sets
   `uniqueness_constraints` to `[name]` and `unique: true` on `role`, **Then**
   `node.uniqueness_constraints.update` is listed under the `uniqueness_constraints` operation as
   `stated` and under the `unique` operation on `role` as `derived`.
4. **Given** an operation that caused more migrations than one page holds, **When** the user
   queries the migrations of the operation with a limit and an offset, **Then** the response holds
   that page and the count of all the migrations of the operation, as the migrations of an
   application do.
5. **Given** a generic that a node already inherits from, **When** a user loads a file that adds an
   attribute to the generic, **Then** the `node.attribute.add` migration on the node is listed
   under the `element_add` operation on the generic, as `derived`.

---

### User Story 2 - Find which change of a schema file caused a failed validation (Priority: P2)

A user loads or checks a schema file, and the data of the branch fails a constraint validation. The
refusal starts each failed validation with one line that names the operation or operations that
caused it. The user reads that line to find the change of the file to correct, or the data to fix.

**Why this priority**: a refusal today gives the messages of the failing nodes only. When schema
processing derived the validated value, the user has no way to find the cause from the file. This
story changes an error text and stores nothing, so it follows the stored link in priority.

**Independent Test**: on a branch where two devices share a serial, load the file of User Story 1,
then check the same file. Read the refusal of each request. The test needs no stored record and no
query of the history.

**Acceptance Scenarios**:

1. **Given** two devices that share a serial, **When** the user loads a file that sets
   `unique: true` on `serial`, **Then** the refusal starts the failed
   `node.uniqueness_constraints.update` validation with a line that names the change of `unique` on
   `serial`, before the messages that the refusal gives today.
2. **Given** the same branch and file, **When** the user checks the file, **Then** the refusal of
   the check holds the same line.
3. **Given** a load whose failed validation has no stated operation and no recorded cause, **When**
   the user reads the refusal, **Then** the line of that validation says that no cause is recorded.
4. **Given** a load where two validations fail, **When** the user reads the refusal, **Then** each
   failed validation starts with its own line, followed by its own messages.

Each story can be delivered and tested without the other.

---

### Edge Cases

- A derived value whose source is inside an added definition, such as an attribute added with
  `unique: true`: the link goes to the `element_add` or `node_add` operation. It names the
  operation, not the field inside the definition.
- A new generic with an attribute, adopted by a node in the same load: `node.attribute.add` on the
  node links to both the `node_add` of the generic and the `inherit_from` operation.
- An existing generic adopted by a node: the migration of the inherited attribute links to the
  `inherit_from` operation only.
- An attribute added to a generic that a node already inherits from: the migration on the node
  links to the `element_add` on the generic only.
- `used_by` of a generic: the schema diff does not report it, so it has no operation, no migration
  and no validation.
- A file that adds an attribute and names it in `uniqueness_constraints`:
  `node.uniqueness_constraints.update` links to the `uniqueness_constraints` operation only, and
  `node.attribute.add` to the add. The constraint refers to the attribute. The add is not the
  reason the constraint migration runs.
- A migration that no operation of the load explains, such as one caused by an upgrade that changed
  schema processing: no link (FR-004).
- A path property rewritten after a rename or a removal, such as `human_friendly_id` after an
  attribute rename: the rewrite records its cause as a step of schema processing does. One such
  case was measured. The plan records it where the operations are applied
  ([research.md](research.md), R4). Proposed in the brief. The owner raised no objection on
  2026-12-01.
- A link that cannot be written (clarification of 2026-12-01):
  - The links of a migration are written with its record, in one write.
  - A cause that names an operation that is not stored leaves the migration record without that
    link. The record is kept.
  - When the database rejects the write after its retries, neither the migration records nor their
    links are stored, a warning is logged, and the migrations run. This is what a rejected write
    of the migration records does today, because migration records are best effort.
- A deleted branch: the deletion removes the links with the records of the branch. A test confirms
  it. Proposed in the brief. The owner raised no objection on 2026-12-01.

## Requirements *(mandatory)*

### Functional Requirements

#### Linking an item to its operations

- **FR-001**: Every migration and every constraint validation that an operation of a schema load
  causes MUST be linked to at least one operation of its schema change. Verify: FR-007.
- **FR-002**: A `stated` link MUST be found by matching the schema path of the item (kind,
  attribute or relationship, property) to the target of an operation.
  - The migration name is used only where the path does not hold the property: `node.remove`,
    `node.inherit_from.update`, and the add and the removal of an attribute or a relationship.
  - Verify: a migration name of the form `<type>.<property>.update` added to `MIGRATION_MAP` is
    linked with no change to the matching code.
- **FR-003**: A step of schema processing that derives a value MUST record the derived value and
  its source values.
  - A derived item is linked, as `derived`, to each operation of the load that set one of those
    source values.
  - An attribute or a relationship that a kind inherits from a generic is derived.
  - Verify: in a load that changes `label` and `human_friendly_id` of one kind,
    `attribute.unique.update` links to the `human_friendly_id` operation only.
  - A record names one entry of a list, such as one uniqueness constraint or one generic of
    `inherit_from`, where the step knows the entry. Where it does not, the record names the list,
    and an operation that changed another entry of that list can be linked (clarification of
    2026-12-01).
  - A step returns its records, and schema processing returns the records of all its steps
    (clarification of 2026-12-01).
- **FR-004**: An item with no stated operation and no recorded cause MUST have no link.
  - A stored migration of that kind stays listed under its application, and Infrahub logs a warning
    that names it.
  - Verify: a load whose processing derives a value without a record stores the migration with no
    link.
  - The `InfrahubSchemaChange` query gives no mark to such a migration. The migration is listed
    under its application, by the existing `migrations` field of an application, and under no
    operation. The warning is the only signal that it has no cause (clarification of 2026-12-01).
- **FR-006**: Each link MUST state how it was found: `stated` or `derived`. This value is the cause
  of the link.
  - One item can have a `stated` link to one operation and a `derived` link to another.
  - Verify: a load that sets `uniqueness_constraints` to `[name]` and `unique: true` on `role`
    gives `node.uniqueness_constraints.update` both.

#### The refusal of a load and of a check

- **FR-005**: The refusal of a schema load and of a schema check MUST start each failed validation
  with one line that names the linked operation or operations, before the messages that the refusal
  gives today.
  - The line holds the name of the validation and its schema path, then each cause in words, with
    "(derived by schema processing)" after a derived cause (clarification of 2026-12-01).
  - When no cause is recorded, the line says so.
  - The REST contract does not change: the status code and the fields of the response stay as they
    are. Only the error text changes: it gains one line for each failed validation, and the
    messages of today follow the line of their validation, so they are grouped by validation.
  - Verify: User Story 2.

#### Reading the links

- **FR-008**: Users MUST be able to read, through the `InfrahubSchemaChange` query, the migrations
  of each operation with the `stated` or `derived` value of each, paged and counted like the
  migrations of an application. Verify: User Story 1.
  - The value is on the edge between the operation and the migration, in a field named `cause`
    (clarification of 2026-12-01).

#### The test matrix

- **FR-007**: A test matrix MUST load one change for each schema property whose change needs a
  migration or a validation, and each add and removal of a kind, an attribute and a relationship.
  It MUST fail when a migration or a validation has no link.
  - Verify: removing the record from one step of schema processing makes the matrix fail and name
    the item.
  - The matrix also loads one change for each property that schema processing reads to derive a
    value that has a migration or a validation, when that property is not in the table below:
    `human_friendly_id`, `default_value`, `deprecation`, `generate_template`, and the `regex`,
    `min_length` and `max_length` that an attribute states outside `parameters`. A derived
    migration appears when its source changes, so without these rows the matrix does not reach
    the steps that read them (found by the critique of 2026-12-01).
  - The matrix MUST run each change in each of these contexts where the change loads
    (clarification of 2026-12-01):
    - a node;
    - a generic with an inheriting node;
    - a node with a profile;
    - a node with a template;
    - a hierarchical generic with a node in its hierarchy;
    - a kind without a human-friendly ID. On such a kind schema processing derives the
      human-friendly ID from a unique attribute, and a uniqueness constraint from that ID, so the
      cause passes through a value that has no migration of its own (found while planning).
  - The profile and the hierarchy contexts are required, not optional. The measurements of the
    brief cover no profile and no hierarchy, so the matrix is the first measurement of whether
    schema processing derives a value with a migration there. The owner: "more tests are better in
    this case" and "we need to make sure profile and hierarchy contexts are tested too".
  - The first run of the matrix is the first task of the work, because it gives the list of steps
    of schema processing that need a record. Proposed in the brief. The owner raised no objection
    on 2026-12-01.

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

### Constraints for the plan

These are decisions of the owner. The plan must not replace them with one of the rejected
approaches.

- Links are matched from the migrations and validations of the schema diff to the operations, by
  schema path. The diff stays the only source of what runs.
- Derived causes come from records written by the steps of schema processing themselves. Each step
  returns its records (clarification of 2026-12-01).
- Each migration and each validation of the schema diff carries its causes (clarification of
  2026-12-01).
- A link means cause only: the change of value of the operation is the reason the migration or the
  validation runs. An operation that a value only refers to is not linked.
- Rejected approaches:
  - A table, outside schema processing, of which value can derive from which. It goes out of date
    without an error when schema processing changes.
  - Applying the load once more without each operation and comparing the results. It runs schema
    processing once for each tested operation, about 275 ms each on the core schema.
  - Linking an item with no recorded cause to every operation on the same kind and its generics. It
    names operations that are not causes.
  - Calculating the migrations from the operations and comparing them with the diff. It copies the
    calculation of the diff, and it is needed only when operations decide what runs.

### Key Entities *(include if feature involves data)*

- **Schema change operation**: existing, unchanged.
- **Migration record of an application**: existing, unchanged.
- **Link from an operation to a migration record**: new. It holds `stated` or `derived`. One
  operation can link to several migrations, and one migration to several operations.
- **Derivation record of schema processing**: new, in memory only. It names a derived value and its
  source values for one processing run.
- **Constraint validation**: existing, not stored for a direct load. Its link to an operation is
  calculated for the refusal and is not stored.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the test matrix, every migration and every validation that a load produces is
  linked to at least one operation. The number of unlinked items is 0.
- **SC-002**: In every matrix scenario where a validation fails, the refusal names the change of
  the file that caused it.
  - Verified in two parts (clarification of 2026-12-01): the matrix renders the line of every
    validation of every scenario and asserts that it names an operation, and one test against a
    database asserts the refusal text of a check and of a load.
- **SC-003**: A step of schema processing added without a record cannot be merged: the matrix fails
  and names the unlinked item.
  - Two guards support it (clarification of 2026-12-01):
    - in every matrix scenario, each value with a migration or a validation that differs between
      the schema with the operations applied and the same schema after processing must be the
      derived value of a record;
    - one test fails when schema processing calls a step that neither returns records nor is on a
      reviewed list of steps that derive nothing.
  - A new derivation inside an existing step, on a value that no scenario makes the step write, is
    the case that the two guards do not detect.
- **SC-004**: The time of a schema load and of schema processing is measured before and after the
  change with the existing benchmarks, the result is reported in the pull request, and the added
  time is kept as small as the design allows. No fixed limit is set.

## Assumptions

- No stored record is backfilled. No release tag contains the commit that stores schema changes
  (`f476721143`), checked with `git tag --contains`.
- The link is stored for every application that has migration records, which are a schema load and
  the core schema update of an upgrade (clarification of 2026-12-01).
- A dropdown or enum mutation has one operation and no migration record, so it gets no link and
  its errors do not change. Proposed in the brief. The owner raised no objection on 2026-12-01.
- The link follows the existing edges between records, which hold no `branch` property. A merge and
  a rebase store no records today, so they store no link until IFC-3623.
- The measurements of the brief cover no profile, no hierarchy and no number pool parameter. The
  matrix of FR-007 is the first measurement of those cases.

## Dependencies

- The stored schema changes of [IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614): the
  operation records, the migration records and the `InfrahubSchemaChange` query.
- [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623) changes the same code in two places:
  - its tasks T039 and T040 change how the refusal of a load reads the messages of a validation;
  - its data model moves migration records from an application to a step of an application.
- This work is merged before IFC-3623 (decision of the owner, 2026-12-01). The plan is written
  against the code as it is today, and IFC-3623 adjusts the two places above when it is rebased.
  The link of this work goes from an operation to a migration record, so it does not depend on
  what the migration record hangs from.

## Constitution alignment

This section is Claude's assessment against [constitution.md](../../constitution.md).

- **I. Schema-Driven Integrity**: fits. The diff still decides which migrations and validations
  run.
- **II. Branch-Safe by Default**: fits with a stated limit. The link follows the existing record
  edges, which hold no `branch` property. A merge and a rebase store no records today, so they
  store no link until IFC-3623.
- **III. Type Safety and Explicit Contracts**: fits. The GraphQL field is defined before
  implementation.
- **IV. Test Discipline**: pushes back on one rule. The constitution asks for an E2E test of every
  user-facing feature. This work adds no front-end view, so it has no E2E test. The owner accepted
  this on 2026-12-01. Its highest test is an Integration Docker test of the query after a task
  worker ran the migrations.
- **V. Query Performance and Efficiency**: fits. The new field is paged and read through a loader.
  No new index is planned.
- **VI. Security and Input Boundaries**: fits. The refusal line shows values from the user's own
  file.
- **VII. Simplicity and Maintainability**: fits. One GraphQL field, two link values, and no
  fallback rule. The change to schema processing is the deviation to justify in the plan: it
  replaces a rule table and repeated processing.

## Governance gates crossed

The gates are the "Ask First" lists of `AGENTS.md` and `backend/AGENTS.md`.

- Crossed, database schema or migration change: one new edge type between two existing records,
  with one property. No graph migration. It follows from User Story 1. The owner approved it on
  2026-12-01.
- Crossed, GraphQL schema modification: approved by the owner for one field, `migrations` on
  `InfrahubSchemaChangeOperation`. On 2026-12-01 the owner approved its shape, which adds one
  enumeration, one page type and one edge type beside the field.
- Not crossed: a new database index, a new dependency, a CI/CD workflow change, an authentication
  or authorization change.
- Not crossed, new REST endpoint: none. The error text of two existing endpoints changes.

## Out of Scope

- Operations that decide which migrations and validations run. It becomes a later issue in the
  epic [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590). The owner named it a later goal
  on 2026-12-01. [plan.md](plan.md), "The later goal", says what this work prepares for it.
- A stored validation record for a direct load, and a stored link from a validation to its
  operation. IFC-3623 adds both with its validation record.
- An `operations` field on a migration.
- A link to an operation that a value only refers to.
- A structured field for the operation in the REST response.
- Merge and rebase.
- The front-end view.

## Open points

- The number of steps of schema processing that need a record is not measured. The brief knows
  five: `human_friendly_id`, `unique`, `uniqueness_constraints`, inheritance and the template
  relationship. Reading schema processing while planning gives about 12
  ([research.md](research.md), R4). The first run of the matrix of FR-007 gives the measured
  list.
- The decisions that the critique of 2026-12-01 left to the owner were all taken on that day.
  They are listed in [plan.md](plan.md), "Decisions of the owner after the critique".

## Sources

- [idea-brief.md](idea-brief.md), including its section "Measurements behind this brief" and its
  section "Pointers for the plan".
- [dev/knowledge/backend/schema-changes.md](../../knowledge/backend/schema-changes.md), "The
  records and their edges".
- [IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614),
  [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590) and
  [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623).
- [constitution.md](../../constitution.md).
