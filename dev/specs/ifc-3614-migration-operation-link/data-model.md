# Data model: the link from an operation to a migration, and the records behind it

**Date**: 2026-12-01 | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

This work stores one new edge type. Every other structure below exists in memory, for one
processing run or one request.

## What is stored

### The edge from an operation to a migration record (new)

```text
(SchemaChange)-[:SCHEMA_CHANGE_HAS_OPERATION]->(SchemaChangeOperation)            existing
(SchemaChange)-[:SCHEMA_CHANGE_HAS_APPLICATION]->(SchemaChangeApplication)        existing
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_MIGRATION]->(SchemaChangeMigration)   existing
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration)   new
```

| Property | Type | Values |
| --- | --- | --- |
| `cause` | text | `stated`, `derived` |

Rules:

- The operation and the migration record of one edge belong to the same schema change: the
  migration record hangs from an application of the schema change that holds the operation.
- One operation can have an edge to several migration records, and one migration record can have
  an edge from several operations (FR-006).
- A pair of one operation and one migration record has at most one edge. When the operation is
  both a stated and a derived cause, the edge holds `stated` (research, R5).
- A migration record with no edge is a migration with no recorded cause (FR-004).
- The edge has no `branch` property. The edge type is declared in
  `core/schema_change/enums.py::SchemaChangeEdgeType`, outside `DatabaseEdgeType`.
- No index and no graph migration (research, R8).

Lifecycle:

- Created by `SchemaChangeMigrationCreateQuery`, in the statement that creates the migration
  records of an application. It is never changed.
- Deleted with either end. The deletion of a branch deletes the migration records and the
  operations of the branch's schema changes with `DETACH DELETE`.
- Not reverted by the rollback of a failed load. The migration records of a failed load keep their
  links, so a reader can view which operation caused the migration that failed.

### Records that do not change

`SchemaChange`, `SchemaChangeOperation`, `SchemaChangeApplication` and `SchemaChangeMigration`
keep their properties. No stored record is backfilled (spec, "Assumptions").

## What exists in memory

### Value reference (`SchemaValueRef`, new)

The address of one value of a schema. A frozen dataclass in `core/schema/derivation.py`.

| Field | Type | Set when |
| --- | --- | --- |
| `kind` | text | always. The kind after the load |
| `path_type` | `SchemaPathType` | always: `node` for the kind or a property of the kind, `attribute` or `relationship` for an element or a property of an element |
| `element_name` | text, optional | the reference is an attribute, a relationship, or a property of one. The name after the load; for an attribute or a relationship that the load removes, the name before the load, which `element_remove` holds (research, R6) |
| `property_name` | text, optional | the reference is a property. Dotted when nested, such as `parameters.regex` |
| `entry` | text, optional | the reference is one entry of a list property (research, R3) |

The forms a reference takes:

| Refers to | `path_type` | `element_name` | `property_name` | `entry` |
| --- | --- | --- | --- | --- |
| a kind | `node` | not set | not set | not set |
| a property of a kind | `node` | not set | set | not set |
| one entry of `uniqueness_constraints` or `inherit_from` of a kind | `node` | not set | set | set |
| an attribute or a relationship | `attribute` or `relationship` | set | not set | not set |
| a property of an attribute or a relationship | `attribute` or `relationship` | set | set | not set |

The text of an entry:

- `uniqueness_constraints`: the paths of the constraint, sorted, joined by a comma. Two constraints
  with the same paths in a different order are the same entry, as
  `_propagate_human_friendly_id_to_constraints` already treats them.
- `inherit_from`: the kind of the generic.

`core/schema/derivation.py` writes both texts with `uniqueness_constraint_entry(paths=...)` and
`inherit_from_entry(generic_kind=...)`, and reads the entries of a whole value with
`property_entries(property_name=..., value=...)`. A step and the linker build or read an entry only
through these functions. `core/constants/schema.py` names the two list properties with the
constants `UNIQUENESS_CONSTRAINTS_PROPERTY` and `INHERIT_FROM_PROPERTY`, and the other properties
that a record names, which a step uses as the `property_name` of a reference. `derivation.py` also
holds the builders of the references (`node_property_value`, `relationship_value`,
`inherit_from_value`, `uniqueness_constraint_value` and the others).

`SchemaValueRef` raises `SchemaDerivationError` (`exceptions.py`) for a form outside the table above,
which includes an `entry` on any property other than `uniqueness_constraints` and `inherit_from` of a
kind. `SchemaDerivation` raises it when `sources` is empty. `SchemaDerivationError` is not a
`ValueError`, and its message says that the error is in Infrahub, not in the schema, so a schema
load does not report a broken record as an invalid schema.

### Derivation record (`SchemaDerivation`, new)

What one step of schema processing notes when it calculates a value. A frozen dataclass in
`core/schema/derivation.py`.

| Field | Type | Notes |
| --- | --- | --- |
| `derived` | `SchemaValueRef` | the value that the step wrote |
| `sources` | tuple of `SchemaValueRef` | the values that the step read to calculate it. At least one |

Rules:

- A step returns a record only for a value that it changed in this run.
- A source is a value that the step read, whether or not the load changed it. The linker keeps
  only the sources that an operation set or that another record derived.
- The records of one processing run are a list, in the order the steps ran. Nothing reads the
  order.

### Rewrite of the path properties of a kind (`SchemaPathRewrite`, new)

What a rewrite of attribute and relationship names gives the path properties of one kind. Frozen
dataclasses in `core/schema/basenode_schema.py`. `BaseNodeSchema.rewrite_schema_paths` returns it
and leaves the kind unchanged. The caller writes the values after with
`BaseNodeSchema.set_rewritten_paths` and passes the same result to `path_property_derivations`.
After a rename on a generic, `NodeInheritanceHandler` builds the same type with its own rules.

| Field | Type | Notes |
| --- | --- | --- |
| `kind` | text | the kind whose path properties the rewrite changed |
| `uniqueness_constraints` | `UniquenessConstraintsChange`, optional | the constraints before, and each constraint after (`RewrittenUniquenessConstraint`) with the constraints before that the rewrite made it from |
| `human_friendly_id`, `display_labels`, `order_by` | `SchemaPathListChange`, optional | the list before and the list after |
| `default_filter` | `DefaultFilterChange`, optional | the filter before, and the filter after, `None` when the rewrite removed the attribute or the relationship that the filter starts with |

Rules:

- A property that the rewrite left as it was, or did not rewrite, is `None`.
- `rewrite_schema_paths` drops a uniqueness constraint that loses every path or repeats an earlier
  constraint. The rewrite of the inheritance handler keeps every constraint.
- Each change type raises `SchemaDerivationError` when its value before equals its value after.
  `UniquenessConstraintsChange` also raises it for a constraint after that is made from no
  constraint, or from a constraint that is not in the list before.

`core/schema/path_rewrite_derivation.py::path_property_derivations(*, rewrite, sources)` builds the
records of a rewrite, in the order of the properties: one record for each uniqueness constraint that
is in only one of the lists before and after, one record for the whole list when it changes and
keeps the same constraints (a removed duplicate), and one record for each other path property that
the rewrite changed. `sources` gives the sources of the paths of the value before. The applier,
`cleanup_inherited_elements` and the inheritance handler call it.

### Applied schema (`AppliedSchema`, new)

The result of `SchemaChangeApplier.apply`. A frozen dataclass in `core/schema_change/applier.py`.
`apply` applies the operations to a copy of the schema, rewrites its path properties, then
processes it through the processor that the applier receives in its constructor. The processor is
typed by the protocol `SchemaProcessor` of `applier.py`. The factory passes
`core/schema_change/schema_processor.py::SchemaBranchProcessor`, which calls `SchemaBranch.process`.

| Field | Type | Notes |
| --- | --- | --- |
| `schema` | `SchemaBranch` | the copy with the operations applied and the path properties rewritten, always processed |
| `rewrite_derivations` | list of `SchemaDerivation` | the records of the rewrite of path properties, made before processing |
| `processing_derivations` | list of `SchemaDerivation` | the records of the processing run |

The property `derivations` returns the records of the rewrite, then those of processing. The
candidate builder passes it to the linker.

### Cause of an item (`SchemaItemCause`, new)

One operation that caused a migration or a validation. A frozen Pydantic model in `core/models.py`,
because it is a field of two models that are part of the payload of two workflows.

| Field | Type | Notes |
| --- | --- | --- |
| `operation_position` | integer | the position of the operation in the operations of the candidate, from 0. It is the `position` of the stored operation |
| `cause` | `SchemaOperationCause` | `stated` or `derived` |

`SchemaOperationCause` is a new enumeration in `core/constants`, beside `SchemaPathType`, so that
`core/models.py` imports nothing from `core/schema_change/`.

The six item names that `process_diff` writes by hand are constants of `core/constants`, beside the
enumeration: `SCHEMA_UPDATE_NODE_REMOVE`, `SCHEMA_UPDATE_NODE_INHERIT_FROM_UPDATE`,
`SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD`, `SCHEMA_UPDATE_NODE_RELATIONSHIP_ADD`,
`SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE` and `SCHEMA_UPDATE_NODE_RELATIONSHIP_REMOVE` (research, R5).
`MIGRATION_MAP`, `CONSTRAINT_VALIDATOR_MAP`, the `name` of the migrations and checkers of these
names, the number pool rename checker (`core/validators/pool/rename.py`) and `REMOVE_CONSTRAINTS` of
the number pool scope checker reference them.

### Migration and validation of the diff (changed)

`core/models.py::SchemaUpdateMigrationInfo` and `SchemaUpdateConstraintInfo` each gain one field:

| Field | Type | Default |
| --- | --- | --- |
| `causes` | list of `SchemaItemCause` | empty |

Rules:

- Ordered by `operation_position`. An operation is in the list at most once.
- Empty for an item built outside `SchemaCandidateBuilder`, which is every item of a merge, a
  rebase and a proposed change.
- Each of the two models also has a `target_path` property, not a field: the schema path of the
  value that the item acts on. It is `path`, except for `node.inherit_from.update`, whose path can
  name the kind only and whose `target_path` adds `inherit_from` (`SCHEMA_UPDATE_TARGET_PROPERTIES`
  of `core/models.py`). The linker reads it.
- `SchemaUpdateConstraintInfo.__hash__` does not read the field.
- The payload of the migration flow holds the field of each migration. The payload of the
  validation workflow leaves the field of each constraint out (research, R7).

### Page of the migrations of an operation (new)

What the history reader returns for one operation. Frozen dataclasses: the page in
`core/schema_change/history_reader.py`, and the link in `core/schema_change/models.py`, beside
`SchemaChangeMigration`.

`SchemaOperationMigrationLink`:

| Field | Type |
| --- | --- |
| `cause` | `SchemaOperationCause` |
| `migration` | `SchemaChangeMigration` |

`SchemaOperationMigrationPage`:

| Field | Type | Notes |
| --- | --- | --- |
| `count` | integer | the number of links of the operation whose migration record hangs from an application, on all pages. The page reads the same links |
| `links` | list of `SchemaOperationMigrationLink` | one page, ordered by the `at` of the application, the `uuid` of the application, then the position of the migration |

The key of a page is `SchemaOperationKey`: the ID of the schema change and the position of the
operation.

## What a load writes, in order

| Moment | Write | Changed by this work |
| --- | --- | --- |
| The load starts | the schema change, its operations and one application | no |
| The migration flow has scheduled the migrations | one record for each migration, and one edge for each cause of each migration whose operation is stored | yes: the edges |
| A migration starts or ends | the status of its record | no |
| The load ends or fails | the status of the schema change, the application and the records | no |

## What reads the new data

| Reader | Reads | From |
| --- | --- | --- |
| `SchemaChangeMigrationCreateQuery` | `causes` of each migration | the payload of the migration flow |
| `ValidationRefusalRenderer` | `causes` of each validation, and the operations | the candidate of the request |
| `SchemaOperationMigrationPageQuery` | the edges and the migration records | the database |
| `SchemaChangeApplicationRunner` | whether `causes` of a migration is empty | the candidate of the request |
