# Research: Rename schema elements by previous name with a `migrate` block

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Each decision below names the code it rests on as `module::Symbol`. The four points that the plan
had to resolve from PR #11795 and PR #11879 are Decisions 4 to 7.

## Decision 1: Where the entries are resolved to an `id`

**Decision**: A new component, `core/schema/renames/resolver.py::SchemaRenameResolver`, runs in
`api/schema.py::build_candidate_from_submitted_schemas`, after the file check of Decision 7 and
before `SubmittedSchemaIdResolver`. It reads the branch schema in memory only
(`SchemaBranch.get_schema_element_ids`, `SchemaBranch.has`, `SchemaBranch.get`) and returns copies
of the submitted `SchemaRoot` list with `id` set on each matched node, generic, attribute and
relationship, plus the resolved IDs, the messages and the errors.

**Rationale**:

- FR-003 says the load after resolution is a rename by `id`. Setting `id` on the parsed files before
  `SubmittedSchemaIdResolver` and `from_schema_root` means every later step is unchanged:
  `SchemaBranch.load_schema` matches by `id`, `SchemaOperationBuilder._kind_before` and
  `find_element_by_id` find the previous names, and `SchemaCandidateBuilder` builds and compares the
  two schemas as for any rename by `id`.
- An `id` that the resolver sets is held by the branch for an element of the same type on the same
  stored kind, so `SubmittedSchemaIdResolver` keeps it (case 2 of *IDs in a submitted schema* in
  `dev/knowledge/backend/schema-definitions.md`).
- `load_schema` and `check_schema` both call `build_candidate_from_submitted_schemas`, so `check`
  and `load` give the same messages (FR-004, User Story 1 scenario 4).

**Matching rules** (one pass over all files):

- Node or generic entry: the previous kind is `namespace` (default: the definition's namespace)
  plus `name` (default: the definition's name) (FR-002). It matches when the branch schema holds
  that kind with the same element type (node or generic).
- Attribute or relationship entry: the previous name is looked up on the stored kind of the owner,
  which is, in order: the stored kind of the owner's `id`, the kind the owner's own entries
  resolved to, or the owner's kind in the file. So a node and its attribute renamed in one load
  find the attribute under the previous kind (edge case "Several renames in one load"). The lookup
  reads `local_attributes` and `local_relationships`, the elements that hold their own `id`.
- Outcome per element, with `previous` = entries that match and `current` = the new name exists on
  the branch. For an attribute or relationship, both the previous names and the new name are
  looked up on the owner's stored kind, as above, so a node renamed in the same load whose stored
  kind already holds both field names gives the FR-007 error:
  - one previous, no current: set `id`, add a `renamed` message (FR-004);
  - no previous, current: no `id` and no message (FR-005); the entries are still stored, so the
    first such load changes the `migrate` property;
  - no previous, no current: name the element in the one `migrate_not_found` warning of the load
    (FR-006);
  - previous and current, or two previous: error naming the elements (FR-007).
- An element defined in several files is resolved once, keyed by element type, kind after the load
  and, for fields, field name, and the same `id` is set on every definition (FR-009).
- `migrate` on an attribute or relationship of `extensions.nodes` is never resolved: the file
  check refuses it (Decision 7, FR-001). The SDK generator reuses the attribute and relationship
  write models for extensions (`tasks/backend.py::_sdk_extension_families`), so the write contract
  accepts the key there and the server refuses it.

**Alternatives considered**:

- Resolve inside `SubmittedSchemaIdResolver`: rejected. That component answers "is this `id`
  valid here", including a database lookup; renames by previous name have different rules and
  messages, and mixing them gives it two reasons to change.
- Resolve inside `SchemaOperationBuilder`: rejected. The builder only runs on the merged file and
  never sees the per-file definitions that FR-009 needs, and the `id` must be set before
  `SchemaBranch.load_schema`, which the builder calls first.

## Decision 2: The type of an entry and how a list replaces the stored list

**Decision**: Two frozen Pydantic models that are not `HashableModel`:
`core/schema/migrate_entry.py::KindMigrateEntry` (`name: str | None`, `namespace: str | None`) and
`ElementMigrateEntry` (`name: str`). Each defines `__lt__` on `(namespace or "", name or "")`.
The field on `NodeSchema`, `GenericSchema`, `AttributeSchema` and `RelationshipSchema` is
`migrate: list[...] | None`, default `None`, defined in `core/schema/definitions/internal.py` with
`kind="List"`, `optional=True`, `update: UpdateSupport.ALLOWED`, `visibility: Visibility.WRITE`
and `keep_in_export: True`.

**Rationale**:

- `HashableModel.update` merges two lists of `HashableModel` items by `_sorting_id` and keeps the
  stored items that the file leaves out. Any other list is replaced
  (`HashableModel._get_updated_list_value`). FR-013 needs replacement, so the entries must not be
  `HashableModel`.
- `HashableModel._get_signature_field` hashes a list with `sorted(value)`, so the entry needs an
  ordering. `None` fields sort as `""`.
- `UpdateSupport.ALLOWED` gives no migration and no constraint check (FR-023).
- `Visibility.WRITE` puts the field in the SDK write and read models, `GET /api/schema` and the
  published JSON schema (FR-001, FR-012). `keep_in_export: True` keeps it in `BRIEF` export unless
  it equals the write-model default `None` (FR-016, `schema/export/exporter.py::SchemaExporter._reduce`).
- The applier converts the JSON list back into entries with `TypeAdapter(annotation)`
  (`core/schema_change/applier.py::SchemaChangeApplier._set_property`), so the replayed build holds
  the same models as the merged build.

**Alternatives considered**:

- `HashableModel` entries with `_sort_by`: rejected, they merge instead of replacing and add `id`
  and `state` keys to each entry.
- `list[dict]`: rejected by constitution III (no untyped dictionaries for structured data), and
  the SDK write model would not validate the entry keys.

**Copies made by processing**: processing copies a generic's attributes and relationships to the
nodes that inherit them, and builds profile and template kinds from the node, so `migrate` can
show on those copies in `GET /api/schema`. No special handling: the exporter writes only user nodes
and generics and skips inherited elements on nodes (`SchemaExporter._user_elements`,
`SchemaExporter._export_element`), and the resolver reads `local_attributes` and
`local_relationships` only.

## Decision 3: The SDK models of the entries

**Decision**: `tasks/backend.py::SdkSchemaGenerator` writes `KindMigrateEntryWrite` and
`ElementMigrateEntryWrite` the way it writes `DropdownChoiceWrite` (`dropdown_choice_fields` and
`_pre_families`), and maps the internal kinds through `_external_internal_kind.fixed_types`.
`backend.generate` then writes the SDK `write.py`, `read.py` and `contract.py`, which land in the
SDK pull request on `infrahub-develop`.

**Rationale**: The generator does not derive a nested model from `internal_kind`; `DropdownChoice`
is the only precedent and it is written by hand in the generator.

The property is defined as `choices` is, with `kind="List"` and `internal_kind=KindMigrateEntry`
(not `list[KindMigrateEntry]`): `internal.py::SchemaAttribute._external_internal_kind` returns a
`GenericAlias` as its plain text before it reads `fixed_types`, so `list[...]` would skip the
mapping to the generated entry models.

## Decision 4: Clearing `migrate` on nodes and generics (point 1)

**Finding**: `cleared_fields.py::_PayloadWalk.walk_kind` records a node-level `null` as `ignored`;
`SchemaFieldClearer._clear` handles `SchemaPathType.ATTRIBUTE` and `SchemaPathType.RELATIONSHIP`
only; and `SchemaOperationBuilder._changed_kind_operations` builds a node property operation only
when `_states_property` reads a value that is not `None`. `_is_cleared` is only checked for
elements. So a `migrate: null` on a node today gives an `ignored_value` warning and keeps the list.

**Decision**:

- `cleared_fields.py` gets `MIGRATE_FIELD = "migrate"` and a second allow-list,
  `REPLACED_LIST_FIELDS: Mapping[SchemaPathType, frozenset[str]]` with `migrate` for `NODE`,
  `ATTRIBUTE` and `RELATIONSHIP`.
- The walk records `migrate` set to `null` or `[]` as a clear, and any other value as a value set,
  on nodes, generics, attributes and relationships. It no longer records a node-level `migrate:
  null` as `ignored`. A node-level clear path is
  `SchemaPath(path_type=NODE, schema_kind=<kind in the file>, property_name="migrate")`, with no
  `field_name`.
- `SchemaFieldClearer._clear` sets `migrate` to `None` on the node, generic, attribute or
  relationship of each such path, and returns the path in `cleared`.
- `SchemaOperationBuilder._is_cleared` takes the path type, and the node property loop of
  `_changed_kind_operations` treats a cleared node path as stated, as the element loop does.

**Why `[]` is cleared to `None` rather than stored as `[]`**: one stored value for "no entries"
keeps export simple (FR-016 leaves out the block, and the export dumps with `exclude_none`) and
makes `[]` and `null` give the same stored list (FR-013). `HashableModel.update` alone would
store `[]`. The clearer runs in the merged build only, after `load_schema`, and turns it into
`None`; the replayed build gets `None` from the operation that the cleared path gives.

**Why this passes the comparison of PR 11640**: since PR #11982,
`SchemaCandidateBuilder.from_schema_root` lays the file over a copy of the branch schema
(`operation_builder.py::LaidOverSchema.lay_over`), runs `SchemaFieldClearer.apply` on that copy
before processing, and passes the cleared paths to `SchemaOperationBuilder.build` as `cleared`.
Each cleared path gives a property operation with the value `None`, which
`SchemaChangeApplier._set_property` applies in the replayed build. The resolver of Decision 1 never changes a `migrate` list; it only sets `id`. Both builds
therefore start from the same files and apply the same clearing.

## Decision 5: No `kept_value` warning for `migrate` (point 2)

**Finding**: `SchemaFieldClearer._kept_field_paths` reads every field of
`CLEARABLE_FIELDS[element.path_type]`, and `merge/cleared_value_resolver.py::ClearedValueResolver`
reads the same table. Adding `migrate` there gives a `kept_value` warning on every load that leaves
out the key, which FR-013 forbids, and changes the merge resolver.

**Decision**: `migrate` goes into `REPLACED_LIST_FIELDS` only (Decision 4). `CLEARABLE_FIELDS`,
`_kept_value_warnings` and `ClearedValueResolver` do not change. A unit test asserts that a load
without the key gives no `kept_value` warning for an element with stored entries.

**Merge**: `ClearedValueResolver` only feeds the candidate schema of the rebase and
proposed-change checks (*Cleared values in the rebase and the proposed-change check* in
`dev/knowledge/backend/schema-load.md`). `migrate` has no constraint check, so a branch that
cleared `migrate` needs no resolver entry. Since IFC-3623, a merge applies the branch's stored
schema changes, and the schema change of a load that cleared `migrate` holds the property
operation with `None` that the cleared path gives (Decision 4), so the clear reaches the default
branch (Decision 10). The FR-015 test and a "clear on a branch, then merge" test in
`schema_lifecycle` confirm this.

## Decision 6: Stored values found under the previous name (point 3, FR-010)

**Finding**: FR-010 is **not** met by setting `id` alone. `SchemaFieldClearer` builds
`_StoredSchema(schema=before, stored_ids=dict(clears.stored_ids))`, and `clears.stored_ids` comes
from `_PayloadWalk._record_id`, which reads the `id` key of the **raw request payload**. The
endpoints read the clears with `SchemaFieldClearsReader.read` before
`build_candidate_from_submitted_schemas` runs, so an `id` set on the parsed `SchemaRoot` never
reaches `_StoredSchema`. `_StoredSchema.get_element` then looks the renamed element up by its new
kind and name, finds nothing, and:

- `_set_optional` leaves `optional` at the load default for an attribute whose file has no
  `optional` key, so renaming an optional attribute by `migrate` makes it required, while the same
  rename by `id` keeps it optional (breaks FR-003);
- `_kept_value_warnings` returns no `kept_value` warning for the renamed element (breaks FR-003 and
  FR-010).

**Decision**: `SchemaRenameResolver` returns the IDs it set as `resolved_ids: dict[SchemaPath, str]`,
keyed like `_PayloadWalk._record_id` (path type, kind in the file, field name, no property name).
`build_candidate_from_submitted_schemas` passes the clears on as
`dataclasses.replace(clears, stored_ids=(*clears.stored_ids, *resolved_ids.items()))`. The
`SchemaFieldClears` model does not change. Unit tests on the clearer and a `schema_lifecycle` test
cover both effects above, comparing a rename by `migrate` with the same rename by `id`.

## Decision 7: The file check runs before `SubmittedSchemaIdResolver` (point 4, FR-008)

**Finding**: `SubmittedSchemaIdResolver.resolve` sets `element.element.id = None` for an `id` that
no schema vertex has ever held, and adds an `ignored` warning. Run after it, a check for "both
`id` and `migrate`" would miss every `id` copied from another instance, which is the case the
feature exists for.

**Finding**: the parsed `SchemaRoot` cannot tell `migrate: null` from an absent key.
`api/schema.py::SchemaLoadAPI.build_internal_schema` builds it with `model_dump(exclude_none=True)`,
so a `null` is dropped before the `SchemaRoot` exists. Only the raw payload
(`SchemaLoadAPI.payload`) keeps it. PR #11795 already reads it there, in
`core/schema/cleared_fields.py::SchemaFieldClearsReader`, whose payload walk records `migrate` as a
clear (`null` or `[]`) or a value set once Decision 4 extends it. `SchemaFieldClearsReader.read`
combines the files, and `_combine` drops a file's clear when a later file sets a value, so the
combined result cannot show "`null` in one file, a list in another".

**Decision**: A new component, `core/schema/renames/file_checker.py::SchemaRenameFileChecker`,
reads each submitted file as its `SchemaRoot` together with that file's `SchemaFieldClears`, and
returns error strings. It never reads a raw payload. `SchemaFieldClearsReader` gains a public
`read_files(payloads) -> list[SchemaFieldClears]`, one result per file in load order, and `read`
combines its output. The endpoints read the files once, pass the combined result to the clearer as
today, and pass the per-file results to `build_candidate_from_submitted_schemas` for the checker:

- whether a file states `migrate` on an element, with any value, is a path with the property
  `migrate` in that file's `clears` or `values_set`;
- the entries of a stated list come from the matching `SchemaRoot`; a path in `clears` is the
  empty list. It runs first in
`build_candidate_from_submitted_schemas`, before the rename resolver and the ID resolver, and the
function raises `SchemaNotValidError` (HTTP 422) when it returns errors. It refuses:

- an element that sets both `id` and a `migrate` list with entries; the message tells the user
  to remove `id`. A `null` or `[]` with `id` is accepted (changed on 2026-12-15, see spec FR-008);
- a node or generic entry with neither `name` nor `namespace`, or an entry that resolves to the
  element's own new name;
- two elements that list the same previous name (kinds across the load; field names within one
  owner kind);
- a kind, or a field name within its owner kind, that one element takes while another element
  lists it in `migrate`;
- a `migrate` list with entries on a node's attribute or relationship whose name one of the
  node's `inherit_from` generics defines; the message names the generic, where the entries are
  set. A `null` or `[]` there is accepted (changed on 2026-12-15, see spec FR-008). A generic's fields are the fields its files list, plus the
  fields the branch schema in memory holds for it, minus the fields its files mark `state: absent`,
  because a load keeps a stored field that the files leave out. The stored generic is looked up
  under its kind and under each previous kind that its entries in the files give. The list is
  refused only when the stored node, looked up the same way, inherits the field under the new name
  or a previous name, because a file defines every field it lists on a node; without the stored
  node the list is accepted (changed on 2026-12-16, see spec FR-008);
- a `migrate` list with entries on an element with `state: absent`, read from the `SchemaRoot`.
  A `null` or `[]` there is accepted, because it renames nothing (changed on 2026-12-16, see spec
  FR-008);
- two files that give different `migrate` lists for the same element, where `null` and `[]` count
  as the same empty list and an absent key does not count, so the stored list never depends on
  the order of the files. Two lists with the same entries in a different order are the same list,
  because the schema hash sorts the entries (`HashableModel._get_signature_field`);
- a node or generic entry whose `namespace` is in `RESTRICTED_NAMESPACES`
  (`core/constants/__init__.py`), such as `Core`; the definition's own namespace is already
  refused there by `SchemaRoot.validate_reserved_names`, so only a stated `namespace` can hit this;
- `migrate` on an attribute or relationship of `extensions.nodes`.

It reads no database and makes no lookup beyond the in-memory branch schema for the fields of the
generics that the nodes of the files inherit from.

## Decision 8: Messages and warning types

**Decision**: `SchemaWarningType` (backend `core/schema/__init__.py` and SDK
`infrahub_sdk/schema/__init__.py`) gains `renamed` and `migrate_not_found`. Each `renamed` message
names one element in `kinds` (`SchemaWarningKind(kind=<new kind>, field=<field or None>)`),
because each names a different previous name. A load gives at most one `migrate_not_found`
warning, which lists every element whose entries match nothing in `kinds`, as the existing warning
types group their elements. The texts are in [contracts/schema-load.md](contracts/schema-load.md).
`SubmittedSchemaCandidate` gains `rename_warnings`, which both endpoints add to the response after
`id_warnings`.

The SDK accepts unknown warning types (FR-019): `SchemaWarning.type` is typed
`SchemaWarningType | str`, so `SchemaLoadResponse` and `ctl/schema.py::check` parse an unknown
type as its string, and `_display_schema_warnings` prints it. SDK unit tests cover parsing and
printing an unknown type; the Git integration relies on them.

The Git integration needs one small change (FR-018, FR-019): `git/integrator.py::import_schema_files`
logs each response warning with `schema_load_warning_line`, which names the kinds, but builds its
deduplication key from `warning.type.value`, which fails on a type that the SDK now parses as a
`str`. The key reads the string for an unknown type. A unit test covers the line for both new
types and for an unknown type.

## Decision 9: Graph migration

**Decision**: `core/migrations/graph/m086_add_schema_migrate_attr.py::Migration086`, an
`InternalSchemaMigration` with one `NodeAttributeAddMigration` each for `SchemaNode`,
`SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship`, following
`m022_add_generate_template_attr.py::Migration022`. `GRAPH_VERSION` becomes 86, and
`minimum_version` is 85 (m085 is IFC-3623's `m085_rebase_open_branches_for_schema_changes.py`). The number is taken at implementation time; a rebase can move it
(`dev/guides/backend/creating-migrations.md`).

**Tests**: the constitution and the guide ask for a component test of each graph migration. The
spec limits this feature to unit and `schema_lifecycle` integration tests, so the migration is
tested in `schema_lifecycle` by loading a schema, running the migration and reading the stored
schema back (FR-017), plus `tests/unit/core/graph/test_graph_version.py`.

## Decision 10: Branch merge (FR-015) and IFC-3623

IFC-3623 (#11943) is on `develop`. A merge leaves the stored schema vertices out of the graph
merge and applies the stored schema changes of both branches one at a time
(`dev/knowledge/backend/schema-change-merge.md`). A `migrate` change on the branch reaches the
default branch as the `node_property` or `element_property` operation of the load that made it,
on nodes and generics alike.

The `migrate` list is a `List` attribute of the stored schema vertex, so two branches that change
it differently still give a conflict in the branch's diff. A merge without a proposed change
is refused by the merge plan: `replay/deciders/conflict.py::ConflictDecider` finds no branch
selected for the conflict on the property and refuses the schema change, before
`RefuseEveryConflictGate` runs. The refusal names the schema change, the property and the first
element it changes: "Schema change '<name>' (version <n>): The conflict on the property 'migrate'
of the kind '<kind>' is not resolved. Select the branch to keep for this conflict in a proposed
change, and merge the proposed change." In the merge of a proposed change, `ConflictDecider`
applies the operation of the branch that the proposed change selected for the property. Either
way the lists are not combined. The FR-015 test in `schema_lifecycle` changes the list on the
default branch and on a branch, merges without a proposed change, and asserts this refusal and
that the default branch keeps its own lists.
