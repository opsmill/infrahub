# Data model: Clear a schema value by loading an explicit null

No graph schema change and no new migration. Every cleared field already accepts `None` in the stored schema, except `parameters`, which gets a parameters object with no values (research Decision 3). The new types below exist only in memory during a schema load or a merge check.

## Allow-list of fields that a `null` clears

A module-level constant in a new module `backend/infrahub/core/schema/cleared_fields.py`, one entry per element type:

- Attribute:
  - `parameters`, and each field inside it (for example `parameters.regex`), except on a `NumberPool` attribute (FR-001, FR-004)
  - `default_value`
  - `computed_attribute`
  - `enum`
- Relationship: `common_parent`

## Location of a `null`: `SchemaPath`

The payload walk records the location of each explicit `null` as an `infrahub.core.path.SchemaPath`, using the encoding the schema diff already uses in `infrahub.core.models`. No new type is added.

| Location of the `null` | `path_type` | `field_name` | `property_name` |
|------------------------|-------------|--------------|-----------------|
| Field on an attribute, for example `default_value` | `attribute` | the attribute name | `"default_value"` |
| Field inside `parameters`, for example `regex` | `attribute` | the attribute name | `"parameters.regex"` |
| Field on a relationship, for example `common_parent` | `relationship` | the relationship name | `"common_parent"` |
| Field on the node or generic itself, for example `human_friendly_id` (off the allow-list, FR-006) | `node` | the field name | the field name |

`schema_kind` is the kind of the node or generic. The walk builds each `SchemaPath` directly, not through `SchemaPath.init`, because `SchemaPath.init` checks the path against a stored schema and the walk runs before the stored schema is read.

## `SchemaFieldClears`

Frozen dataclass. Everything the payload walk records for one schema file.

| Field | Type | Meaning |
|-------|------|---------|
| `clears` | `tuple[SchemaPath, ...]` | Allow-listed nulls |
| `ignored` | `tuple[SchemaPath, ...]` | Nulls off the allow-list (FR-006) |
| `values_set` | `frozenset[SchemaPath]` | Each allow-listed field that the file sets to a value. A value on the deprecated top-level `regex`, `min_length` or `max_length` is recorded as the matching field inside `parameters` |
| `listed_elements` | `frozenset[SchemaPath]` | Each attribute and relationship that the file lists, with `path_type` `attribute` or `relationship`, the element name as `field_name`, and no `property_name` (FR-012) |
| `optional_keys` | `tuple[tuple[str, str, bool \| None], ...]` | `(kind, attribute name, value of the optional key)` for each attribute in the file; `None` when the key is missing |
| `stored_ids` | `tuple[tuple[SchemaPath, str], ...]` | The `id` that the file gives a node, generic, attribute or relationship, keyed by its path without a property name. A later file's `id` replaces an earlier one for the same path |

`SchemaFieldClears` holds data only. The component `SchemaFieldClearsReader`, in the same module, builds it:

- `read(payloads: Sequence[Mapping[str, Any]]) -> SchemaFieldClears`: walks the raw payload of each file (`nodes`, `generics`, `extensions.nodes`, their `attributes` and `relationships`), then combines the files in load order (research Decision 4):
  - a clear from the earlier file is dropped when the later file's `values_set` contains the same field, and a clear of `parameters` is dropped when it contains any field inside `parameters`;
  - `ignored` of both files is kept;
  - `values_set` and `listed_elements` are the union of both files;
  - for `optional_keys`, the later file's value replaces the earlier one unless the later file's key is missing.

Validation rules:

- A `null` on a field that the write contract rejects never reaches the walk, because the walk runs only after the contract validation succeeds.
- The walk reads only the keys of nodes, generics, attributes and relationships, and the keys directly inside `parameters`. It skips the read-only keys, which already get the read-only field warning. A deeper `null`, such as `start: null` in a NumberPool range, is not recorded (research Decision 1).
- The walk records every `null` it finds within that scope, because it does not read any stored schema. The clearer skips a path whose element is not in the direct-load schema.

## `SchemaFieldClearer`

Component in `backend/infrahub/core/schema/cleared_fields.py`. Takes no collaborators. `SchemaCandidateBuilder` takes it as a required constructor parameter, and `core/schema_change/factory.py::build_schema_candidate_builder` passes it. (Before a later change, `SchemaOperationBuilder` took it.)

- `apply(before: SchemaBranch, candidate: SchemaBranch, clears: SchemaFieldClears) -> SchemaFieldClearResult`, in this order:
  1. Sets each cleared field in `candidate` to its never-set value (research Decision 3), including the deprecated top-level fields for `parameters` (FR-005). Skips a path whose element is not in `candidate`, and skips a `parameters` clear on a `NumberPool` attribute with an FR-004 warning.
  2. Sets `optional` on each attribute in `optional_keys`: to the recorded value when there is one, otherwise to the value in `before` when the attribute exists there (FR-003, research Decision 6).
  3. Builds the FR-006 warnings from `ignored`, one per field name.
  4. Builds the FR-012 warnings: for each element in `listed_elements` that exists in `before` and in `candidate`, and for each allow-listed field path of that element that is in neither `clears` nor `values_set`, one `{kind, field}` entry when the value in `candidate` is not the never-set value. For `parameters`, each field inside it is a path of its own, and a `NumberPool` attribute is skipped. The entries are grouped into one `kept_value` warning per field path.

  Step 4 reads `candidate` after steps 1 and 2, and the combined `clears` and `values_set` that `SchemaFieldClearsReader.read` returns. A value that a clear removed is therefore not reported. A `parameters` clear that the reader dropped, because a later file sets a field inside `parameters`, does not count as stating the other parameters, so each of them that holds a stored value is reported (spec Edge Cases).

## `SchemaFieldClearResult`

Frozen dataclass in `backend/infrahub/core/schema/cleared_fields.py`. What `SchemaFieldClearer.apply` returns.

| Field | Type | Meaning |
|-------|------|---------|
| `cleared` | `frozenset[SchemaPath]` | Each path that step 1 set to its never-set value: the cleared field, each field inside a cleared `parameters` (for example `parameters.regex`), and each deprecated top-level field set to `None` (FR-005) |
| `warnings` | `list[SchemaWarning]` | The FR-004, FR-006 and FR-012 warnings |

## Where the clears are applied

The clears travel next to the files, not inside them (research Decision 2):

- `SchemaLoadAPI` keeps the raw payload of its file. The load and check endpoints pass the payloads of the request, in file order, to `SchemaFieldClearsReader.read`.
- `api/schema.py::build_candidate_from_submitted_schemas` and `build_candidate_from_schemas` take the combined `SchemaFieldClears` as a required parameter.
- `SchemaCandidateBuilder.from_schema_root` takes the combined clears as a required keyword parameter. A caller without a schema file payload, such as the core schema update, passes an empty `SchemaFieldClears()`.
- `SchemaCandidateBuilder.from_schema_root` calls `apply` once, after it lays the file over a copy of the branch schema with `load_schema` and before `SchemaOperationBuilder.build` keeps the unprocessed copy of each kind, with `before` set to `branch_schema`. It passes the copy and the cleared paths to `build`.
- The builder counts a path as stated when the file states it or when it is in `cleared`, so it builds an operation that sets the field to `None` (research Decision 3).
- `SchemaCandidate` gets a `warnings: list[SchemaWarning]` field. `from_schema_root` passes the clearer's warnings on both of its returns, including the early return when the diff is empty, and `from_operations` leaves the list empty.
- The load and check endpoints add `candidate.warnings` to the `warnings` list they already build.

`SchemaBranch.load_schema` does not change.

## `ClearedValueResolver`

Component in `backend/infrahub/core/merge/` used by `MergeSchemaAnalyzer.get_candidate_schema` (research Decision 7). Takes no collaborators. `MergeSchemaAnalyzer` takes it as a required constructor parameter.

- `resolve(candidate: SchemaBranch, source: SchemaBranch, destination: SchemaBranch, common_ancestor: SchemaBranch) -> None`
  - For each kind present in `source`, `destination` and `common_ancestor`, including the generated profile and template kinds, and each allow-listed field: when `destination` equals `common_ancestor`, set `candidate` to the `source` value; when `source` equals `common_ancestor`, set it to the `destination` value; when both changed, leave the value of `update`. Revised on 2026-12-07: before, the resolver handled only the first case, so a merge put back a value that the destination cleared or changed after the source branch was created. The candidate is not processed again after `update`, so its profile and template kinds are not rebuilt from the nodes, and they copy `parameters` and the other allow-listed fields from them.
  - `parameters` is compared as one value. The deprecated top-level `regex`, `min_length` and `max_length` are resolved as separate fields, because the kinds without these fields in `parameters`, such as `URL`, still read them (revised on 2026-12-07).
  - Skips `parameters` on a `NumberPool` attribute (FR-001), as `SchemaFieldClearer` does.

`get_candidate_schema` calls it only when the hashes of the source and destination schemas differ and `has_schema_changes()` finds a schema change on the source branch (research Decision 7). The candidate it returns is also the target schema of `calculate_validations` and `calculate_source_validations`, so both the branch-view and the merge-view constraints read the cleared value.

## Stored schema change of a load that clears a field

No new record type. The operation that sets a cleared field is an `element_property` operation with `value` set to the JSON `null` and `previous_value` set to the stored value, stored as a `SchemaChangeOperation` like any other operation of the load.

## State transitions of a stored field

```text
value ──(file: null, field allow-listed)──────────────▶ never-set value
value ──(file: null, field off the allow-list)─────────▶ value, plus a warning
value ──(file: key missing, element not listed)────────▶ value
value ──(file: key missing, element listed)────────────▶ value, plus a kept_value warning
never-set value ──(file: null)─────────────────────────▶ never-set value, load reports no changes
optional: true ──(file: no `optional` key)─────────────▶ optional: true
optional: true ──(file: optional: false)───────────────▶ optional: false
```
