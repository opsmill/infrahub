# Schema Change Causes

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-merge.md](schema-change-merge.md)

Each migration and each validation of a schema candidate holds its causes: the operations of the
load that caused it, each `stated` or `derived`
(`core/constants/__init__.py::SchemaOperationCause`). A cause is `stated` when the operation changes
the value that the migration or validation acts on, and `derived` when schema processing calculated
that value from a value that the operation changes.
Setting `unique: true` on `serial` states `attribute.unique.update` on `serial` and derives
`node.uniqueness_constraints.update` on the kind, because processing adds `serial__value` to the
uniqueness constraints.

Four readers use the causes: the stored edges from an operation to the migration and validation
records it caused (see [Schema Changes](schema-changes.md#the-records-and-their-edges)), which the
GraphQL query returns, the refusal text of a schema load and check, the refusal text of a merge by the
validations of its schema changes, and a warning for a migration without a cause.

The GraphQL enums `SchemaChangeMigrationCause` and `SchemaChangeValidationCause` hold the values of
`SchemaOperationCause` under two names, so that each describes its values for a migration or for a
validation. The query returns them on the `migrations` of an operation and on the `causes` of a
migration or a validation record ([Reading the history](schema-changes.md#reading-the-history)).

## A step of schema processing returns its derivation records

Before adding or changing a step of `core/schema/schema_branch.py::SchemaBranch.process`, apply this
rule. A step that writes a value it calculated from another value of the schema returns a
`SchemaDerivation` for it. Without the record, the migration or validation of that value is not
linked to the operation that changed the value the step read, and has no cause at all when no
operation states it.

- Return a record when a change of the written value needs a migration or a validation (the property
  has the update support `MIGRATION_REQUIRED` or `VALIDATE_CONSTRAINT`, or the step adds or removes
  an attribute or a relationship), or when another step reads the value to calculate such a value.
  The human-friendly ID of a kind has no migration, but `_propagate_human_friendly_id_to_constraints`
  calculates a uniqueness constraint from it.
- Return no record for a value that ends the step as it started, or for a value written from a
  constant. A step that assigns without reading the value first compares the two before it records.
- A value calculated from itself takes itself as its source, such as the choices that
  `process_dropdowns` sorts and completes with colors, labels and descriptions. The record links no
  other operation, because the operation that set the value is already its stated cause, but the
  check of the cause matrix finds every value with a migration or a validation that processing
  changes without a record.
- The `sources` of a record are every value the step read to decide what to write in the value that
  the record derives. A source that no operation set and no record derived is ignored, so an extra
  source costs nothing. A value that the step read for another value it wrote gives a cause that is
  not the reason: the record of one uniqueness constraint takes the elements that this constraint
  named, not those that another constraint named.
- Name one entry of `uniqueness_constraints` or `inherit_from` when the step knows it, with
  `uniqueness_constraint_value` and `inherit_from_value` of `core/schema/derivation.py`; otherwise
  name the whole property. A wider reference gives a cause that is not the reason.
- Build the references with the functions of `core/schema/derivation.py` (`node_property_value`,
  `relationship_value`, `attribute_unique_value` and the others), and name a property with the
  constants of `core/constants/schema.py` (`HIERARCHY_PROPERTY`, `PEER_PROPERTY` and the others),
  which `core/schema` and `core/schema_change` both import.
- Return `list[SchemaDerivation]`, add the result to the list that the phase returns, and add a case
  to `backend/tests/unit/core/schema_change/cause_matrix_cases.py` for the property that the step
  reads. A step that never derives keeps `None` and goes into `STEPS_THAT_DERIVE_NOTHING` of
  `backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py`.

```python
# ✅ A uniqueness constraint that names the attribute made it unique
derivations.append(
    SchemaDerivation(
        derived=attribute_unique_value(kind=name, attribute_name=attr_name),
        sources=(uniqueness_constraint_value(kind=name, paths=[f"{attr_name}__value"]),),
    )
)
```

## Where the records come from

`process_pre_validation`, `process_validate` and `process_post_validation` each return the records
of their steps, and `process` returns the three lists in the order the steps ran.
`process_inheritance` adds the records that `NodeInheritanceHandler.inherit_from_interface` returns
for what a node inherits from a generic. The copy of an attribute or relationship that a node
inherits gets no record when the generic changes it, because the schema diff reports a change of an
inherited element on the generic only (`SchemaUpdateValidationResult._process_attrs_rels` in
`core/models.py`).

The rewrite of the path properties of a kind to the names after the operations runs before
processing. `FieldNameChanges.rewrite_paths` returns one record for each path property it changes,
whose sources are `name` of each renamed attribute or relationship that the value before named, and
each removed one that it named. `SchemaChangeApplier.apply` then processes its copy of the schema
through the processor it is built with, typed by the `SchemaProcessor` protocol of `applier.py`. The
factory builds the applier with `schema_processor.py::SchemaBranchProcessor`, which calls
`SchemaBranch.process` on that copy. `apply` returns an `AppliedSchema`, whose schema is always
processed: the records of the rewrite are in `rewrite_derivations` and those of processing in
`processing_derivations`. Its property `derivations` joins the two lists, the records of the rewrite
first, and the candidate builder passes it to the linker.

Three rewrites of the path properties of a kind build their records with one function,
`path_property_derivations` of `core/schema/path_rewrite_derivation.py`: the rewrite of the applier
(`FieldNameChanges.rewrite_paths`), `cleanup_inherited_elements`, and the rewrite of
`NodeInheritanceHandler.inherit_from_interface` after an attribute of the generic is renamed. A
rewrite does not change the kind: it returns a `SchemaPathRewrite`
(`core/schema/basenode_schema.py`) that holds the value before and the value after of each path
property it changed, `None` for the other properties, and, for `uniqueness_constraints`, each
constraint after with the constraints before that the rewrite made it from. The applier and
`cleanup_inherited_elements` take the result from `BaseNodeSchema.rewrite_schema_paths`, and the
handler from its own rewrite. Each caller writes the values after with
`BaseNodeSchema.set_rewritten_paths` and passes the same result to the function, so each rewrite
runs once. The function returns the records in the order of `SCHEMA_PATH_PROPERTIES`, and each
record takes the sources of the paths of its own property.

The two rewrites differ for `uniqueness_constraints`: `rewrite_schema_paths` drops a constraint that
loses every path or repeats an earlier constraint, and the handler keeps every constraint.

For `uniqueness_constraints`, the function returns one record for each constraint that is in only
one of the lists before and after, and one record for the whole list when the list changes with the
same constraints, such as a removed duplicate. A record takes the sources of the paths of the
constraints it comes from:

- a constraint that only the list before holds: its own paths;
- a constraint that only the list after holds: the paths of each constraint before that the rewrite
  turned into it, such as `[serial__value, legacy_code__value]` for `[legacy_code__value]` after the
  removal of `serial`;
- the whole list: every path before.

The removal of a duplicate constraint is the only change whose paths can name no renamed or removed
attribute or relationship. The `sources` callbacks of the applier and of `cleanup_inherited_elements`
then take every changed one as a source, through `changed_fields_named_by`.

`cleanup_inherited_elements` names a removed inherited attribute or relationship on each generic of
`inherit_from` of the node, whether the generic still holds it or not, then `inherit_from` whole. The
applier deletes a removed element from its generic before processing, so a source filtered by the
elements that the generic holds would leave the path properties of the node with no cause.

Every processing run builds the records. Only the applier reads them; every other caller of
`process` discards them. A load that applies operations processes the schema twice and reads the
records of the second run only.

## How the linker finds the causes

`core/schema_change/candidate.py::SchemaCandidateBuilder._validate` calls `SchemaCauseLinker.link`
with the operations, the validation result of the diff and the derivation records of the applied
schema, and keeps the copy it returns. A schema load, a schema check, the core schema update, a
dropdown or enum mutation and each step of a merge or of a rebase build their candidate there. The
constraints that a data diff raises have no cause, because no operation raises them. The linker
reads no schema and no database, and does not change which migrations and validations exist.

A step of a merge or of a rebase applies only the operations that it does not leave out, so the
position of an operation in the step is not its stored position. `from_operations` takes
`operation_positions`, the stored position of each operation it applies, and maps each cause of the
candidate to it, so every cause of a step names the stored operation of its schema change.

For each migration and each validation:

1. The target is the value of the `target_path` of the migration or the validation
   (`core/models.py`), which is its schema path, with one exception: the path of
   `node.inherit_from.update` that `process_diff` creates names the kind only, and `target_path`
   adds `inherit_from` (`SCHEMA_UPDATE_TARGET_PROPERTIES`). The path of `node.remove` names the
   kind, and the path of `node.attribute.add`, `node.relationship.add`, `node.attribute.remove` and
   `node.relationship.remove` the attribute or the relationship, which is what each acts on. A name
   of the form `<type>.<property>.update` needs no change to the linker.
2. The stated causes are the operations that state the target, by the table below.
3. The derived causes come from the records whose derived value matches the target: each operation
   that sets one of their sources, then, for each source that another record derives, the causes of
   that record. The search keeps the values it visited, so a loop of records ends.
4. An operation that is both is kept as `stated`. The causes are ordered by the position of the
   operation, which is the `position` of the stored operation.

| Operation | States | Sets (for a derived cause) |
| --- | --- | --- |
| `node_add` | nothing; an added kind has no migration or validation | every value of the kind |
| `node_remove` | the kind | the kind and every value of it |
| `node_rename` | `name` and `namespace` of the kind | the same |
| `node_property` | the property, and a property nested in it | the same, but of the entries of `uniqueness_constraints` and `inherit_from`, only those the operation adds or removes |
| `element_add`, `element_remove` | the attribute or relationship, and no property of it | the attribute or relationship and every property of it |
| `element_property` | the property, and a property nested in it | the same |

An operation on `parameters` whole states `attribute.parameters.regex.update`, because a property
nested in it counts. An `element_add` sets `unique` of its attribute, so it is the derived cause of
the uniqueness constraint that processing calculates from it, but it does not state `unique`.

A `node_property` operation on a list sets an entry when the entry is in exactly one of its `value`
and `previous_value`, and every entry when either is not a list of entries (`property_entries` of
`core/schema/derivation.py` reads the entries). A missing `value` or `previous_value`, as on a kind
that had no `uniqueness_constraints` or `inherit_from` before the load, counts as an empty list, so
the operation sets only the entries of the other one. A reference without an entry
matches every record of the property, so `node.uniqueness_constraints.update` gets the causes of
every constraint that a record derived.

### Names before and after the load

The schema paths and the records hold the names after the load. An operation holds the name before
the load, except the kind of a `node_add` and the element name of an `element_add`, which are new.
`operation_names_after_load` of `core/schema_change/operation_names.py` translates only the names
before the load: the kind of every other operation, through the `node_rename` operations, and the
element name of an `element_property`, through the `element_property` operations
on `name` of the same kind and section. Each map is read once, because an operation never holds a
name between two renames. Translating an `element_add` would be wrong: a load can rename a
relationship and give its old name to a new relationship. The linker and the refusal text both use
this function, so a cause is linked and named by the same names.

A removed attribute or relationship has no name after the load, so a record names it by its name
before the load, as its `element_remove` operation does, with no property. The schema that the
applier processes no longer holds the element, so a step names it without checking that its kind
still holds it.

## Tests that catch a missing record

- `backend/tests/unit/core/schema_change/test_cause_matrix.py` builds a candidate with
  `SchemaCandidateBuilder.from_schema_root`, in memory, for each case of `MATRIX_CASES` in each
  context of `MATRIX_CONTEXTS` (except `LEFT_OUT_PAIRS`), and fails for a migration or validation
  without a cause, by name and schema path. The base schema of a context can hold a value that no
  schema file of the context states (`MatrixContext.base_change`), which the load keeps and the steps
  rewrite: the generic of `generic_with_inheriting_node` has the uniqueness constraint
  `[serial__value, role__value]`.
- The matrix does not detect a cause that is not the reason.
  `test_each_item_of_a_schema_change_has_its_exact_causes` and the tests beside it assert the exact
  causes of each item of a load.
- `test_every_value_with_an_item_that_processing_changes_is_derived_by_a_record`, in the same module,
  builds the applier with `RecordingSchemaProcessor` of `helpers.py`, which keeps a copy of the schema
  it receives, after the rewrite of path properties and before processing. The test diffs that copy
  with the processed schema and fails for a migration or validation of that diff whose value, at its
  `target_path`, no record of the processing run derives. It also catches a missing derived cause
  beside a stated one. It leaves out the kinds that the load adds or removes.
- `backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py` reads the three
  phase methods with `ast` and fails for a step they call, a method of the schema or a call that
  receives it, that does not return `list[SchemaDerivation]` and is not in
  `STEPS_THAT_DERIVE_NOTHING`, for a listed step that no phase calls or that returns records, and
  for a call to a step that returns records whose result the phase neither assigns to `derivations`
  nor passes to `derivations.extend`.

None of them catches a missing record for a value that no matrix case makes the step write, so a
changed step adds a case for the property it reads. The step guard reads only the return annotation
of a step, and only the calls that the phases make themselves.

## The refusal text of a schema load and check

`api/schema.py::SchemaMigrationValidator.validate` passes the responses of the validation workflow,
the validations of the candidate and its operations to `ValidationRefusalRenderer.render`, and
raises `SchemaNotValidError` with the text it returns. The load and check endpoints build the
validator with the workflow adapter and the renderer. `render` selects the responses whose
`has_failed` is true: a response holds a violation, or an error because a checker raised. It returns
`None` when none has failed. The phrases of the causes are in
`core/schema_change/validation_phrases.py::OperationPhraser`. The refusal of a merge or of a rebase
by the validations of its schema changes (`MergeSchemaChangesRefusedError`) uses them too, through
`ValidationOutcome.describe`, with each kind name in quotes: `Cause: the change of 'optional' on the
attribute 'serial' of 'InfraDevice'.`. The refusal of the core schema update has no such line.

- A response matches the validation with the same name, path type, kind, field name and property
  name; the schema ID of the path is not compared. A failed response that matches no validation gets
  `No cause is recorded for this validation.`, as a validation without a cause does, and the renderer
  logs the warning `A failed validation matches no validation of the schema candidate` with the
  validation name and the schema path.
- Each failed response gives one block: a line, then its messages joined by a comma and a line
  break. A response with an error has one message, the error text. The blocks are ordered by the
  kind, the field name, the property name and the validation name of the path.
- The line is `<validation> on <target> failed. <causes>`. The target is the kind for a path of the
  kind, and `<kind>.<field>` otherwise, with the names after the load. The causes are
  `No cause is recorded for this validation.`, `Cause: <phrase>.` or `Causes: <phrase>; <phrase>.`,
  in the order that the validation holds them, which the linker sets to the order of the operations,
  with ` (derived by schema processing)` after a derived one.
- A phrase names the kind and the element by their names after the load, as the target does, so a
  line names each kind and element one way. After the rename of the attribute `role` of
  `MatrixDevice` to `function`, a change of its `optional` reads
  `the change of 'optional' on the attribute 'function' of MatrixDevice`.
- A rename names the name before and the name after:
  - a kind: `the rename of MatrixDevice to MatrixBox`;
  - an attribute or a relationship, on the kind after the load:
    `the rename of the attribute 'role' of MatrixDevice to 'function'`.
- A removed kind or element keeps its name, because it has no name after the load. A removed
  attribute or relationship is named on the kind after the load.

A file that states the legacy `regex`, `min_length` or `max_length` outside `parameters` gets a line
that names `parameters.regex`, `parameters.min_length` or `parameters.max_length`, because the load
copies the legacy field into `parameters` before it builds the operations.

## Where the causes travel

- The `causes` of each migration (`SchemaUpdateMigrationInfo`) travel in the payload of the
  migration flow, and `SchemaChangeRepository.create_migration_records` writes one edge for each
  cause whose operation is stored, in the statement that creates the records. For a step of a merge,
  the operations are those of the schema change that the step read.
- When a merge writes its copies on the default branch, each edge to a migration record of a step
  moves from the operation of the branch's schema change to the operation of the copy that copies
  it; the copy numbers its operations from 0. When a failed merge deletes its copies, the edges move
  back to the stored positions.
- The payload of the validation workflow leaves `causes` out of each validation
  (`SchemaValidateMigrationData.serialize_model`): the renderer of a load reads them from the
  candidate on the API server, and the validation runner of a merge
  (`StepValidationRunner`) from the validations it was given.
- `MergeApplicationRepository.create_validation_records` writes one
  `SCHEMA_OPERATION_CAUSED_VALIDATION` edge for each cause of a validation record of a step, in the
  statement that creates the records; no code calls it yet. The validation records of the final
  check of a merge belong to no schema change and have no edge. The `planned` migration records and
  the validation records of the impact of a staged schema change get their edges in the statement
  that completes the impact ([Staged Schema
  Changes](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact)).
- After `SchemaChangeRecorder.start` returns, `SchemaChangeApplicationRunner.run` logs
  `A migration of the schema change has no recorded cause` for each migration with no cause, with the
  branch, the ID of the schema change, the migration name and the schema path. A load that stores no
  schema change logs none.

What each way of changing the schema stores:

| Change of schema | Operations | Migration records | Edges to the migration records |
| --- | --- | --- | --- |
| Schema load | yes | yes | yes |
| Core schema update | yes | yes | yes |
| Schema load whose candidate has a diff and no operation | none | none | none |
| Dropdown or enum mutation | one | none | none |
| Merge | one copy on the default branch for each step that applied a schema change of the branch | yes, under each step that ran | yes, from the operations of the copy, or of the default branch's schema change for a step that applied it to the branch |
| Rebase | the operations that its steps applied, in the branch's schema changes, and every operation of the schema changes that it built for the default branch | yes, under each step that ran | yes, from the operations of the schema change that the step applied |
