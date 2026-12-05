---

description: "Task list for the link from a schema operation to the migrations and validations it caused (IFC-3614)"
---

# Tasks: Link each migration and failed validation of a schema load to the operation that caused it

**Input**: Design documents from `dev/specs/ifc-3614-migration-operation-link/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Branch**: `ifc-3614-migration-operation-link`. This work is merged before IFC-3623.

**Tests**: included. The constitution requires them, FR-007 is itself a test matrix, and the
first run of that matrix decides which steps of schema processing change.

**Organization**: the shared work first, then one phase for each user story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel with the other `[P]` tasks of the same group. Different files, no
  dependency on an incomplete task.
- **[Story]**: the user story of [spec.md](spec.md) that the task belongs to.
- Every task names its file. A site inside a file is named by its enclosing symbol.
- "R5" means section R5 of [research.md](research.md).
- A task that changes a step of schema processing writes the failing unit test of the step first,
  then the change.

## Gates

| Gate | Blocks | Who |
| --- | --- | --- |
| The new edge type `SCHEMA_OPERATION_CAUSED_MIGRATION` is a database schema change of the "Ask First" list of `AGENTS.md`. The owner approved it on 2026-12-01 | T030, T033 | Done |
| The GraphQL shape of [contracts/graphql-operation-migrations.md](contracts/graphql-operation-migrations.md): approved by the owner on 2026-12-01, with the cause on the edge | T039, T040 | Done |
| The first run of the matrix is compared with the table of R4, and the table is corrected (T012) | T014 to T025 | The implementer |
| Every item of every matrix scenario has a cause (T026) | Phase 3 and Phase 4 | The implementer |

## Rules for every task

- Load `dev/guidelines/backend/python.md` before writing back-end Python,
  `dev/guidelines/backend/testing.md` before writing a test, and
  `dev/guidelines/code-doc-style.md` before writing a docstring or a comment.
- Load `dev/guidelines/backend/component-design.md` before adding a class. `SchemaCauseLinker` and
  `ValidationRefusalRenderer` take no collaborator. The candidate builder takes the linker as a
  required constructor argument, and `core/schema_change/factory.py` builds it.
- Load `dev/knowledge/backend/schema-changes.md` before changing the schema load, the migration
  flow or the `InfrahubSchemaChange` query.
- Load `dev/knowledge/backend/query-pattern.md`, `dev/knowledge/backend/database-schema.md` and the
  `neo4j-cypher-guide` skill before writing Cypher. Every query is parameterized and returns a
  typed result.
- Load `dev/guidelines/backend/prefect-payloads.md` before changing a model that a `@flow`
  receives.
- Load `dev/guidelines/constants.md` before adding a constant.
- A method that produces records returns them. No task passes in an object for a step to write
  to (R2).
- `process_diff` creates the same migrations and validations as before each task. No task changes
  which items exist (spec, "Constraints for the plan").
- No test name, comment or docstring names a Jira ticket, a requirement ID or this directory.
- Tests use the dataclass test case pattern of `dev/guidelines/backend/testing.md` where several
  cases share one assertion, and assert exact expected values.
- Run the Docker-backed test suites (component, functional, integration) one at a time. They share
  one database.
- The documents of this directory stay local and are not committed.
- When a task changes a value that another file of this directory states (a field name, an edge
  name, a count), grep this directory for the old value and update every file in the same step.

---

## Phase 1: Setup

**Purpose**: the measurement that SC-004 compares with.

- [X] T001 Run the three benchmarks of R14 on the commit before the first change
  (`uv run pytest backend/tests/benchmark/test_schemabranch_process.py backend/tests/benchmark/test_schema_candidate_builder.py --benchmark-only`)
  and write the three results, the commit and the machine to the local file
  `dev/specs/ifc-3614-migration-operation-link/pr-notes.md`.
  Run again on `0cfac84c04` (`develop`), the base of the branch after the first rebase, with Python
  3.14.4, and again on `7b5d008ef7` (`develop`), the base after the second rebase; `pr-notes.md`
  holds the run on `7b5d008ef7` only

---

## Phase 2: Foundational (blocking prerequisites)

**Purpose**: every migration and every validation of a candidate carries its causes. Both user
stories read them.

**CRITICAL**: no user story task starts before the checkpoint of this phase.

### The structures

- [X] T002 [P] Create `backend/infrahub/core/schema/derivation.py` with the two frozen dataclasses
  of [data-model.md](data-model.md):
  - `SchemaValueRef`: `kind` (text, "always. The kind after the load"), `path_type`
    (`SchemaPathType`: "`node` for the kind or a property of the kind, `attribute` or
    `relationship` for an element or a property of an element"), `element_name` (text, optional),
    `property_name` (text, optional, "Dotted when nested, such as `parameters.regex`"), `entry`
    (text, optional, one entry of a list property);
  - `SchemaDerivation`: `derived` (`SchemaValueRef`), `sources` (tuple of `SchemaValueRef`, "At
    least one");
  - the text of an entry: for `uniqueness_constraints`, "the paths of the constraint, sorted,
    joined by a comma"; for `inherit_from`, "the kind of the generic".
  Add unit tests of the entry text in `backend/tests/unit/core/schema/test_derivation.py`.
  As built: `SchemaValueRef` and `SchemaDerivation` raise `SchemaDerivationError`
  (`backend/infrahub/exceptions.py`), not `ValueError`, for a form outside the table of
  [data-model.md](data-model.md), an `entry` on a property other than `uniqueness_constraints` and
  `inherit_from` of a kind, or no source, so a schema load does not report a broken record as an
  invalid schema (R2)
- [X] T003 [P] In `backend/infrahub/core/constants/__init__.py`, add the enumeration
  `SchemaOperationCause` with the values `stated` and `derived`, and named constants for the six
  item names that `process_diff` writes by hand: `node.remove`, `node.inherit_from.update`,
  `node.attribute.add`, `node.relationship.add`, `node.attribute.remove`,
  `node.relationship.remove` (R5)
- [X] T004 In `backend/infrahub/core/models.py`: make
  `SchemaUpdateValidationResult.process_diff` and `_process_attrs_rels` read the six constants of
  T003, with the same items as before; add the frozen Pydantic model `SchemaItemCause`
  (`operation_position`: integer, "the position of the operation in the operations of the
  candidate, from 0"; `cause`: `SchemaOperationCause`); add `causes: list[SchemaItemCause]`, empty
  by default, to `SchemaUpdateMigrationInfo` and `SchemaUpdateConstraintInfo`.
  `SchemaUpdateConstraintInfo.__hash__` stays as it is
- [X] T005 In
  `backend/infrahub/core/validators/models/validate_migration.py::SchemaValidateMigrationData.serialize_model`,
  dump each constraint without `causes`, so the payload of the validation workflow does not change
  (R7)
- [X] T006 [P] Write the payload tests beside the models they cover:
  `SchemaApplyMigrationData` with a migration that holds two causes is dumped to JSON and read
  back with the same causes, in `backend/tests/unit/core/migrations/schema/test_models.py`;
  `SchemaValidateMigrationData` dumps a constraint that holds causes without the field, in
  `backend/tests/unit/core/validators/models/test_validate_migration.py` (R13)

### The linker

- [X] T007 Write the failing unit tests of the linker in
  `backend/tests/unit/core/schema_change/test_cause_linker.py`, with operations, items and records
  built by hand (R5, R6, R13):
  - the target of each of the six hand-written item names, and of a `<type>.<property>.update`
    name that the linker does not name (the verification of FR-002);
  - a stated cause for each operation type of the first table of R5, including `node_rename` for
    `node.name.update` and `node.namespace.update`, and an operation on `parameters` whole for an
    item on `parameters.regex`;
  - `element_add` states its element and no property of it;
  - the three name cases of R6: a relationship renamed with a new relationship added under the
    freed name, a swap of two relationship names, a removal with a rename onto the removed name;
  - a kind renamed in the same load as a property change of one of its attributes;
  - a derived cause through one record, through a chain of two records, and through a record
    whose source is inside an added attribute and inside an added kind;
  - the entry rule of R3: an operation on a list sets an entry only when the entry is in exactly
    one of its `value` and `previous_value`; a reference without an entry matches every record of
    the property;
  - a loop between two records ends;
  - an operation that is both a stated and a derived cause is kept as `stated`;
  - an item with no operation and no record has no cause;
  - the causes are ordered by operation position
- [X] T008 Implement `SchemaCauseLinker` in
  `backend/infrahub/core/schema_change/cause_linker.py`, with the single method
  `link(*, operations, validation, derivations)` that returns a copy of the validation result
  where each migration and each constraint holds its causes (R5, R6). It reads no schema and no
  database. Make T007 pass

### The applier, the processing run and the candidate builder

- [X] T009 In `backend/infrahub/core/schema/schema_branch.py`, make `process`,
  `process_pre_validation`, `process_validate` and `process_post_validation` return
  `list[SchemaDerivation]`, each the sum of the lists of its steps (R2). No step returns a record
  yet, so each list is empty
- [X] T010 In `backend/infrahub/core/schema_change/applier.py`: add the frozen dataclass
  `AppliedSchema` (`schema`: `SchemaBranch`; `derivations`: list of `SchemaDerivation`, "the
  records of the rewrite of path properties, then those of the processing run"); add a method that
  applies the operations and rewrites the path properties without processing; make `apply` call
  it, process, and return `AppliedSchema`. Update every caller to read `.schema`:
  `backend/infrahub/core/schema_change/candidate.py`,
  `backend/tests/unit/core/schema_change/helpers.py::RecordingSchemaChangeApplier`,
  `conftest.py`, `test_applier.py`, `test_applier_changed_target.py`, `test_applier_known_bugs.py`,
  `test_candidate.py` and `test_operation_builder.py` of the same directory, and
  `backend/tests/component/cli/test_core_schema_update.py`.
  As built: no method applies without processing. `SchemaChangeApplier` receives its processing
  step through its constructor, a `SchemaProcessor` (the protocol of `applier.py`), and
  `backend/infrahub/core/schema_change/factory.py` passes `SchemaBranchProcessor` of
  `backend/infrahub/core/schema_change/schema_processor.py`. `apply` applies the operations,
  rewrites the path properties, then calls the processor, and returns an `AppliedSchema` that
  always holds a processed schema, with `rewrite_derivations`, `processing_derivations` and the
  property `derivations` that joins them, the records of the rewrite first (R13, decision of the
  owner on notes 6 to 8). `test_candidate.py` (except through `RecordingSchemaChangeApplier`) and
  `test_core_schema_update.py` do not read the result of `apply`, so they changed only in T011, for
  the linker argument
- [X] T011 In `backend/infrahub/core/schema_change/candidate.py`, give `SchemaCandidateBuilder`
  the linker as a required constructor argument and call it in `_validate`, with the operations,
  the validation result and the derivations of the applied schema (an empty list when no operation
  is applied). Build the linker in
  `backend/infrahub/core/schema_change/factory.py::build_schema_candidate_builder`, and update the
  tests that build the candidate builder by hand

### The matrix and its first run

- [X] T012 Write the matrix (FR-007, R13):
  - `backend/tests/unit/core/schema_change/cause_matrix_cases.py`: one case for each property of
    the table of FR-007 in [spec.md](spec.md), each add and each removal of a kind, an attribute
    and a relationship, and one case for each source property (`human_friendly_id`,
    `default_value`, `deprecation`, `generate_template`, the `regex`, `min_length` and
    `max_length` that an attribute states outside `parameters`, and a rename of a kind that has a
    template). Each case runs in each of the six contexts where it loads: a node, a generic with
    an inheriting node, a node with a profile, a node with a template, a hierarchical generic with
    a node in its hierarchy, a kind without a human-friendly ID. The module lists each pair of a
    case and a context that it leaves out, with the reason. Reuse the helpers of
    `backend/tests/unit/core/schema_change/helpers.py` where they fit;
  - `backend/tests/unit/core/schema_change/test_cause_matrix.py`: the function
    `find_items_without_cause(candidate)` and one test for each pair, which builds the candidate
    with `SchemaCandidateBuilder.from_schema_root` and asserts that the function returns no item.
  Run it. Write the items without a cause, by case and context, to the local file
  `dev/specs/ifc-3614-migration-operation-link/matrix-first-run.md`. Compare the list with the
  table of R4 and correct R4, including its list of steps that are expected to need no record.
  The profile and the hierarchy contexts are required: report what the first run shows for them
  even when it shows no item.
  As built: 50 cases, among them two that the list above does not name and that reach
  `cleanup_inherited_elements` (`attribute_named_by_path_properties_removed`,
  `node_inherit_from_entry_removed`); 300 pairs, 20 left out with their reason, 280 run. First run: 198
  pass, 79 fail for an item without a cause, 3 fail because the load is refused
  (`matrix-first-run.md`). The run after the first rebase, onto
  `develop` (`0cfac84c04`), gives the same result, item for item. The three refused pairs are then
  left out, by the decision of the owner for finding 2 of T013 (R4): 23 left out, 277 run, 198 pass,
  79 fail for an item without a cause, none for another reason
- [X] T013 Stop and report to the owner when the first run shows a step that R4 does not list and
  whose record needs a decision: a value derived late in a run that gives its item in the next
  load ([plan.md](plan.md), "Risks"), a property of an attribute that a node already inherits, or
  a context where a case fails for a reason other than a missing record. Record the decision in
  `dev/specs/ifc-3614-migration-operation-link/research.md`, R4.
  As built: R4 records the decisions of the owner on the three findings. For finding 3, the two
  cases stay in the matrix, and
  `test_a_node_that_stops_inheriting_the_attribute_of_its_human_friendly_id_can_be_processed_again`
  in `backend/tests/unit/core/schema_change/test_applier_known_bugs.py` is a strict expected-failure
  test of the second processing run

### The records of each step

Each task writes the unit tests of the step in
`backend/tests/unit/core/schema/test_schema_branch_derivations.py` (a step that derives returns the
records of the table of R4; a step that changes nothing returns an empty list), then changes the
step in `backend/infrahub/core/schema/schema_branch.py`. A step returns a record only for a value
that differs after the step from what it was before
([contracts/derivation-records.md](contracts/derivation-records.md)). The tasks touch one file
and run one after another.

- [X] T014 `process_default_values` (`optional` of an attribute, from its `default_value`) and
  `process_deprecations` (`optional` of an attribute or a relationship, from its `deprecation`)
  (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`)
- [X] T015 `_reconcile_legacy_attribute_parameters` and `_reconcile_legacy_attr_params`:
  `parameters.regex`, `parameters.min_length` and `parameters.max_length` from the field outside
  `parameters`, and the other direction. Add the comparison with the value before, because the
  helper assigns without comparing (R2) (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  First run of the matrix: the two steps derive no value with an item, and R4 moved them to its list
  of steps that need no record (`matrix-first-run.md`). They return no record
  and need no comparison. T028 names `_reconcile_legacy_attribute_parameters` in its list of steps
  that derive nothing; `_reconcile_legacy_attr_params` is called by it and by no processing phase,
  so the guard of T028 does not read it.
  As built: no code change. Read again on the branch: `SchemaBranch.load_schema` still reconciles
  the schema file before the operation builder reads it, and `PROPERTY_NAMES_TO_IGNORE` in
  `backend/infrahub/core/models.py` still leaves the legacy `regex`, `min_length` and `max_length`
  out of `process_diff`. Both steps keep the return type `None`
- [X] T016 `process_cardinality_counts`: `min_count` and `max_count` of a relationship, from its
  `cardinality` and `optional` (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`)
- [X] T017 `process_human_friendly_id`, `_derive_human_friendly_id` (`human_friendly_id` of a kind,
  from `unique` of the first unique attribute, or from one entry of `uniqueness_constraints`) and
  `_propagate_human_friendly_id_to_constraints` (one entry of `uniqueness_constraints`, from
  `human_friendly_id`) (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: the two helpers return `list[SchemaDerivation]`, and `process_human_friendly_id` returns
  their records in the order it calls them. Its three calls in `process_pre_validation` (twice) and
  `process_post_validation` add their records to the phase sum
- [X] T018 `sync_uniqueness_constraints_and_unique_attributes`: `unique` of an attribute from one
  entry of `uniqueness_constraints`, and one entry from `unique` of an attribute. Add the comparison
  for an inherited attribute that a constraint names, which the step sets in every run (R2)
  (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: the comparison decides the record only; the step still assigns `unique` as before. The
  step now visits the attributes it makes unique in sorted order, so the records come in a fixed
  order. Its three calls (in `process_pre_validation` twice and in `process_validate`) add their
  records to the phase sum. After T014 to T018, the matrix gives 277 pairs run, 240 pass, 37 fail
  (`matrix-first-run.md`, "Run after T014 to T018")
- [X] T019 `process_inheritance`, and
  `backend/infrahub/core/schema/node_inheritance_handler.py::NodeInheritanceHandler.inherit_from_interface`,
  which returns its records: an attribute or a relationship added to a node, a property copied
  from a generic, `hierarchy`, and a path property rewritten after a rename on the generic. The
  sources are the attribute, the relationship or the property of the generic, and the entry of
  `inherit_from`. Add the comparison to the `_update_*_for_renamed_attributes` helpers. The tests
  of the handler go in `backend/tests/unit/core/schema/test_node_inheritance.py`.
  As built: `process_inheritance` itself sets `hierarchy`, so it returns that record (sources:
  `hierarchical` of the generic and its entry of `inherit_from`) after the records of the handler.
  The handler returns a record for each of the eight properties it copies; a copied
  `uniqueness_constraints` gives one record for each constraint. A rewritten path property takes
  as sources `name` of each renamed attribute that the value before named, then the entry of
  `inherit_from`; a rewritten `uniqueness_constraints` gives one record for each constraint that is
  in only one of the lists before and after (R4, "As built"). An update of an attribute or a
  relationship that the node already inherits gives no record (R4). The rename helpers return a
  `SchemaPathRewrite` (`_rewrite_paths_for_renamed_attributes`), which the handler writes with
  `set_rewritten_paths` and passes to `path_property_derivations` (R2, decision of the owner on
  note 17). Tests of `process_inheritance` in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`. Commit `b1447c4865`, with
  T020
- [X] T020 `process_hierarchy`: one entry of `inherit_from`, `parent` and `children`, from
  `hierarchy` of the node (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: the order of the steps does not change (R4, decision of the owner on finding 1). After
  T019 and T020, the matrix gives 248 passing pairs of 277, and the 32 items of these two steps have
  a cause
- [X] T021 `manage_object_template_schemas` and `manage_object_template_relationships`: the
  `object_template` relationship of a node, from `generate_template`; its `peer`, from `name` and
  `namespace` of the node (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: a removal takes as sources each reason that applies (`generate_template`, `namespace`
  in a restricted namespace, the kind itself when it is removed). A setting reset to a constant on
  an existing relationship gives no record. Commit `2a6567e2a4`; the matrix gives 256 passing pairs
- [X] T022 `add_hierarchy_generic` and `add_hierarchy_node`: the `parent` and `children`
  relationships and their `peer`, from `hierarchical` of the generic, and from `parent`, `children`
  and `hierarchy` of the node (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: the records of a node's `parent` take `parent` and `hierarchy` of the node as sources,
  those of `children` take `children` and `hierarchy`. Commit `cae611d1ae`; the matrix gives 267
  passing pairs, and the 10 pairs that fail are those of T024
- [X] T023 `cleanup_inherited_elements`: a path property with the name of a removed inherited
  attribute or relationship taken out, from the attribute or the relationship of each generic of the
  node and from `inherit_from` as a whole list (R3). Compare each path property before and after
  `apply_schema_path_updates` (`backend/infrahub/core/schema/schema_branch.py`, tests in
  `backend/tests/unit/core/schema/test_schema_branch_derivations.py`).
  As built: the step takes the `SchemaPathRewrite` that `BaseNodeSchema.rewrite_schema_paths`
  returns for a copy of the node, which replaces `apply_schema_path_updates`, writes it with
  `set_rewritten_paths`, and passes it to
  `core/schema/path_rewrite_derivation.py::path_property_derivations`. A changed
  `uniqueness_constraints` gives one record for each constraint that is in only one version. Each
  record takes the removed elements that its own property, or its own constraints, named, on each
  generic of the node.
  `process_post_validation` adds them before those of `process_human_friendly_id`. The step gives
  no item in the matrix (R4). The strict expected-failure test of decision 3 stays an expected
  failure. Commit `9bfb0fcc7c`
- [X] T024 In `backend/infrahub/core/schema_change/field_name_changes.py`, make
  `FieldNameChanges.rewrite_paths` return one record for each path property that the rewrite
  changed (derived: the path property; sources: `name` of each renamed attribute or relationship
  that the property named, and each removed one), and collect them in
  `backend/infrahub/core/schema_change/applier.py`. Tests in
  `backend/tests/unit/core/schema_change/test_field_name_changes.py` and `test_applier.py`.
  As built: a changed `uniqueness_constraints` gives one record for each constraint that is in only
  one of the lists, through `path_property_derivations`. A removed element is a reference
  to the element with the name before the load, which `element_remove` holds; `FieldNameChanges.remove`
  takes the element, so that the reference says whether it is an attribute or a relationship. A
  changed value that names no renamed or removed element, which only the removal of a duplicate
  constraint gives, takes every renamed and removed element of the kind as sources (R4, "As built
  for the row of the rewrite of the applier"). `SchemaChangeApplier.apply` is the only caller of
  `rewrite_paths`, before it calls its processor. After T024, the matrix gives 277 pairs run, 277
  pass (`matrix-first-run.md`, "Run after T024"). Commit `59aa709f9b`
- [X] T025 For each step that `matrix-first-run.md` lists and T014 to T024 do not cover, add its
  unit tests and its records in the same two files as T014, and add its row to the table of R4.
  As built: no step is left. Every step that `matrix-first-run.md` lists is covered by T014 to T024
  (T015 by its move to the list of steps that need no record), and every pair of the matrix passes
  after T024. No code change; R4 records it

### The checkpoint tests

- [X] T026 Run `backend/tests/unit/core/schema_change/test_cause_matrix.py`: every pair passes.
  Add to the same file the tests that assert the exact causes, with `stated` or `derived`, of
  acceptance scenarios 1, 2, 3 and 5 of User Story 1 and of each edge case of
  [spec.md](spec.md), "Edge Cases" that names a cause.
  As built: the matrix passes, 277 of 277 pairs. `test_each_item_of_a_schema_change_has_its_exact_causes`
  has 11 cases that assert the operations of the load and every item with its exact causes; with
  `test_an_item_that_no_operation_of_the_load_explains_has_no_cause`, they cover (R13, "As built"):
  - scenario 1: `unique_set_on_an_attribute`; scenario 2: `label_and_human_friendly_id_changed`;
    scenario 3: `uniqueness_constraints_set_and_unique_set_on_another_attribute`, in the context
    of a kind without a human-friendly ID, because the kind of the other contexts already holds the
    constraint `[name]`; scenario 5 and the edge case of an attribute added to a generic that a
    node already inherits from: `attribute_added_to_a_generic_that_a_node_inherits_from`;
  - the edge cases: `attribute_added_with_unique`, `new_generic_with_an_attribute_adopted_by_a_node`,
    `existing_generic_adopted_by_a_node` (its exact items also show that `used_by` of the generic
    gives no item), `attribute_added_and_named_in_uniqueness_constraints`,
    `attribute_named_by_the_path_properties_renamed` and `_removed`, and the migration that no
    operation explains (a branch schema that lacks a value that processing derives today);
  - `attribute_of_an_inherited_uniqueness_constraint_removed_from_the_generic`: the removal of
    `role` from the generic, whose uniqueness constraint names it. The uniqueness constraint items
    of the generic and of the node, and `attribute.unique.update` on `serial` of the generic, are
    derived from the removal.
  - Edge cases judged as naming no cause of a candidate item: `used_by` (no item; covered by the
    exact items above), a link that cannot be written and a deleted branch (storage: T031, T033,
    T034)
- [X] T027 In `backend/tests/unit/core/schema_change/test_cause_matrix.py`, add the two parts of
  SC-003 that the matrix holds (R13):
  - a test that passes `find_items_without_cause` a candidate that the linker built with no
    derivation record, for a scenario with a derived item, and asserts the name and the schema
    path of the item it returns;
  - the guard on derived values, for every pair: take the schema from the method of T010 that
    does not process (`SchemaChangeApplier.apply_without_processing`), process it, calculate the items of the diff between the two with
    `SchemaBranch.diff` and `SchemaBranch.validate_update`, and assert that each matches the
    derived value of a record of that run. When `SchemaBranch.diff` refuses a schema that is not
    processed, stop and report it.
  As built: `SchemaBranch.diff` and `validate_update` accept the schema before processing, in all
  277 pairs. The guard is
  `test_every_value_with_an_item_that_processing_changes_is_derived_by_a_record`. It shares the
  candidate of each pair with the matrix test through the module-scoped fixture `matrix_run`. The
  matrix builds the applier with `RecordingSchemaProcessor` of `helpers.py`, the processor that
  keeps a copy of the schema it receives, before processing, and the records of the processing run
  (R13, decision of the owner on notes 6 to 8). The method of T010 that does not process is gone. It
  leaves out the items of a kind that the load adds or removes (R13, "As built"). It added 15.9 s to
  the module (132.1 s before, 153.5 s with the
  13 other new tests). `test_an_item_derived_by_processing_has_no_cause_in_a_candidate_built_with_no_record`
  is the first part; `test_the_items_that_processing_changes_are_those_of_the_values_it_derives`
  shows that the guard reads the changes of processing
- [X] T028 [P] Write `backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py`:
  read `process_pre_validation`, `process_validate` and `process_post_validation` of
  `backend/infrahub/core/schema/schema_branch.py` with `ast`, and fail for a called step whose
  return type is not `list[SchemaDerivation]` and whose name is not in the list of steps that
  derive nothing, a constant of the test (R13).
  As built: a step is a call of a method of the schema, or a call that receives the schema
  (`validator.check` and `DisplayLabelValidator().check` in `process_validate`, which the list
  names as written). `STEPS_THAT_DERIVE_NOTHING` lists 32 steps; `process_dropdowns` is not one of
  them, because it returns records (R4). A second test fails for a listed step that no phase calls
  or that returns records. A third test fails for a call to a step that returns records whose
  result the phase neither assigns to `derivations` nor passes to `derivations.extend`

**Checkpoint**: every migration and every validation of every matrix scenario has a cause, the two
guards pass, and the schema unit tests
(`backend/tests/unit/core/schema` and `backend/tests/unit/core/schema_change`) pass with their
expected schemas unchanged.

---

## Phase 3: User Story 1 - View the migrations that each operation of a schema change caused (Priority: P1)

**Goal**: a user who reviews a schema change reads, under each operation, the migrations it
caused, each with `STATED` or `DERIVED`.

**Independent Test**: load a file that sets `unique: true` on an attribute, query
`InfrahubSchemaChange`, and read the two migrations of the operation, one `STATED` and one
`DERIVED`. No refusal text is involved.

### The stored links

- [X] T029 [P] [US1] In `backend/tests/helpers/schema_change.py`, add a count of the edges of the
  type `SCHEMA_OPERATION_CAUSED_MIGRATION`, and make `read_branch_schema_change_records` return
  the links of each operation.
  As built: `count_schema_operation_migration_links(db=...)` counts the edges on every branch;
  `StoredSchemaChangeRecord.links` holds each link of an operation as the `uuid` of the migration
  record and the cause, sorted, and is empty for the other records. `attribute_migration` takes
  `causes`
- [X] T030 [US1] Add `SCHEMA_OPERATION_CAUSED_MIGRATION` to
  `backend/infrahub/core/schema_change/enums.py::SchemaChangeEdgeType` and its name to
  `backend/infrahub/core/schema_change/cypher_names.py::CYPHER_NAMES`. The edge has one property,
  `cause`, with the values `stated` and `derived`, and no `branch` property
  ([data-model.md](data-model.md)).
  As built: the key in `CYPHER_NAMES` is `caused_migration`.
  `test_edges_between_records_have_no_branch_property_and_no_record_is_linked_to_the_root` seeds
  one link for each schema change and asserts that the property names of the edge are `cause` only
- [X] T031 [US1] Write the failing component tests of the stored links in
  `backend/tests/component/core/schema_change/test_repository.py`: `create_migration_records`
  writes one edge for each cause with its `cause` property; one migration with two causes gets two
  edges; a cause whose operation position is not stored leaves the migration record without that
  link; a migration with no cause gets its record and no edge.
  As built: `test_create_migration_records_links_each_record_to_the_stored_operations_that_caused_it`,
  four cases in the class `TestCreateMigrationRecordsLinks`. Its class-scoped fixture
  `earlier_schema_change` first stores a schema change with 8 operations on the same branch, so a
  cause matched outside the schema change of the application would find an operation. Each case
  stores one schema change of its own, and the count of all links in the database is compared
  before and after the case creates its records
- [X] T032 [US1] In `backend/infrahub/core/schema_change/record_serializer.py`, turn the causes of
  a migration into the parameter that the create query reads, beside the properties of the
  record, and turn the properties of a stored link back into a `SchemaOperationMigrationLink`.
  As built: `migration_to_create_parameter(record=..., causes=...)` returns the `TypedDict`
  `MigrationCreateParameter` (`properties`, `causes`, each cause an `operation_position` and a
  `cause`); `migration_link_from_properties(link_properties=..., migration_properties=...)` reads
  `cause` from the edge. `SchemaOperationMigrationLink` is defined in
  `backend/infrahub/core/schema_change/models.py`, beside `SchemaChangeMigration`, where
  [data-model.md](data-model.md) places it, so T037 does not add it. Unit tests of the link in
  `backend/tests/unit/core/schema_change/test_record_serializer.py`
- [X] T033 [US1] In `backend/infrahub/core/schema_change/repository.py`, make
  `SchemaChangeMigrationCreateQuery` and `SchemaChangeRepository.create_migration_records` create
  the edges in the statement that creates the records, under the four conditions of R8: the edges
  are created inside the existing subquery that returns nothing; the record is created before its
  causes are unwound; the causes are passed beside the properties; the operations of the schema
  change are matched once for the statement. Make T031 pass.
  As built: the statement matches the application by `uuid`, collects the operations of its schema
  change with one `OPTIONAL MATCH` into a list, and inside the subquery creates each record
  (`SET record = migration.properties`), then unwinds `migration.causes` and the operations of the
  list at the position of the cause. `EXPLAIN` on Neo4j 2026.10 starts with a `NodeIndexSeek` on
  `SchemaChangeApplication(uuid)` and expands the operations once, outside the subquery; no index is
  needed. The query argument is renamed from `migration_properties` to `migrations`
- [X] T034 [US1] In `backend/tests/component/core/schema_change/test_delete_by_branch.py`, assert
  with the count of T029 that the deletion of a branch leaves no edge of the new type.
  As built: each seeded schema change has 3 links (45 before the deletion, 12 after). The deletion
  query does not change: `DETACH DELETE` of the migration records removes the edges
- [X] T035 [US1] In `backend/infrahub/core/schema_change/application_runner.py`, make
  `SchemaChangeApplicationRunner.run` log one warning for each migration of the candidate whose
  `causes` is empty, with the branch, the migration name and the schema path, after
  `SchemaChangeRecorder.start` (R12). Test it in
  `backend/tests/unit/core/schema_change/test_application_runner.py`, including that a candidate
  with no operation logs none.
  As built: the event is `A migration of the schema change has no recorded cause`, with the fields
  `branch`, `schema_change_id` (the ID of the stored schema change, which `start` returns),
  `migration_name` and `schema_path` (`SchemaPath.get_path()`, which leaves out the property of a
  node path). A third test, with `FailingStartApplicationRecorder` of `helpers.py`,
  shows that a `start` that raises logs no such warning. [call-chains.md](call-chains.md), diagram
  3, now shows the warning after `start`

### Reading the links

- [X] T036 [US1] Write the failing component tests of the page in
  `backend/tests/component/core/schema_change/test_history_reader.py`: the count and the links of
  an operation, ordered by the `at` of the application, the `uuid` of the application, then the
  position of the migration; a second page with an offset; one migration under two operations
  with a different cause under each; an operation with no link; the operations of two schema
  changes in one call.
  As built: the seeded migrations of main get causes, and the class fixture
  `applications_linked_to_the_first_operation` adds three applications to the last schema change
  of main, two with the same `at`, with IDs that sort in neither the order of `at` nor the order
  of creation (`seed_application` of `backend/tests/helpers/schema_change.py` takes `uuid`). With
  `application.at` or `application.uuid` removed from the `ORDER BY`, two of the three page cases
  fail. A key whose operation is not stored gets no page
- [X] T037 [US1] In `backend/infrahub/core/schema_change/history_reader.py`, add
  `SchemaOperationKey` and `SchemaOperationMigrationPage` (`SchemaOperationMigrationLink` is in
  `backend/infrahub/core/schema_change/models.py` since T032, and
  `SchemaChangeRecordSerializer.migration_link_from_properties` builds it)
  ([data-model.md](data-model.md)), the query `SchemaOperationMigrationPageQuery`, which starts
  from `SchemaChange.uuid` and takes one list of positions for each schema change, and
  `SchemaChangeHistoryReader.list_operation_migrations` (R9). Make T036 pass.
  As built: `list_operation_migrations(*, operations, limit, offset)` returns a page for each key
  whose operation is stored, an operation with no link included (count 0). The query is built in
  `__init__` (`UNWIND $operations`, a `uuid` seek on `SchemaChange`, the operations at the
  positions given, a `CALL` subquery that counts the links whose migration record hangs from an
  application, and a second `CALL` subquery that matches the same pattern, orders, skips, limits
  and collects the edge and record properties). The count reads the pattern of the page, so the
  two cannot disagree when a migration record is stored somewhere else (R9);
  `test_a_migration_record_that_hangs_from_no_application_is_neither_listed_nor_counted` in
  `test_history_reader.py` detaches a record from its application. `EXPLAIN` on Neo4j
  2026.10, run when the count was a `COUNT { }` of every edge of the operation, started with a
  `NodeIndexSeek` on `SchemaChange(uuid)` under the `Unwind`, read the count with `getDegree` and
  had no label scan. No `EXPLAIN` of the current count is recorded
- [X] T038 [US1] Write the failing component tests of the GraphQL field in
  `backend/tests/component/graphql/queries/test_schema_change.py`, against
  [contracts/graphql-operation-migrations.md](contracts/graphql-operation-migrations.md): the
  shape with `cause` on the edge, the default limit, a limit below 1 and above 500 and an offset
  below 0, a request that selects only `count`, an operation that caused no migration, and one
  query to the database for all the operations of a history page.
  As built: each schema change of the branch of the fixture holds 51 migration records caused by
  its only operation, for the default limit. The query count is 1 for the 9 operations of the
  page, with `edges` or with `count` only; it is 9 when the loader does not batch
- [X] T039 [US1] In `backend/infrahub/graphql/loaders/schema_change.py`, add the loader of the
  migrations of an operation, keyed by `SchemaOperationKey`, and
  `SchemaChangeLoaders.operation_migrations(limit, offset)`
- [X] T040 [US1] In `backend/infrahub/graphql/resolvers/schema_change.py`, give the value of an
  operation node the ID of its schema change and the loaders, and add the resolver of
  `migrations`. In `backend/infrahub/graphql/types/schema_change.py`, add the enum
  `SchemaChangeMigrationCause`, the types `InfrahubSchemaChangeOperationMigrations` and
  `InfrahubSchemaChangeOperationMigrationEdge`, and the field `migrations(limit, offset)` on
  `InfrahubSchemaChangeOperation`, with the limits `SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT` and
  `SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT`. Keep each description on one line. Make T038 pass.
  As built: the value of an operation node is the frozen dataclass
  `SchemaChangeOperationNodeValue`. The enum is `Enum.from_enum(SchemaOperationCause,
  name="SchemaChangeMigrationCause")` with a description callable for the value descriptions of
  the contract. `InfrahubSchemaChangeMigration` moved above `InfrahubSchemaChangeOperation` in the
  module, so the new edge type can name it; the export sorts the types, so `schema.graphql` does
  not change for the move. The limits reuse the two existing constants of
  `core/schema_change/constants.py` (50 and 500)
- [X] T041 [US1] Regenerate `schema/schema.graphql` (`uv run invoke schema.generate-graphqlschema`)
  and `frontend/app/src/shared/api/graphql/generated/` (`cd frontend/app && pnpm codegen` for
  `types.ts`, and `pnpm codegen:graphql` for `graphql-env.d.ts` and `graphql-cache.d.ts`, which
  the CI job `frontend-validate-graphql-types` checks).
  As built: `schema.graphql` gains the field, the two types and the enum only; `types.ts` the
  matching types; `graphql-env.d.ts` the introspection of the same; `graphql-cache.d.ts` changes
  only its hashes, as for any schema change. Biome ignores the generated files

### The load, end to end

- [X] T042 [US1] In `backend/tests/functional/schema_change/test_schema_change_history.py`, add
  acceptance scenario 1 of User Story 1: after a load that sets `unique: true` on an attribute,
  the operation lists `attribute.unique.update` as `STATED` and
  `node.uniqueness_constraints.update` as `DERIVED`, read through the GraphQL query.
  As built: `test_step18_operation_that_makes_an_attribute_unique_lists_its_stated_and_derived_migrations`,
  after the last load on the branch and before its deletion, which becomes step 19 (its list of
  statuses gains the sixth schema change); the query of main becomes step 20. The step first gives
  each `TestingCard` its own `serial`, then loads `unique: true` on `serial` (fixture
  `schema_card_unique_serial` of `shared.py`). The query returns one operation (`element_property`
  on `unique`) with 2 migrations: `attribute.unique.update` on `schema/TestingCard/serial/unique`
  as `STATED`, then `node.uniqueness_constraints.update` on `schema/TestingCard/uniqueness_constraints`
  as `DERIVED`, the same 2 as the migrations of the application, in the same order. No difference
  from the specification
- [X] T043 [P] [US1] In `backend/tests/component/cli/test_core_schema_update.py`, assert the links
  of a core schema update that runs a migration (R16).
  As built: in `test_step05_update_stores_the_next_applied_schema_change_of_main_without_taking_a_lock`,
  the operation on `branch` of `BuiltinTag` has no link, and the `element_add` of `description` links
  to the `node.attribute.add` record as `stated`
- [X] T044 [P] [US1] In `backend/tests/integration_docker/test_schema_migration.py`, add the
  `migrations` of an operation to the query that the test already runs after its load, and assert
  the migrations and the cause of each. This is the test where the causes travel in the payload of
  the migration flow to a task worker (R13).
  As built: in `test_schema_load_and_delete`, the `node_remove` of `NetworkInterface` lists
  `node.remove` as `STATED`, and the two `node_add` operations of the first load list no migration
  (count 0). Run locally against the image `opsmill/infrahub:local-ifc3614-t044`, built from
  `6f1d2ac78c`

**Checkpoint**: User Story 1 works on its own. A load stores the links, the query returns them,
and the deletion of a branch removes them.

---

## Phase 4: User Story 2 - Find which change of a schema file caused a failed validation (Priority: P2)

**Goal**: the refusal of a schema load and of a schema check starts each failed validation with
one line that names the operations that caused it.

**Independent Test**: with two nodes that share a value, check then load a file that sets
`unique: true` on the attribute, and read the two lines of the refusal. No stored record is
involved.

- [X] T045 [US2] Write the failing unit tests of the refusal text in
  `backend/tests/unit/core/schema_change/test_validation_refusal.py`, against
  [contracts/refusal-text.md](contracts/refusal-text.md): the line with one cause, with several
  causes, with a derived cause, with no cause; the phrase of each of the seven operation types,
  for an attribute and for a relationship; the target for a kind and for a field; two failed
  validations as two blocks, in the order of the contract; a response with no violation gives no
  block; a load that renames an attribute and changes another property of it names the attribute
  by its name after the load in the target and in the cause.
  As built: 25 tests in four parametrized groups and two single tests. Against a stub `render` that
  returned `None`, 23 failed and the 2 cases that expect no refusal passed. The cases include the
  target of a kind whose path names no field, a response matched by its name and its path among
  validations that share one of the two, and a response that matches no validation of the
  candidate, which gets "No cause is recorded for this validation." and logs the warning
  `A failed validation matches no validation of the schema candidate`
  (`test_a_failed_response_that_matches_no_validation_has_no_cause_and_logs_a_warning`).
  `test_the_causes_name_each_kind_and_element_by_its_name_after_the_load` pins the names after the
  load, the two names of a rename and the name of a removed element (R11, decision of the owner on
  note 14)
- [X] T046 [US2] Implement `ValidationRefusalRenderer` in
  `backend/infrahub/core/schema_change/validation_refusal.py`, with the single method
  `render(*, responses, constraints, operations)`. It finds the validation of a response by its
  name and its schema path, and reads no database. Make T045 pass.
  As built: `render` returns the text, or `None` when no response holds a violation, so that T048
  raises only for a text. A response matches the validation with the same name, path type, kind,
  field name and property name; the schema ID of the path is not compared. The target is the kind
  when the path type is `node`, whatever the field name of the path holds, because the path of a
  property of a kind holds the property name as its field name
  (`schema/MatrixDevice/uniqueness_constraints`). The blocks are sorted by the kind, the field
  name, the property name and the validation name as the path holds them, an absent field or
  property name sorting first; with the property name of a kind in the field name, the first
  example of the contract comes out in its order (`serial` before `uniqueness_constraints`). The
  causes are named in the order that the validation holds them, which the linker sets to the order
  of the operations. The kind and the element of a phrase are named by
  `operation_names_after_load` of `backend/infrahub/core/schema_change/operation_names.py`, which
  the linker also uses. A `node_type` or a `section` that the operation lacks raises `ValueError`;
  the model validator of `SchemaOperation` already refuses such an operation
- [X] T047 [US2] In `backend/tests/unit/core/schema_change/test_cause_matrix.py`, for every
  validation of every pair, render the line of the refusal and assert that it names an operation
  of the load (SC-002, first part). For the case of the `regex` that an attribute states outside
  `parameters`, assert the phrase of the line, and report to the owner which property name the
  user reads ([critiques/critique-20261201-0601.md](critiques/critique-20261201-0601.md), P1b).
  As built: `test_the_refusal_line_of_every_validation_of_a_schema_change_names_an_operation_of_the_load`
  reads the candidate of `matrix_run` and renders each validation with one failing node. A line
  names its operations when the part after "failed." starts with "Cause: " or "Causes: " and holds
  one phrase for each cause of the validation, in order, with the derived label only on a derived
  cause. A phrase must name the kind and the element by their names after the load, which the check
  finds through the IDs of the branch schema and the candidate schema, not through the operations,
  and a rename must also name the name before. 381 validations in the 277 pairs; every line names
  its operations. The test
  fails when the renderer names the operation at position 0 for every cause (the 3
  `attribute_name` pairs of the subset run) and when it writes no cause (every pair of the subset).
  It adds 0.8 s to the module with `-n 0` (155.0 s and 567 tests before, 155.8 s and 845 tests
  with the 278 new ones); the 277 rendering tests take under 0.01 s together, and the test of the
  `regex` 0.46 s for its own candidate.
  `test_the_refusal_line_of_a_regex_stated_outside_parameters_names_the_change_of_parameters_regex`
  builds the `attribute_regex` case in the context of a node. The load has two operations,
  `element_property` on `parameters.regex` (position 0) and on `regex` (position 1), and the one
  validation, `attribute.parameters.regex.update`, has position 0 as its only cause. The user
  reads: `attribute.parameters.regex.update on MatrixDevice.legacy_code failed. Cause: the change
  of 'parameters.regex' on the attribute 'legacy_code' of MatrixDevice.` The property name is
  `parameters.regex`, which the file did not state. The six contexts give the same form (the
  generic context on `MatrixEquipment`), and the legacy `min_length`, read in three contexts, gives
  `parameters.min_length` in the same way. Reported to the owner; the contract is not changed
- [X] T048 [US2] In `backend/infrahub/api/schema.py`, make `_validate_migrations` take the
  operations and build its error text with the renderer, and make `load_schema` and
  `check_schema` pass the operations of the candidate. The status code and the fields of both
  responses stay as they are.
  As built: `_validate_migrations` became `SchemaMigrationValidator.validate(*, branch, candidate,
  context)`, a component built with the workflow adapter and a `ValidationRefusalRenderer`. It
  passes the responses, the validations and `candidate.operations` to `render`, and raises
  `SchemaNotValidError` with the text when `render` returns one. `load_schema` and `check_schema`
  build the validator with `ValidationRefusalRenderer()`. A grep of the repository for
  assertions on the text found a fifth file,
  `backend/tests/integration/schema_lifecycle/test_number_pool_scope_schema.py`, with seven
  tests that compare the text exactly; they are updated with T048 and listed in
  [contracts/refusal-text.md](contracts/refusal-text.md). Eleven tests of
  `backend/tests/integration/schema_lifecycle/` assert a substring and pass unchanged. Nothing in
  `python_sdk/`, `tests/e2e/` or `frontend/app/` asserts the text
- [X] T049 [US2] In `backend/tests/component/api/test_40_schema.py`, add one test: two nodes share
  a value, the test checks a file that sets `unique: true` on the attribute, then loads it, and
  asserts the full refusal text of both requests, with one line for `attribute.unique.update`
  (stated) and one for `node.uniqueness_constraints.update` (derived) (SC-002, second part).
  Update the expected text of `test_schema_load_endpoint_constraints_not_valid` and
  `test_schema_load_absent_choice_rejected_while_in_use`.
  As built: `test_schema_check_refusal_names_the_change_that_caused_each_failed_validation`, on
  `TestPerson.height`, which John and Jane share (180). It sends the check request only: the load
  of such a file is asserted by
  `test_step05_load_refused_for_a_constraint_the_nodes_fail_stores_nothing` of the functional test
  (T050), with the same two lines. It also asserts that `height` is not unique and the stored
  schema hash is unchanged after the refused check. It failed on the old text before T048. The regex of
  `test_schema_load_endpoint_constraints_not_valid` is stated outside `parameters`, so its line is
  `attribute.parameters.regex.update on TestPerson.name failed. Cause: the change of
  'parameters.regex' on the attribute 'name' of TestPerson.`
- [X] T050 [US2] In `backend/tests/functional/schema_change/test_schema_change_history.py`, update
  the expected text of
  `test_step05_load_refused_for_a_constraint_the_nodes_fail_stores_nothing`.
  As built: the `attribute.unique.update` block now comes before the
  `node.uniqueness_constraints.update` block, because the blocks are ordered by field name
- [X] T051 [P] [US2] In
  `backend/tests/integration/schema_lifecycle/test_schema_validator_stored_data.py`, update
  `test_schema_load_on_main_is_refused_for_each_constraint`, which splits the text on a comma and
  a line break. The tests of a merge and of a rebase in the same file do not change.
  As built: the test compares the full text, 9 blocks of one message each; the `peer` of the
  `children` and the `parent` relationships have a derived cause from `children` and `parent` of
  the node
- [X] T052 [P] [US2] In
  `backend/tests/integration/schema_lifecycle/test_migration_attribute_kind.py`, update
  `test_step_02_illegal_kind_updates` and `test_step_04_text_area_to_text_update`, which split the
  text on a line break and count the lines.
  As built: step 4 compares the two lines of its one block. Step 2 asserts 10 lines, the two
  validation lines exactly, and the four messages of each block as a sorted list, because the
  query of the kind validator does not order its nodes
- [X] T053 [P] [US2] With the `opsmill-product:writing-infrahub-docs` skill, add a short section
  to `docs/docs/schema/create-and-load.mdx`, after `infrahubctl schema check`: one refusal, and
  what the line that names the cause means, including "No cause is recorded for this validation".
  Run `uv run invoke docs.lint`.
  As built: `### Find the change that caused a failed validation` under `## Check a schema`. The
  example is the refusal that the check endpoint returned, in a scratch component test that was not
  kept, for two `InfraDevice` nodes that share the serial `SN1001` and a file that sets
  `unique: true` on `serial`. The section also covers a rename (the new name after `on` and in the
  cause, and the current and the new name in the cause of the rename itself), the legacy `regex`,
  `min_length` and `max_length` (read as `parameters.*`), and states that a merge, a rebase and a
  Proposed Change report the messages without the line. The subject and
  verb walks are in `docs-refusal-section.checks.md` of this directory. Markdownlint and Vale pass
  on the page; `uv run invoke docs.lint` reports one Vale error, in
  `docs/docs/release-notes/infrahub/release-1_12_0.mdx` (`SDK's`), which this work does not touch

**Checkpoint**: User Story 2 works on its own. A check and a load name the cause of each failed
validation.

---

## Phase 5: Polish & cross-cutting concerns

- [X] T054 [P] Update `dev/knowledge/backend/schema-changes.md`: the new edge and why it has no
  `branch` property, how the causes are calculated (stated, derived, the translation of names),
  the derivation records that schema processing returns, the refusal renderer, the query and the
  loader that read the links, and what each way of changing the schema stores (R16). Load
  `dev/guidelines/documentation.md` first.
  As built: `schema-changes.md` had 430 lines, above the 200 to 400 of a knowledge document, and
  `documentation.md` says a file over its range is split, not extended. The causes, the derivation
  records and their rule, the linker, the tests that catch a missing record, the refusal renderer,
  where the causes travel and the table of R16 are in the new document
  `dev/knowledge/backend/schema-change-causes.md` (208 lines). `schema-changes.md` (453 lines)
  gains the edge in the records and why it needs no `branch`, the edges in the create query, the
  page query and `SchemaOperationKey` in the reader, the index use, the warning after `start`, the
  deletion, the fourth nested field with its loader, and a link to the new document. Commit
  `90a6a30f4f`
- [X] T055 [P] Add one question under "Database & Schema" in
  `dev/guidelines/backend/checklist.md` for a change that adds or changes a step of schema
  processing, with the rule of
  [contracts/derivation-records.md](contracts/derivation-records.md): the step returns a record,
  a matrix case covers the property it reads, and the step is declared in the guard of T028. In
  `backend/AGENTS.md`, add "before adding or changing a step of schema processing" to the entry of
  `schema-changes.md`.
  As built: the checklist question links to the rule in `schema-change-causes.md`;
  `schema-changes.md` links there in its first paragraph. Commit `90a6a30f4f`
- [X] T056 [P] With the `creating-changelog-entries` skill, create two fragments in `changelog/`:
  one for the `migrations` field of an operation in the `InfrahubSchemaChange` query, one for the
  refusal text of a schema load and of a schema check.
  As built: one fragment, `changelog/+schema-load-refusal-cause.changed.md` (commit `e8ba72db5d`).
  The field gets none: commit `f476721143` dropped the fragment of the schema change history until
  the epic is complete, the query is in no release, and the skill gives an unreleased feature no
  fragment. The text for later is in `pr-notes.md`, "Changelog". The owner confirmed after the
  code review of 2026-12-02: the query will be public in the next release, but gets no fragment now,
  because it will probably change before that release (R10)
- [X] T057 Run the three benchmarks of R14 on the last commit, on the machine of T001, and add
  the three results beside those of T001 in
  `dev/specs/ifc-3614-migration-operation-link/pr-notes.md`. Add to the same file, for the pull
  request description: the two "Ask First" items (the new edge type; the enum and the two types
  beside the approved GraphQL field), the points of R15 for the owner of IFC-3623, and the case
  that the guards of SC-003 do not detect.
  As built: run on `ec36b57c07`, the last commit after the second rebase, at 2026-12-02T03:18:28Z;
  the means change by -0.86 %, -0.15 % and +0.36 %. `pr-notes.md` also lists six cases that the guards do not detect, checked against the
  two test modules, and the existing bugs that the matrix found with their strict expected-failure
  tests
- [X] T058 Run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`, and
  the scenarios of [quickstart.md](quickstart.md) in its order, the Docker-backed suites one at a
  time. Grep the diff for every identifier, edge name and limit that the changelog fragments, the
  knowledge document and `pr-notes.md` state.
  As built (2026-12-02, on `e8ba72db5d`): format, lint and docs.validate pass with no change;
  `docs.lint` (with `docs/node_modules/.bin` on `PATH`) reports only the Vale error of
  `release-1_12_0.mdx` (`SDK's`), which the branch does not touch. Scenarios 1 to 7 pass, one suite
  at a time: 61, 40, 845 + 2, 25 + 3 + 6 + 12 + 12, 34 + 31, 20 passed, and 2 passed with the
  existing non-strict expected failure `test_update_schema` against the image
  `opsmill/infrahub:local-ifc3614-final` built from `e8ba72db5d`; the 8 strict expected failures of
  `test_applier_known_bugs.py` stay expected failures. Scenario 8 is T057. Scenario 9 ran on a
  development stack of the same image: the check gives the two lines of the contract (on
  `LabDevice.serial`), and after the load the operation lists `attribute.unique.update` as
  `STATED` and `node.uniqueness_constraints.update` as `DERIVED`. Every identifier, edge name and
  limit of the two knowledge documents, the fragment and `pr-notes.md` is in the code. The
  scratch edit of scenario 3 that shows the matrix fail was not repeated (T027 showed it)

---

## Dependencies & Execution Order

### Phase dependencies

- **Phase 1** has no dependency.
- **Phase 2** blocks both user stories. Inside it:
  - T002 and T003 have no dependency. T004 needs T003. T005 and T006 need T004.
  - T007 and T008 need T002 and T004.
  - T009 needs T002. T010 needs T009. T011 needs T008 and T010.
  - T012 needs T011. T013 follows T012.
  - T014 to T025 need T012 and run one after another, because they change one file.
  - T026 needs T014 to T025. T027 needs T026. T028 needs T025.
- **Phase 3** and **Phase 4** each need the checkpoint of Phase 2 and nothing of each other.
- **Phase 5** needs both stories.

### User story dependencies

- **User Story 1 (P1)**: T030 before T031 to T033. T033 before T034 and T042 to T044. T037 before
  T039. T039 before T040. T040 before T041 and T042.
- **User Story 2 (P2)**: T046 before T047 and T048. T048 before T049 to T053.
- **One shared file**: T042 and T050 both change
  `backend/tests/functional/schema_change/test_schema_change_history.py`, and T026, T027 and T047
  all change `backend/tests/unit/core/schema_change/test_cause_matrix.py`. When both stories are
  worked on at the same time, these tasks run one after another.

### Parallel opportunities

- T002, T003 and T006 (after T004 for T006).
- T028 with T026 and T027.
- T029, T043 and T044 inside User Story 1.
- T051, T052 and T053 inside User Story 2.
- T054, T055 and T056 in Phase 5.
- After the checkpoint of Phase 2, User Story 1 and User Story 2 by two developers.

## Parallel example: User Story 2

```text
After T048:
  T049  backend/tests/component/api/test_40_schema.py
  T051  backend/tests/integration/schema_lifecycle/test_schema_validator_stored_data.py
  T052  backend/tests/integration/schema_lifecycle/test_migration_attribute_kind.py
  T053  docs/docs/schema/create-and-load.mdx
The three test files need a database. Run their suites one at a time.
```

## Implementation strategy

1. **Measure first**: Phase 1, then Phase 2 up to T013. The first run of the matrix says which
   steps change. Stop at T013 when it shows something that needs the owner.
2. **The causes**: the rest of Phase 2. At its checkpoint, every item of every scenario has a
   cause, with nothing stored and no user-facing change yet.
3. **User Story 1**: the stored links and the query. It is the first increment a user can read.
4. **User Story 2**: the refusal text. It changes an error text that thirteen existing tests
   assert.
5. **Polish**: the documents, the changelog, the second benchmark run.

Each story can be delivered without the other. Both need Phase 2.
