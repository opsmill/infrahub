# Research: link each migration and failed validation of a schema load to the operation that caused it

**Date**: 2026-12-01 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Each entry gives a decision, its reason and the alternatives that were considered. An entry marked
"Decision of the owner" was decided by the owner of this work on 2026-12-01, unless it gives
another date. Every other entry is a decision of this plan. The decisions of the owner after the
code review of 2026-12-02 name the note of the review that they answer.

Terms used below:

- **Item**: a migration (`SchemaUpdateMigrationInfo`) or a constraint validation
  (`SchemaUpdateConstraintInfo`) of `core/models.py::SchemaUpdateValidationResult`.
- **Cause**: one operation that caused an item, with the value `stated` or `derived`.
- **Value reference**: the address of one value of the schema: a kind, a property of a kind, an
  attribute or a relationship, a property of an attribute or a relationship, or one entry of a
  list property.

## R1. The causes are calculated once, when the candidate schema is built

**Decision**: `core/schema_change/candidate.py::SchemaCandidateBuilder._validate` calculates the
causes of every item, after `SchemaBranch.validate_update` returned the items. A new component,
`SchemaCauseLinker`, does the calculation. The schema load, the schema check, the core schema
update and the dropdown and enum mutations all build their candidate through `_validate`, so all
of them get the causes.

**Reason**:

- `_validate` is the only place that holds the three inputs: the operations, the items of the
  diff, and the derivation records of the processing run that built the candidate schema.
- `core/models.py::SchemaUpdateValidationResult.add_validator_for_migration` gives a validation
  the name and the path of each migration that has a checker. One calculation by name and path
  therefore serves the migrations and the validations.
- `process_diff` is not changed. The diff stays the only source of what runs (spec, "Constraints
  for the plan").

**Alternatives considered**:

- Calculating the causes in the migration flow on the task worker. The flow has no operations and
  no derivation records.
- Determining the migrations from the operations. See R17.

## R2. A step of schema processing returns its derivation records (decision of the owner)

**Decision**: each step of `core/schema/schema_branch.py::SchemaBranch.process` that derives a
value returns a `list[SchemaDerivation]`. `process_pre_validation`, `process_validate` and
`process_post_validation` add up the lists of their steps, and `process` returns the list of the
three. `core/schema/node_inheritance_handler.py::NodeInheritanceHandler.inherit_from_interface`
returns its records the same way.

A `SchemaDerivation` is a frozen dataclass: one derived value reference and the tuple of the source
value references that the step read to calculate it ([data-model.md](data-model.md)).

**Reason**:

- The owner chose a return value over an object that is passed in and written to: "it's a better
  practice to return the results rather than have them written to an object passed into the
  method".
- A step stays testable on its own: a test calls the step and asserts the list it returns.
- Every existing caller of `process` ignores its return value, so no caller changes. The three
  phase methods are called only from `process`.

**What follows**:

- Every processing run builds the records, with no switch. A step returns a record only for a
  value that differs after the step from what it was before the step. A schema that is already
  processed changes almost nothing when it is processed again, so the list is short for a load.
  The first processing of the raw core schema appends every inherited attribute and relationship
  once, which gives a few thousand records. R14 measures the cost.
- Three places assign a value today without comparing it with the value before, so each needs the
  comparison added before it can return a record:
  - `sync_uniqueness_constraints_and_unique_attributes`, for an inherited attribute that a
    constraint names: it leaves inherited attributes out of the attributes it counts as unique, so
    it sets `unique` on that attribute in every run;
  - `core/schema/basenode_schema.py::BaseNodeSchema.apply_schema_path_updates`, which
    `cleanup_inherited_elements` and `FieldNameChanges.rewrite_paths` call and which rewrites whole
    lists;
  - the `_update_*_for_renamed_attributes` helpers of `NodeInheritanceHandler`.

  As built: the sync step compares since T018. A rewrite of path properties does not change the
  kind: `BaseNodeSchema.rewrite_schema_paths`, which replaces `apply_schema_path_updates`, and the
  rename helpers of `inherit_from_interface` (T019) return a `SchemaPathRewrite` that holds the
  value before and the value after of each path property they changed
  ([data-model.md](data-model.md)). `cleanup_inherited_elements` (T023) and
  `FieldNameChanges.rewrite_paths` (T024) call
  `rewrite_schema_paths`. Each caller writes the values after with `set_rewritten_paths` and passes
  the same result to `core/schema/path_rewrite_derivation.py::path_property_derivations`, so the
  records need no copy of the kind and no second run of the rewrite. The schema that each caller
  ends with is the same as before.

  `_reconcile_legacy_attr_params` also assigns without comparing. The first run of the matrix shows
  that it derives no value with an item, so it returns no record and needs no comparison (R4).
- One value is written twice in every run: `AttributeSchema.update_from_generic` copies `unique`
  from the generic, then the sync step sets it again on a node whose constraint names an inherited
  attribute that is not unique on the generic. Such a node gives one record in every run. The
  record links nothing, because a value that ends a run as it started gives no item.
- Only the steps of R4 return a list. The other steps keep returning `None`.
- A record that breaks its rules raises `SchemaDerivationError` (`exceptions.py`), not
  `ValueError`. Every processing run builds the records, and a schema load turns a `ValueError`
  into `SchemaNotValidError` or `SchemaOperationsRebuildError`, which read as a fault of the schema
  file. `SchemaDerivationError` says that the error is in Infrahub, not in the schema
  ([data-model.md](data-model.md)).

**Decision of the owner on note 17 of the code review of 2026-12-02, what a rewrite of path
properties returns**: a rewrite returns the properties it updates instead of changing the kind, and
the rewrite of the inheritance handler returns the same type.

- The review found that `apply_schema_path_updates` changed the kind and returned the paths of the
  uniqueness constraints only. Each caller copied the kind before the call, and the record builder
  paired the returned list with that copy by position.
- As built: see "What follows" above. The record builder reads the values before and after from one
  `SchemaPathRewrite` instead of two versions of the kind.

**Alternatives considered**:

- A `derivations` keyword argument on `process` and on each step, with a default that records
  nothing. The owner ranked it best of the first three options, then preferred the return value.
- An attribute on `SchemaBranch` set for one run. The schema would hold state that belongs to one
  run, and `duplicate()` would have to leave it out.
- A table, outside schema processing, of which value can derive from which. Rejected by the brief:
  it goes out of date without an error.
- A wrapper around each step that compares the schema before and after, with the sources declared
  for each step. The sources would be declared for a property, not for the value that the step
  read, so a cause could not be narrowed to one attribute.

## R3. A record names one entry of a list where the step knows it (decision of the owner)

**Decision**: a value reference can name one entry of a list property. Two list properties use it:
`uniqueness_constraints` (the entry is one constraint) and `inherit_from` (the entry is one
generic). Where a step cannot know the entry, the reference names the whole list.

**Reason**: the owner said "either is acceptable. 1 is better but not required if too hard to
determine", where 1 is the entry. The example that needs it:

1. A file sets `uniqueness_constraints` of a kind to `[[name]]` and `human_friendly_id` to
   `[serial]`.
2. Processing adds `[serial__value]` to the uniqueness constraints, because of the human-friendly
   ID, then sets `unique: true` on `serial`, because of that entry.
3. With the entry in the record, `attribute.unique.update` on `serial` has one cause, the
   `human_friendly_id` operation. With the list only, it also gets the `uniqueness_constraints`
   operation, whose value `[[name]]` is not the reason.

**The case that names the whole list**: `cleanup_inherited_elements` marks an inherited attribute
absent when no generic of the node holds it any more. The generic that the node stopped inheriting
from is no longer in `inherit_from`, so the step cannot name its entry.

**How an operation matches an entry**: an operation on a list property sets an entry when the
entry is in exactly one of the operation's `value` and `previous_value`. A missing value, as on a
kind that had no `uniqueness_constraints` or `inherit_from` before the load, counts as an empty
list. When either is otherwise not a list of entries, the operation sets every entry.

## R4. The steps expected to return records

**Decision**: the first task of the implementation runs the test matrix of FR-007 with no record
written, and lists the items without a cause. That list decides which steps return records. The
table below was written from reading `schema_branch.py`, then corrected with the first run of the
matrix on 2026-12-01 (`matrix-first-run.md`). The run after the first rebase,
onto `develop` `0cfac84c04`, gives the same items, item for item. The last column names
the matrix cases whose items without a cause the step derives in that run.

| Step | Derived value | Source values | First run |
| --- | --- | --- | --- |
| `process_default_values` | `optional` of an attribute | `default_value` of the attribute | `attribute_default_value` |
| `process_deprecations` | `optional` of an attribute or a relationship | `deprecation` of it | `attribute_deprecation`, `relationship_deprecation` |
| `process_cardinality_counts` | `min_count`, `max_count` of a relationship | `cardinality`, `optional` of the relationship | `relationship_optional` (`min_count`, when `optional` goes from `true` to `false`) |
| `_derive_human_friendly_id` | `human_friendly_id` of a kind | `unique` of the first unique attribute, or one entry of `uniqueness_constraints` | `attribute_unique` on a kind without a human-friendly ID, as the first link of a chain |
| `_propagate_human_friendly_id_to_constraints` | one entry of `uniqueness_constraints` | `human_friendly_id` of the kind | `kind_human_friendly_id`; `attribute_unique` on a kind without a human-friendly ID |
| `sync_uniqueness_constraints_and_unique_attributes` | `unique` of an attribute; one entry of `uniqueness_constraints` | one entry of `uniqueness_constraints`; `unique` of the attribute | `attribute_unique`, `kind_uniqueness_constraints`, `kind_human_friendly_id` |
| `process_inheritance` and `inherit_from_interface` | an attribute or a relationship added to a node; a property copied from a generic; `hierarchy` (set by `process_inheritance`); a path property rewritten after a rename on the generic | the attribute, the relationship or the property of the generic (`hierarchical` for `hierarchy`, `name` of the renamed attribute for a rewritten path property), and the entry of `inherit_from` | `node_inherit_from`; `attribute_added`, `relationship_added`, `generic_hierarchical` and `attribute_name` on a generic. A property copied from a generic is not shown |
| `process_hierarchy` | one entry of `inherit_from`; `parent`; `children` | `hierarchy` of the node | `node_hierarchy`, `generic_hierarchical` |
| `manage_object_template_schemas` and `manage_object_template_relationships` | the `object_template` relationship of a node, added by `manage_object_template_relationships` and removed by `manage_object_template_schemas`; its `peer` | `generate_template` of the node; for a removal, each reason that applies: `generate_template`, `namespace` in a restricted namespace, or the kind itself when it is removed; `name` and `namespace` of the node for `peer` | `node_generate_template`; `kind_name` and `kind_namespace` on a node with a template |
| `add_hierarchy_generic` and `add_hierarchy_node` | the `parent` and `children` relationships, and their `peer` | `hierarchical` of the generic; `parent`, `children`, `hierarchy` of the node | `generic_hierarchical`, `node_hierarchy`; in the hierarchy context, `node_parent`, `node_children`, and `kind_name`, `kind_namespace`, `kind_removed` (the `peer` of `children` of another node of the hierarchy) |
| `cleanup_inherited_elements` | a path property with the name of a removed inherited attribute or relationship taken out | each removed attribute or relationship that the value before named, on each generic of the node, and `inherit_from` as a whole list | Reached, no item: `process_human_friendly_id` calculates the path properties again in `process_post_validation`. Since the generic of `generic_with_inheriting_node` holds `[serial__value, role__value]` in its base schema, `attribute_removed` in that context derives `node.uniqueness_constraints.update` on `MatrixDevice` |
| `core/schema_change/field_name_changes.py::FieldNameChanges.rewrite_paths`, called by `core/schema_change/applier.py::SchemaChangeApplier.apply` (the rewrite of path properties after the operations, before processing) | a path property rewritten to the names after the load; one entry of `uniqueness_constraints` | `name` of each renamed attribute or relationship that the value before named, and each removed attribute or relationship that it named | `attribute_name`, `attribute_named_by_path_properties_removed` |

As built for the rows from `process_inheritance` to `cleanup_inherited_elements` (T019 to T023):

- A step that rewrites `uniqueness_constraints` (the rename helpers of `inherit_from_interface`,
  `cleanup_inherited_elements`) returns one record for each constraint that is in only one of the
  two lists, before and after the step, the same rule as for the entries that an operation sets
  (R3). When the list changes and keeps the same constraints, such as a removed duplicate, the
  record names the whole list. `core/schema/path_rewrite_derivation.py::path_property_derivations`
  builds these records from the `SchemaPathRewrite` that the rewrite returns, which holds each
  constraint after with the constraints before that the rewrite made it from. A record
  takes the sources of the paths of the constraints it comes from: its own paths when only the list
  before holds it, the paths of each constraint before that the rewrite turned into it when only the
  list after holds it, and every path before for the whole list.
- `path_property_derivations(*, rewrite, sources)` reads, for each path property that the rewrite
  changed, the value before and the value after from the `SchemaPathRewrite`. Each record takes the
  sources of the paths of its own property, or of its own constraints. The rename helpers of
  `inherit_from_interface`, `cleanup_inherited_elements` and the rewrite of the applier (T024) use
  it.
- `inherit_from_interface` returns a record for each of the eight properties that it copies to a
  node that has none, not only the two that another step reads (`uniqueness_constraints`,
  `human_friendly_id`). A record of a property with no item links nothing. A copied
  `uniqueness_constraints` gives one record for each constraint of the generic, whose source is the
  same constraint of the generic.
- A path property rewritten after a rename on the generic takes as its sources `name` of each
  renamed attribute that the value before named, then the entry of `inherit_from`. The sources of a
  uniqueness constraint are read from the paths of the constraint before that it comes from.
- `cleanup_inherited_elements` gives each record, as sources, each removed element that the value
  before named, on each generic of `inherit_from`, then `inherit_from` whole. It names the element
  on a generic that no longer holds it, because the applier deletes a removed element from its
  generic before processing.
- A setting that `manage_object_template_relationships` resets to a constant on an existing
  relationship gives no record. Only `peer` does.
- Each of these steps gives the records of the table, and the matrix needs no record that the table
  misses. After T019 to T023, the matrix gives 277 pairs run, 267 pass, 10 fail; the 10 items without
  a cause are those of the rewrite of the applier (T024)
  (`matrix-first-run.md`, "Run after T019 to T023").

As built for the row of the rewrite of the applier (T024):

- `FieldNameChanges.rewrite_paths` returns one record for each path property that differs after
  the rewrite, and one for each uniqueness constraint that is in only one of the two lists, through
  `path_property_derivations`.
- The sources of a record are read from the value of its property before the rewrite:
  - `name` of each renamed attribute or relationship that the value named, with the name after the
    load, which the `element_property` operation on `name` sets;
  - then each removed attribute or relationship that the value named, as a reference to the
    element with the name before the load, which the `element_remove` operation holds (R6). The
    linker matches the element reference to that operation.
  - For a uniqueness constraint, the sources are read from the paths of the constraints before that
    it comes from, the same rule as for the rename helpers of `inherit_from_interface`.
- When a changed value names no renamed or removed element, the sources are every renamed and
  removed element of the kind (`core/schema/path_rewrite_derivation.py::changed_fields_named_by`,
  which `cleanup_inherited_elements` also uses). Only the removal of a duplicate uniqueness
  constraint gives such a change: `rewrite_schema_paths` drops a duplicate whenever it rewrites the
  list.
- `FieldNameChanges.remove` and `FieldNameChanges.rename` take the element and the section that the
  applier reads from the operation, so that the reference says whether it is an attribute or a
  relationship.
- `SchemaChangeApplier.apply` returns the records of every kind whose path properties it rewrote,
  under the kind after the load, in `rewrite_derivations` of its `AppliedSchema`, and the records of
  the processing run in `processing_derivations`. The property `derivations` returns the first list,
  then the second.
- After T024, the matrix gives 277 pairs run, 277 pass (`matrix-first-run.md`,
  "Run after T024").
- The base schema of the context `generic_with_inheriting_node` holds the uniqueness constraint
  `[serial__value, role__value]` on the generic, which no schema file of the context states
  (`MatrixContext.base_change`). With the sources filtered by the elements that each generic holds,
  `attribute_removed` in that context left `node.uniqueness_constraints.update` on `MatrixDevice`
  with no cause; it passes since the sources name each generic.

As built for T025: no step is left. The matrix lists no item whose step T014 to T024 do not cover,
and every pair passes after T024, so no step of the table above or outside it needs another record.

What the first run measured:

- **11 of the 12 rows take part in deriving an item without a cause.** No step outside the table
  derives one. `cleanup_inherited_elements` is reached by four pairs and gives no item:
  the inherited element it marks absent is a changed inherited field, which `_process_attrs_rels`
  skips, and the path properties it rewrites end the run as they started. The row stays, because
  a uniqueness constraint that the human-friendly ID does not calculate again would keep the
  rewrite (read, not run).
- **`_reconcile_legacy_attribute_parameters` left the table** for the list below.
- **The first run also shows findings that need a decision of the owner**, listed in
  `matrix-first-run.md`, "Findings that need a decision of the owner (T013)".
  The decisions on findings 1, 2 and 3 follow.

**Decision of the owner on finding 1, a node that joins a hierarchy inherits the attributes of the
hierarchy generic one processing run late**: an existing bug, not changed in this work. On
2026-12-02 the owner also decided to keep it by a strict expected-failure test (the last point below).

- `SchemaBranch.process_pre_validation` runs `process_inheritance` before `process_hierarchy`.
  When a file sets `hierarchy` on a node and does not list the hierarchy generic in
  `inherit_from`, `process_hierarchy` adds the generic to `inherit_from` after the inheritance step
  has run. The node gets the attributes of the generic in the next processing run only, so the load
  lists no `node.attribute.add` for them. In the matrix: `node_hierarchy` in five contexts, with
  `area_code` of `MatrixArea`.
- A load reaches the bug on `develop` since `7b5d008ef7`. On `0cfac84c04`, a load that set
  `hierarchy` on an existing node was refused with
  `Validator 'node.hierarchy.update' is not available yet`. PR
  [#11723](https://github.com/opsmill/infrahub/pull/11723), merged into `stable` as `f74de2d1d2` and
  into `develop` with the merge of `stable` in PR
  [#11821](https://github.com/opsmill/infrahub/pull/11821) (`7b5d008ef7`), maps
  `node.hierarchy.update` to `NodeHierarchyChecker`. Checked by running on the
  branch rebased onto `7b5d008ef7`: the candidate of `node_hierarchy` holds no validation error in
  any of its five contexts. Read, not run: for `node.hierarchy.update` on a node,
  `NodeHierarchyChecker` refuses only a node that states its own `parent`, `children`, `ancestors` or
  `descendants`, or a stored parent or child of a kind that the hierarchy does not allow.
- This work adds no record for it and changes no step. A separate issue will be filed (draft in
  `issue-drafts.md` of this directory).
- Still present on the new base (`7b5d008ef7`), checked by running:
  - `process_pre_validation` calls `process_inheritance` (`schema_branch.py:907`) before
    `process_hierarchy` (`schema_branch.py:908`);
  - in each of the five contexts, the candidate holds `MatrixArea` in `inherit_from` of
    `MatrixDevice` and no `area_code`, and a second processing run of the candidate adds `area_code`,
    with `node.attribute.add` on `schema/MatrixDevice/area_code` as a migration and a validation.
- The strict expected-failure test, added on the owner's decision of 2026-12-02 (after the first
  decision to change no code), is
  `test_a_node_that_joins_a_hierarchy_inherits_the_attributes_of_the_hierarchical_generic_in_the_same_load`
  in `backend/tests/unit/core/schema_change/test_applier_known_bugs.py`, beside the tests of
  findings 2 and 3, with the marker `strict=True` and `raises=AssertionError`. It changes no step.
  - It builds the schema of step 1 of draft 1: the internal schema, the hierarchical generic
    `ExampleArea` with the attribute `area_code`, and the node `ExampleDevice`, which has no attribute
    because the bug does not need one.
  - It loads through the operations a file that sets `hierarchy: ExampleArea` on `ExampleDevice` and
    does not list the generic in `inherit_from`, and asserts that `ExampleDevice` holds exactly the
    attribute `area_code` after that one processing run.
  - With `--runxfail`, it fails with `AssertionError: assert [] == ['area_code']`, checked by running
    at 2026-12-02T03:26:04Z.
  - The expected value comes from the same load with `ExampleArea` also listed in `inherit_from`,
    whose first processing run adds `area_code`, checked by running.
  - With `process_hierarchy` run before `process_inheritance` (a pytest plugin outside the
    repository, for that one run), the test gives `XPASS(strict)` and fails, checked by running at
    2026-12-02T03:26:23Z. A fix of the order therefore makes the test fail until its marker is
    removed.

**Decision of the owner on finding 2, three pairs that processing refuses in
`generic_with_inheriting_node`**: the pairs are left out of the matrix, and each refusal is kept
by a strict expected-failure test. Separate issues will be filed (drafts in `issue-drafts.md` of
this directory).

- Still refused on `0cfac84c04`, checked by running, with the same errors as in the first run, for
  both the candidate and the direct load of the same file. Still refused on `7b5d008ef7`, checked by
  running: the three strict expected-failure tests below stay expected failures, and with
  `--runxfail` each raises a `ValueError` of the same two checks:
  - `TestingPhysicalInterface.name inherited from TestingInterface must be the same kind ["TextArea", "Text"]`,
    and the same with `["Number", "Text"]`;
  - `TestingDevice: Identifier of relationships must be unique for a given direction > 'interfaceholder__interfaces' : [('interfaces', 'bidirectional'), ('ports', 'bidirectional')]`.
- `LEFT_OUT_PAIRS` of `backend/tests/unit/core/schema_change/cause_matrix_cases.py` lists:
  - `attribute_kind` and `attribute_parameters`, with `INHERITED_KIND_KEPT_REASON`;
  - `relationship_name`, with `INHERITED_RELATIONSHIP_NAME_KEPT_REASON`.
- The strict expected-failure tests are in
  `backend/tests/unit/core/schema_change/test_applier_known_bugs.py`. Each loads the same change on
  the generic of the shared base schema and asserts that the load is accepted and that the copy on
  each inheriting kind follows the generic:
  - `attribute_kind`: `test_an_attribute_kind_change_on_a_generic_alone_reaches_the_inheriting_kinds`,
    which existed before this work. Its load raises in the direct load that the operation builder
    runs first, at the same check, so no second test was added;
  - `attribute_parameters`:
    `test_an_attribute_kind_change_with_other_parameters_on_a_generic_alone_reaches_the_inheriting_kinds`;
  - `relationship_name`: `test_a_relationship_rename_on_a_generic_alone_reaches_the_inheriting_kinds`.
- With the three pairs left out, the matrix has 23 pairs left out and 277 that run.

**Decision of the owner on finding 3, a schema that fails a second processing run after a node stops
inheriting the attribute that its human-friendly ID names**: the two matrix cases stay in the matrix,
and the error of the second run is kept by a strict expected-failure test. A separate issue will be
filed by the owner (draft 4 in `issue-drafts.md` of this directory).

- The cases `attribute_named_by_path_properties_removed` and `node_inherit_from_entry_removed` stay in
  the context `generic_with_inheriting_node`: the matrix builds one load, and the items of that load
  are measured correctly. The error appears only when the schema of the candidate is processed a
  second time.
- The strict expected-failure test is
  `test_a_node_that_stops_inheriting_the_attribute_of_its_human_friendly_id_can_be_processed_again`
  in `backend/tests/unit/core/schema_change/test_applier_known_bugs.py`, with the marker
  `strict=True` and `raises=ValueError`. It builds the schema of draft 4 (the internal schema, a
  generic `ExampleEquipment` with a unique `name` that its human-friendly ID names, and a node
  `ExampleDevice` that inherits from it), loads one of two files through the operations, and
  processes the result a second time. Its two cases:
  - `attribute_removed_from_the_generic`: the file marks `name` absent on the generic and empties its
    human-friendly ID;
  - `generic_removed_from_inherit_from`: the file empties `inherit_from` of the node.
- Both cases fail with
  ``ValueError: ExampleDevice: Requested unique constraint not found within node. (`name__value`)``,
  raised by `sync_uniqueness_constraints_and_unique_attributes` in the second run, checked by running
  on 2026-12-01, and again on `7b5d008ef7` on 2026-12-02 (both cases stay expected failures, and with
  `--runxfail` each raises this error).
- This work changes no step for it.

Three results of the reading that the brief did not have:

- **About 12 steps, not 5.** The brief lists `human_friendly_id`, `unique`,
  `uniqueness_constraints`, inheritance and the template relationship.
- **A step that writes a value with no migration of its own also returns a record**, when that
  value is a source of a value that has one. On a kind with no human-friendly ID, `unique: true` on
  `serial` makes `_derive_human_friendly_id` set the ID to `[serial__value]`, and
  `_propagate_human_friendly_id_to_constraints` then adds the constraint, with the ID as its
  source. `sync_uniqueness_constraints_and_unique_attributes` finds the two already equal and
  writes nothing. Without the record of the first step the chain stops at the ID, and
  `node.uniqueness_constraints.update` has no cause.
- **A rename of a kind can change a relationship.** `manage_object_template_relationships` writes
  the `peer` of `object_template` from the kind of the node, and `relationship.peer.update` has a
  checker.

Not expected to need a record. The first run confirms each point except where it says otherwise:

- `process_inheritance` on an attribute or a relationship that the node already inherits.
  `core/models.py::SchemaUpdateValidationResult._process_attrs_rels` gives a node no item for a
  changed property of an inherited field. First run: every property case on the generic of
  `generic_with_inheriting_node` gives items on the generic only. One doubt, read and not run:
  `_derive_human_friendly_id` reads the unique attributes of a node, inherited ones included, so an
  inherited `unique` could be the source of a value that has an item. The first run does not reach
  it: the node of that context copies the human-friendly ID of the generic.
- An inherited attribute or relationship that `cleanup_inherited_elements` marks absent. The node
  keeps the element with the state absent, the diff reports it as changed, and
  `_process_attrs_rels` skips a changed inherited field of a node. The migration of the removal
  runs on the generic. First run: `attribute_removed` and `relationship_removed` on the generic
  give no item on the node.
- `_reconcile_legacy_attribute_parameters` and `_reconcile_legacy_attr_params` (moved from the table
  by the first run, where the 36 pairs of the legacy and the text parameter cases pass):
  - `SchemaBranch.load_schema` reconciles the schema file before the operations are built, so
    `SchemaOperationBuilder` makes one operation on the legacy field and one on the field in
    `parameters`, and each item has a stated cause;
  - in the other direction, `process_diff` gives no item for the legacy `regex`, `min_length` and
    `max_length` (`PROPERTY_NAMES_TO_IGNORE` in `core/models.py`).
- `process_labels`, `generate_weight`, `process_branch_support` and `process_relationships`: the
  properties they write are not in the table of FR-007. First run: no item.
- `process_dropdowns`: it writes `choices`, which is in the table of FR-007, to sort the choices
  and complete each with a colour, a label and a description. First run: `attribute_choices`
  passes in all six contexts. It needs a record since the fix of the branch
  `amc-fix-dropdown-processing-and-speed` (`1b9279a9c0`, R13), after which the step changes the
  choices of a copy of the node and stores it: the cause matrix then flagged the choices in every
  context, because they have a validation. The step returns one record for each attribute whose
  choices it changed, with the choices themselves as the source
  ([contracts/derivation-records.md](contracts/derivation-records.md)). The record links no other
  operation, because the operation that set the choices is already their stated cause.
- `manage_profile_schemas`, `manage_profile_relationships` and `add_groups`: they add a relationship
  to a kind only when the kind is new, and a new kind gives no item; the diff reports no profile
  kind. First run: the profile context shows the same items as the context of a node, and
  `kind_added` gives no item in any context.

## R5. How the causes of one item are found

**Decision**: `SchemaCauseLinker.link` takes the operations, the validation result and the
derivation records, and returns a validation result whose items hold their causes. For each item:

1. **Target**: the value reference that the item acts on, built from its `target_path`
   (`core/models.py`, FR-002). `target_path` is the schema path of the item, except for
   `node.inherit_from.update`, whose path names the kind only and whose `target_path` adds the
   property `inherit_from` (`SCHEMA_UPDATE_TARGET_PROPERTIES`). The path of the other names with no
   property already names what they act on:
   - `node.remove`: the kind;
   - `node.attribute.add`, `node.relationship.add`: the attribute or the relationship;
   - `node.attribute.remove`, `node.relationship.remove`: the attribute or the relationship.
   Every other name has the form `<type>.<property>.update`, and its target is the property that
   the path names. A name added to `MIGRATION_MAP` in that form needs no change to the linker.
   - The six names above are named constants in `core/constants`. `process_diff`,
     `MIGRATION_MAP`, `CONSTRAINT_VALIDATOR_MAP`, the `name` of their migrations and checkers, the
     number pool rename checker and `REMOVE_CONSTRAINTS` of the number pool scope checker reference
     them (decision of the owner, 2026-12-01). `process_diff` creates the same items as today.
     `target_path` is a property, not a field, so the payloads of the migration flow and of the
     validation workflow keep their shape.
   - `core/validators/enum.py::ConstraintIdentifier` already names other items, but
     `core/models.py` cannot import it: the package `core/validators` imports `core/models.py`.
2. **Stated causes**: each operation that states the target, by the first table below.
3. **Derived causes**: for each derivation record whose derived value matches the target, each
   operation that sets one of its source values, by the second table below, and, for each source
   value that another record derives, the causes of that record. The search keeps the set of the
   value references it has visited, so a chain that returns to a value ends.
4. An operation found as both `stated` and `derived` for one item is kept as `stated`.
5. The causes are ordered by the position of their operation.

**When an operation states a target** (a stated cause):

| Operation | States |
| --- | --- |
| `node_add` | nothing. A new kind gives no item |
| `node_remove` | the kind |
| `node_rename` | the properties `name` and `namespace` of the kind |
| `node_property` | the property, and a property nested in it |
| `element_add` | the attribute or the relationship, and no property of it |
| `element_remove` | the attribute or the relationship, and no property of it |
| `element_property` | the property of the attribute or the relationship, and a property nested in it |

"A property nested in it" covers an operation that sets a nested model whole.
`SchemaOperationBuilder._property_paths` gives one operation on `parameters` when the fields of the
nested model are added or removed, which happens when a change of the attribute kind changes the
class of the parameters. `_process_attrs_rels` still gives one item for each changed field, such
as `attribute.parameters.regex.update`. The operation on `parameters` states each of them.

**When an operation sets a source value** (a derived cause):

| Operation | Sets |
| --- | --- |
| `node_add` | every value of the added kind |
| `node_remove` | the kind and every value of it |
| `node_rename` | the properties `name` and `namespace` of the kind |
| `node_property` | the property, a property nested in it, and the entries of R3 |
| `element_add` | the attribute or the relationship, and every property of it |
| `element_remove` | the attribute or the relationship, and every property of it |
| `element_property` | the property of the attribute or the relationship, and a property nested in it |

The rows for `node_add` and `element_add` give the edge case of the specification: a source value
inside an added definition links to the operation that adds the definition.

The two tables differ on purpose. An `element_add` sets `unique` of the attribute it adds, so it is
the derived cause of a uniqueness constraint that processing calculates from it. It does not state
`unique`, so it is not the stated cause of an item on `unique` of another element that takes the
same name (R6).

**How a reference matches a record**:

- A reference with an entry matches a record that derives that entry, and a record that derives
  the whole list.
- A reference without an entry matches every record of that property, with or without an entry.
  This holds for the target of an item and for the source of a record. The migration
  `node.uniqueness_constraints.update` acts on the whole list, so its derived causes are the
  causes of every entry that a record derives in this run. A node that copies
  `uniqueness_constraints` whole from a generic names the list of the generic as its source, and
  that source matches the record that derived one entry of it on the generic.

**Reason**: the matching is by value reference in both directions, so the same rule serves the
target of an item, the source of a record and the chain between two records.

**Alternatives considered**: linking an item with no cause to every operation on the same kind and
its generics. Rejected by the brief: it names operations that are not causes.

## R6. Which names an operation holds, and how they are translated

**Decision**: `operation_names_after_load` of `core/schema_change/operation_names.py` translates
the target of an operation to the names after the load, for the fields that hold a name before the
load, and only for those, except the element name of an `element_remove`, which has no name after
the load. The linker compares with these names, and the refusal text of R11 names
each cause with them, so a cause is linked and named by the same names.

| Field of an operation | Holds | Translated |
| --- | --- | --- |
| `kind` of `node_add` | the kind after the load, which is new | no |
| `kind` of every other operation | the kind before the load | yes, with the map of the `node_rename` operations |
| `element_name` of `element_add` | the name after the load, which is new on that kind | no |
| `element_name` of `element_property` | the name before the load | yes, with the map of the `element_property` operations on `name` of that kind and that section |
| `element_name` of `element_remove` | the name before the load | no; a removed attribute or relationship has no name after the load, so the migrations, the validations and the records name it by its name before the load |

The two maps have one step. Every operation on a renamed element holds the name before the load,
never a name between two renames, so the map is read once and not followed again.

**Reason**:

- `SchemaOperationBuilder._collect_element_operations` builds an `element_add` with the name of
  the diff's added elements, and `_node_add` with the kind of the added kind. Both are names after
  the load. It builds an `element_property` with the name of the element in the branch schema.
- The items of the diff and the derivation records hold the names of the candidate schema, which
  are the names after the load.
- A load can free a relationship name with a rename and give it to a new relationship.
  `SchemaCandidateBuilder._refuse_a_reused_name` refuses this for attributes and kinds only. With
  a rename of `a` to `b` and an add of a new `a`, a map applied to every operation would move the
  add to `b`: `node.relationship.add` on `a` would get no cause, and the add would become a cause
  of `relationship.name.update` on `b`.

**Tests that this decision needs**: a rename with an add under the freed relationship name, a swap
of two relationship names, and a removal with a rename onto the removed name (R13).

## R7. Each item carries its causes (decision of the owner)

**Decision**: `core/models.py::SchemaUpdateMigrationInfo` and `SchemaUpdateConstraintInfo` each
gain the field `causes: list[SchemaItemCause]`, empty by default. A `SchemaItemCause` holds the
position of an operation and the value `stated` or `derived`. The linker returns a copy of the
validation result with the field filled.

**Reason**: the list of migrations already travels from the candidate to the migration records
through `SchemaUpdateCoordinator.execute`, `SchemaApplyMigrationData`, `SchemaMigrationRunner.run`
and `MigrationRecorder.register`. With the causes on the migration, none of the four changes.

**What it costs**:

- Two items with the same name and path and different causes no longer compare as equal.
  `SchemaUpdateConstraintInfo.__hash__` reads the name and the path only and is not changed. A
  merge and a rebase build their items without causes, so their comparisons are not affected.
- 16 test files build one of the two models. A test that compares the items of a candidate with a
  list built by hand needs the causes added.
- The payload of the migration flow grows by a short list for each migration.
- The payload of the validation workflow does not change. The validation workflow does not read
  the causes: the renderer of R11 reads them from the candidate on the API server.
  `core/validators/models/validate_migration.py::SchemaValidateMigrationData.serialize_model`
  builds its payload by hand, and dumps each constraint without the field.
- The enumeration of the cause is defined in `core/constants`, beside `SchemaPathType`, so
  `core/models.py` imports nothing from `core/schema_change/`.
- Not affected by the field, because each reads the name and the path only:
  `ConstraintInfoMerger.merge`, `UniquenessConstraintDeduplicator` and `MigrationScheduler`.

**Alternative considered**: a map of causes beside the migrations. Each of the four places above
would gain a parameter or a field.

## R8. One new edge type stores a cause, written with the migration records

**Decision**:

- A new edge type, `SCHEMA_OPERATION_CAUSED_MIGRATION`, from a `SchemaChangeOperation` to a
  `SchemaChangeMigration`, with one property, `cause` (`stated` or `derived`). It is added to
  `core/schema_change/enums.py::SchemaChangeEdgeType`, so the branch data deletion, which loops
  over `DatabaseEdgeType`, does not read it. It has no `branch` property, like the four existing
  edge types.
- `core/schema_change/repository.py::SchemaChangeMigrationCreateQuery` creates the edges in the
  statement that creates the migration records. For each cause of each migration it matches the
  operation at that position, under the schema change of the application, and creates the edge.
- No graph migration and no new index. The statement reaches the operations from the application,
  which is found by `SchemaChangeApplication(uuid)`.

**Reason**:

- The migration records and their positions exist only once the migration flow has scheduled the
  migrations, so that statement is the first place where both ends of the edge exist.
- One statement keeps the records and the links of an application together, with one round trip.

**What the statement must respect**, so that a migration with no cause, or a cause whose operation
is not stored, still gets its record:

- the edges are created inside the existing `CALL (application) { ... }` subquery, which returns
  nothing. A subquery that returns nothing keeps the outer row when an `UNWIND` of an empty list
  or a `MATCH` with no result leaves it no row;
- the `CREATE` of the record comes before the `UNWIND` of its causes;
- the causes of a migration are passed beside its properties, not inside them, because
  `SET record = migration` cannot store a list of maps;
- the operations of the schema change are matched once for the statement and held in a list.
  Operations have no index on `position`, so a match for each cause would read the operations
  once for each cause.

**A link that cannot be written**:

- A cause whose operation position is not stored matches nothing. The migration record is created
  without that link.
- A statement that the database rejects is tried again with the retry settings of the database, as
  today. After the retries, `ApplicationMigrationRecorder.register` logs the failure and the
  migrations run with no record, as today.

**Deleting a branch**: `SchemaChangeDeleteByBranchQuery` deletes the migration records and the
operations with `DETACH DELETE`, which removes the new edges with them. The query does not change.
A test asserts that no edge of the new type is left.

**The rollback of a failed load, a merge, a rebase and a diff** select edges by their `branch`
property and do not read the new edge.

**Alternative considered**: a second statement for the links, after the records. It keeps the
records when only the links fail, at the cost of a second round trip and of a state where the
records of an application exist without links for a reason the reader cannot tell. The owner chose
one statement on 2026-12-01.

## R9. Reading the migrations of an operation without a new index

**Decision**: a new page query, `SchemaOperationMigrationPageQuery`, in
`core/schema_change/history_reader.py`. Its key is the pair of a schema change ID and an operation
position. It starts from `SchemaChange.uuid`, which has an index, follows the edge to the
operations at the positions given, and returns for each operation the count of its links and one
page of them. The page is ordered by the `at` of the application, then the `uuid` of the
application, then the position of the migration. The count and the page read the same pattern:
the links whose migration record hangs from an application, as the sibling page queries count what
they page.

**Reason**:

- An operation has no index, and the GraphQL type of an operation exposes no ID. The position
  identifies an operation inside its schema change.
- A schema change has one application today. The order includes the application so that the page
  stays in a fixed order when a schema change has several.

**The size of a response**: the keys are passed as one list of positions for each schema change.
One request reads at most the stored links of the schema changes on its history page, each cut to
the page limit. The number of stored links of a schema change is the number of its migrations
times the causes of each, not the product of the three page limits.

## R10. The GraphQL shape (decision of the owner)

**Decision**: `InfrahubSchemaChangeOperation` gains the field `migrations(limit, offset)`. The
value `STATED` or `DERIVED` is on the edge, in a field named `cause`. The node is the existing
type `InfrahubSchemaChangeMigration`. The limits are those of the migrations of an application:
`SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT` (50) and `SCHEMA_CHANGE_MIGRATIONS_MAX_LIMIT` (500). The
contract is in [contracts/graphql-operation-migrations.md](contracts/graphql-operation-migrations.md).

**Reason**:

- The value describes the pair of an operation and a migration. One migration can be `stated` for
  one operation and `derived` for another (FR-006), so it cannot be a field of the migration.
- The owner chose the name: "`cause` seems like a better name than `link_type`, which could mean
  anything".

**What it adds beside the field**: one enum, one page type and one edge type. The owner approved
one field. The three types are reported with the governance gates in [plan.md](plan.md).

**The loader**: one `DataLoader` for each page of a request, as for the three existing nested
fields. Its key is the pair of R9, so the operations of every schema change on a history page come
from one query.

**The cause on the edge**: a pair of one operation and one migration has one edge. When the
operation both states and derives the migration, the edge says `STATED` (R5), and the descriptions
of the two values of `SchemaChangeMigrationCause` say so.

**Decision of the owner on note 33 of the code review of 2026-12-02, the applications in one
list**: the field keeps listing the migrations of every application of a schema change in one
list. The shape for a schema change with several applications is left to IFC-3623.

- The review found that nothing in a migration of the list names its application, and that the
  `position` of a migration is its order in its application, so two migrations of two applications
  can have the same position.
- A schema change has one application today, so no response mixes two. A schema change can get a
  second application when a merge or a rebase records one (IFC-3623).

**Decision of the owner on note 32 of the code review of 2026-12-02, the changelog**: the
`InfrahubSchemaChange` query, with this field, will be public in the next release, but gets no
changelog fragment now, because it will probably change before that release.

## R11. The refusal text (decision of the owner)

**Decision**: a new component, `ValidationRefusalRenderer`, builds the refusal of a schema load and
of a schema check. `api/schema.py::SchemaMigrationValidator.validate` passes it the responses of the
validation workflow, the validations of the candidate and the operations. The load and check
endpoints build the validator with the workflow adapter and the renderer. For each response that holds a
violation it writes one line, then the messages of today. The contract is in
[contracts/refusal-text.md](contracts/refusal-text.md).

The owner chose this form of the line:

```text
node.uniqueness_constraints.update on InfraDevice failed. Cause: the change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing).
```

**Decision of the owner on note 14 of the code review of 2026-12-02, the names in a cause**: a
phrase names the kind and the element by their names after the load, as the target does, so one
line names each kind and element one way. A rename phrase keeps both names.

- The review found lines that named one kind or element by two names: the target by its name after
  the load, and the cause by its name before the load, which the contract stated.
- As built: the renderer takes the names from `operation_names_after_load` (R6). A rename reads
  `the rename of MatrixDevice to MatrixBox` for a kind, and
  `the rename of the attribute 'role' of MatrixDevice to 'function'` for an attribute or a
  relationship. A removed kind or element keeps its name, because it has no name after the load.

**Reason**:

- A response holds the name and the schema path of its validation
  (`core/validators/models/validate_migration.py::SchemaValidatorPathResponseData`). The renderer
  finds the validation with the same name and path and reads its causes.
- The renderer reads nothing from the database, so a unit test covers every form of the line.
- The renderer names the causes in the order that the validation holds them. The linker returns
  them in the order of the operations (R5).
- A failed response that matches no validation of the candidate gets the line of a validation with
  no cause, `No cause is recorded for this validation.`, and the renderer logs the warning
  `A failed validation matches no validation of the schema candidate` with the validation name and
  the schema path.

**Not changed**:

- The status code and the fields of the response of both endpoints.
- The text of a refusal of `infrahub db update-core-schema` and of a merge, a rebase and a
  proposed change. FR-005 names the load and the check only.
- The errors of a dropdown or enum mutation.

## R12. The warning for a migration without a cause

**Decision**: `core/schema_change/application_runner.py::SchemaChangeApplicationRunner.run` logs
one warning for each migration of the candidate whose `causes` is empty, with the branch, the ID of
the schema change, the migration name and the schema path. It logs after
`SchemaChangeRecorder.start`, so only when a schema change is stored, and the ID lets an operator
find the stored record.

**Reason**:

- FR-004 asks for the warning for a stored migration. A schema check stores nothing.
- A candidate with a diff and no operation already logs one warning that names the branch and
  stores no schema change. A warning for each of its migrations would repeat it.

## R13. How the requirements are tested (decision of the owner for SC-002)

**Decision**:

- **Unit tests of each step**: a test calls the step on a schema built in memory and asserts the
  records it returns, and that a step which changes nothing returns none. The record of the path
  rewrite of `SchemaChangeApplier.apply` is tested beside the applier, in
  `backend/tests/unit/core/schema_change/test_applier.py`.
- **Unit tests of the linker**: hand-built operations, items and records, in the dataclass test
  case pattern of `dev/guidelines/backend/testing.md`. They include:
  - the three name cases of R6;
  - an operation that sets `parameters` whole (R5);
  - the verification of FR-002: an item whose name has the form `<type>.<property>.update` and is
    not one that the linker names gets its stated cause.
- **The unit matrix** (FR-007, SC-001): each case builds a candidate with
  `SchemaCandidateBuilder.from_schema_root` on schemas in memory, with no database. One function,
  `find_items_without_cause`, returns the items of a candidate that have no cause, and the matrix
  asserts that it returns none.
  - The builder returns the items also when the load would be refused for a validation error of
    the schema, for example a property whose validator is not available. The matrix asserts the
    causes of those items like the others.
  - The rows of the matrix are one change for each property of the table of FR-007, each add and
    removal of a kind, an attribute and a relationship, and one change for each property that a
    derivation record names as a source: `human_friendly_id`, `default_value`, `deprecation`,
    `generate_template`, the legacy `regex`, `min_length` and `max_length`, and a rename of a kind
    that has a template.
- **The expected causes of the scenarios of the specification**: the five acceptance scenarios of
  User Story 1 except the paging, and each edge case of the specification, are tests that assert
  the exact causes, with `stated` or `derived`, not only that a cause exists.
- **SC-003**, with the two guards that the owner chose on 2026-12-01:
  - a test passes `find_items_without_cause` a candidate that the linker built with no derivation
    record, for a scenario with a derived item, and asserts that it returns that item by name and
    path;
  - **the guard on derived values**, in every matrix scenario: the test takes the schema with the
    operations applied and not yet processed, processes it, and calculates the items of the diff
    between the two with `SchemaBranch.diff` and `SchemaBranch.validate_update`. Those items are
    the values with a migration or a validation that processing changed. Each must match the
    derived value of a record of that run. This also detects a missing derived cause on an item
    that has a stated cause, which `find_items_without_cause` does not see;
  - **the guard on steps**: one test reads `process_pre_validation`, `process_validate` and
    `process_post_validation` with `ast`, and fails for a called step whose return type is not
    `list[SchemaDerivation]` and whose name is not in a list of steps that derive nothing. The list
    is a constant of the test, so a new step changes the test in the same pull request.
  - The guard on derived values needs the schema before processing. `SchemaChangeApplier`
    receives its processing step through its constructor, typed by the protocol `SchemaProcessor`
    of `core/schema_change/applier.py`. `apply` applies the operations, rewrites the path
    properties, then calls the processor. The factory passes `SchemaBranchProcessor`
    (`core/schema_change/schema_processor.py`), which calls `SchemaBranch.process`. The test
    double `RecordingSchemaProcessor` of `backend/tests/unit/core/schema_change/helpers.py` extends
    it and keeps, for each call, a copy of the schema it receives, the processed schema and the
    records of the run, so the matrix builds the real applier with it. `SchemaBranch.diff` and
    `SchemaBranch.validate_update` accept a schema that is not processed: checked by T027 on all
    277 pairs of the matrix.
  - **Decision of the owner on notes 6 to 8 of the code review of 2026-12-02, the processing step
    of the applier**: the applier receives its processing step through its constructor. The review
    found that the earlier test double overrode a private method of the applier,
    `_apply_without_processing`, that it split one list of records at the length of the rewrite
    records, and that `AppliedSchema` described a processed and an unprocessed schema alike. As
    built: `_apply_without_processing` is gone, and `AppliedSchema` always holds a processed schema,
    with the records of the rewrite in `rewrite_derivations`, those of processing in
    `processing_derivations`, and the property `derivations` that joins them.
  - Not detected by the two guards: a new derivation inside an existing step, on a value that no
    scenario makes the step write.
  - As built for the guard on derived values (T027):
    - the test of each pair reads the candidate that the matrix test of the pair built, through a
      module-scoped fixture and `RecordingSchemaProcessor`, which keeps a copy of the schema before
      processing and the records of the processing run (`processing_derivations` of the applied
      schema). It added 15.9 s to the unit matrix, not a second build of each candidate;
    - an item matches a record when the kind, the path type, the element and the property are the
      same; an item names no entry, so a record of any entry of its property matches it (R5);
    - the items of a kind that the load adds or removes are left out. The diff between the two
      schemas holds the kind before and after processing, while the load gives an added kind no
      item, and a removed kind is absent before processing as after it. Without this rule the six
      `kind_added` pairs give three `node.relationship.add` items each (`member_of_groups`,
      `profiles`, `subscriber_of_groups`) and the six `kind_removed` pairs give `node.remove`;
    - the guard was shown to fail by removing the records of `process_cardinality_counts` in a
      scratch edit: the matrix test and the guard of the six `relationship_optional` pairs fail.
  - As built for the guard on steps (T028), in
    `backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py`: a step is a call
    of a method of the schema, or a call that receives the schema as an argument (`validator.check`
    and `DisplayLabelValidator().check`). The list names 32 steps, among them
    `_reconcile_legacy_attribute_parameters`, which the phases call;
    `_reconcile_legacy_attr_params` is called by it, not by a phase. `process_dropdowns` is not in
    the list, because it returns records (R4). A second test fails for a listed step that no phase
    calls or that returns records. A third test fails for a call to a step that returns records
    whose result the phase neither assigns to `derivations` nor passes to `derivations.extend`.
  - As built for the expected causes of the scenarios (T026): the tests and the mapping of each
    scenario and edge case are in [tasks.md](tasks.md), T026. The migration that no operation
    explains is tested with a branch schema that lacks a value that processing derives today, as a
    schema that an earlier version of processing built can.
- **SC-002**, in two parts, as the owner decided:
  - in the unit matrix, for every validation of every scenario, the test renders the line of the
    refusal and asserts that it names an operation of the load. The scenario of the legacy `regex`
    asserts the phrase of the line, to show which property name the user reads. The line names
    `parameters.regex`, which the file did not state, and the legacy `min_length` and
    `max_length` read as `parameters.min_length` and `parameters.max_length`. The owner accepted
    this text on 2026-12-02, with no change to the contract;
  - one component test in `backend/tests/component/api/test_40_schema.py`,
    `test_schema_check_refusal_names_the_change_that_caused_each_failed_validation`: two nodes share
    a value, the test checks a file that sets `unique: true` on the attribute, and asserts the full
    refusal text of the check. Two validations fail, one with a stated cause and one with a derived
    cause. The refusal of a load of such a file is asserted by
    `test_step05_load_refused_for_a_constraint_the_nodes_fail_stores_nothing` of the functional
    test `backend/tests/functional/schema_change/test_schema_change_history.py`, with the same two
    lines, so the component test sends no load request.
- **Unit test of the payload**: `SchemaApplyMigrationData` with causes is dumped to JSON and read
  back, and `SchemaValidateMigrationData` dumps its constraints without the field (R7).
- **Component tests of the storage**: the links that `create_migration_records` writes, a cause
  whose operation is not stored, a migration with no cause that is listed under its application
  and under no operation (the verification of FR-004), the page query, and the deletion of a
  branch.
- **Component test of the GraphQL field**: beside the existing tests of
  `backend/tests/component/graphql/queries/test_schema_change.py`.
- **Component test of the core schema update**: `backend/tests/component/cli/test_core_schema_update.py`
  asserts the links of an update that runs a migration (R16).
- **Functional test of a load**: `backend/tests/functional/schema_change/test_schema_change_history.py`
  gains the first acceptance scenario of User Story 1, from the load endpoint to the GraphQL
  query. In this tier the migration flow runs in the process of the test with the same object
  (`services/adapters/workflow/local.py::WorkflowLocalExecution.execute_workflow`), so it does not
  show that the causes pass to a task worker.
- **Integration Docker test**: `backend/tests/integration_docker/test_schema_migration.py` already
  loads a schema and reads `InfrahubSchemaChange`. It gains the `migrations` of an operation, with
  the cause of each. This is the test where the causes travel in the payload of the migration
  flow to a task worker, and the test that principle IV of the constitution asks for a feature
  that involves schema migrations.
- **A merge and a rebase**: no test is added. Both run their migrations with no application, so
  they create no migration record, and the statement that creates the migration records is the
  only one that creates the edge. No existing test asserts what a merge does to the schema change
  records. `backend/tests/helpers/schema_change.py` gains a count of the edges of the new type,
  which the tests of the storage and of the deletion of a branch use.

**The tests that assert the refusal text of today** and change with it are listed in
[contracts/refusal-text.md](contracts/refusal-text.md): thirteen tests in five files.

**The contexts of the matrix** (decision of the owner, 2026-12-01): a node, a generic with an
inheriting node, a node with a profile, a node with a template, a hierarchical generic with a node
in its hierarchy, and a kind without a human-friendly ID (added by R4). Each change runs in every
context where it loads.

- The profile and the hierarchy contexts are required. The measurements of the brief cover
  neither, so the first run is the first measurement of them.
- What these contexts can show: the schema diff reports nodes and generics, not profile and
  template kinds, so a profile or a template gives no item of its own. The contexts test the items
  on the node and on the generic when a profile, a template or a hierarchy exists: the `profiles`
  and `object_template` relationships, the `parent` and `children` relationships, and the entries
  that `process_hierarchy` adds to `inherit_from`.
- A context where a change cannot load, for example `generate_template` on a generic, is left out
  for that change, and the matrix lists the pairs it leaves out with the reason.

**Decision of the owner on notes 43 and 44 of the code review of 2026-12-02, the cost of the
matrix**: the matrix keeps every pair of a case and a context. Its cost is cut by the three changes
of the branch `amc-fix-dropdown-processing-and-speed`, which this work now includes (merged into
the branch of these documents in `b4c47d7794`).

- The review found that each pair processes a schema of the size of the internal and core schemas
  at least twice, that the matrix runs about 550 processing runs, and that `--dist loadscope` runs
  the whole module on one xdist worker. It suggested running each case only in the contexts where
  it can take a different decision, and the refusal-line test on fewer pairs.
- The three changes:
  - `1b9279a9c0`: `process_dropdowns` sorts and completes the choices on a copy of the node, and
    stores the copy when anything changed (R4);
  - `47ee9ddbda`: `_propagate_human_friendly_id_to_constraints` duplicates and stores a node only
    when it adds the constraint;
  - `bc41983f18`: `SchemaBranch.diff` skips a kind stored under the same hash on both schemas.
- The commit messages of `47ee9ddbda` and `bc41983f18` report, measured on another branch, a
  cause-matrix unit module of 856 tests in one process that took 160.75 s before the three changes
  and 71.27 s after them. These documents record no measurement of the matrix of this work with
  the three changes.
- The refusal-line test still renders every validation of every pair.

**No E2E test**: this work adds no front-end view. The plan records it as a deviation from
principle IV of the constitution, which the owner accepted on 2026-12-01. The E2E test belongs to
the task that builds the front-end view.

## R14. The cost in time is measured with the three existing benchmarks

**Decision**: a task runs the three benchmarks before the first change and after the last, on the
same machine, and the pull request reports the six results (SC-004):

- `backend/tests/benchmark/test_schemabranch_process.py::test_schemabranch_process`;
- `backend/tests/benchmark/test_schema_candidate_builder.py::test_direct_load_of_device_schema`;
- `backend/tests/benchmark/test_schema_candidate_builder.py::test_candidate_of_device_schema`.

**Who pays for records that nothing reads**: a load processes the schema twice, in
`SchemaOperationBuilder.build` and in `SchemaChangeApplier.apply`, and reads the records of the
second run only. Every other caller of `process` discards them.

**The fallback**: a flag on `process` that makes the steps return empty lists. The plan does not
include it, because it is a second path through every step. SC-004 sets no limit, so the owner
decides from the reported results whether it is added.

## R15. What IFC-3623 changes in the same places (decision of the owner: this work is merged first)

- `api/schema.py::SchemaMigrationValidator.validate`: IFC-3623 tasks T039 and T040 change how it reads the
  messages of a response. This work moves the building of the text to the renderer, so IFC-3623
  changes the renderer's reading of a response in one place.
- The migration records: IFC-3623 moves them from an application to a step, and makes the
  `position` of a migration its order inside its step. The new edge goes from an operation to a
  migration record and does not depend on what the record hangs from. Two queries of this work
  name the edge between an application and a migration and are adjusted by IFC-3623: the create
  query of R8 and the page query of R9.
- The copy of a merged schema change: the data model of IFC-3623 copies a schema change of the
  branch to the default branch with new operation records, and the copy holds only the operations
  that were applied. A copy has no edge of this work, so each of its operations reads a count of
  0, and its positions differ from those of the branch's schema change when operations were left
  out. IFC-3623 decides whether its merge writes the links of a copy.
- The specification of IFC-3623 lists the stored link as out of scope and says that the front end
  works it out from the schema it loads. This work replaces that sentence.

**What this work fixes for IFC-3623**: the `operation_position` of a cause is the index of the
operation in the list given to the candidate builder, which is the `position` of the stored
operation of the schema change that the load creates.

## R16. What each way of changing the schema stores

| Change of schema | Operations | Migration records | Links |
| --- | --- | --- | --- |
| Schema load | yes | yes | yes |
| Core schema update of an upgrade | yes | yes | yes (decision of the owner, 2026-12-01) |
| Schema load whose candidate has a diff and no operation | none | none | none |
| Dropdown or enum mutation | one | none | none |
| Merge, rebase | none | none | none, until IFC-3623 |

The core schema update builds its candidate with `from_schema_root` and runs its migrations with
`DirectMigrations`, in the CLI process. It reaches `create_migration_records` through the same
recorder, so it stores links with no code of its own.

## R17. Not in this work: the operations decide which migrations run

Determining the migrations and the validations directly from the operations is a later goal of
the owner. The brief lists it as out of scope, for a later issue of the epic IFC-3590. The owner
asked about it twice on 2026-12-01 and kept it out of this work.

**Where the calculation is today**: one implementation,
`core/models.py::SchemaUpdateValidationResult.process_diff`, with three callers: the candidate
builder, `proposed_change/tasks.py` and `core/merge/schema_analyzer.py`. This work does not copy
it and does not move it. The linker adds causes to the items it created. Extracting it from the
Pydantic model that holds its result belongs to the later issue, which gives it a second input.

**Why not in this work**:

- For a stated migration it gives the link with no matching. In the measurements of the brief
  these are 36 of 47 migrations.
- For a derived or an inherited migration (11 of 47) it gives nothing. No operation names
  `uniqueness_constraints` when a file sets `unique: true`, so the calculation still needs the
  derivation records.
- It adds a second calculation of what runs beside `process_diff`, which a merge, a rebase and a
  load without operations keep using. A load would have to compare the two and refuse on a
  difference.
- The brief lists it as out of scope, for a later issue of the epic IFC-3590.

**What this work gives that later issue**:

- **The proof that it is possible.** The matrix shows that the operations and the derivation
  records explain every migration and validation of the diff, with 0 unlinked, in six contexts.
  An item with no cause is an item that a calculation from operations would miss.
- **The rules, in the direction it needs.** The two tables of R5 say which value an operation
  states and which values it sets. Read from the operation to the item, they are the start of the
  calculation: an operation gives its stated items, and the derivation records give its derived
  items.
- **The derivation records.** A calculation from operations needs them for every derived item. No
  operation names `uniqueness_constraints` when a file sets `unique: true`.
- **The shape of the result.** Each migration and each validation already carries the operations
  that caused it. A calculation from operations produces the same shape, so the stored links, the
  GraphQL field and the refusal text would not change.
- **A way to compare.** The later issue can run its calculation beside `process_diff` on the
  scenarios of the matrix and compare the two lists before it replaces anything.
