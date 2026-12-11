# Data Model: Rename schema elements by previous name with a `migrate` block

**Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

## Stored schema property `migrate`

Defined in `backend/infrahub/core/schema/definitions/internal.py` on `node_schema`,
`generic_schema`, `attribute_schema` and `relationship_schema`, then generated into
`backend/infrahub/core/schema/generated/`.

| Holder | Type | Default | `update` | `visibility` | `keep_in_export` |
|--------|------|---------|----------|--------------|------------------|
| Node, generic | `list[KindMigrateEntry] \| None` | `None` | `allowed` | `write` | `True` |
| Attribute, relationship | `list[ElementMigrateEntry] \| None` | `None` | `allowed` | `write` | `True` |

- `None` means no entries. A load never stores `[]`: the clearer turns `[]` into `None`
  (research Decision 4).
- Node extensions (`extensions.nodes`) have no node-level `migrate`. The write contract accepts
  `migrate` on their attributes and relationships, because they share the write models, and the
  file check refuses it (research Decision 7).
- Stored in Neo4j as a `List` attribute of the `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and
  `SchemaRelationship` vertices, added by graph migration `m085` (research Decision 9).

## `KindMigrateEntry`

`backend/infrahub/core/schema/migrate_entry.py`. Frozen Pydantic model, not a `HashableModel`.

| Field | Type | Rule |
|-------|------|------|
| `name` | `str \| None` | Previous name; the definition's `name` when left out |
| `namespace` | `str \| None` | Previous namespace; the definition's `namespace` when left out |

- At least one field is set (file check).
- `namespace` is not a restricted namespace (file check).
- The previous kind is `namespace + name` after the defaults; it differs from the element's new
  kind (file check).
- Ordering: `(namespace or "", name or "")`, used by the schema hash.

## `ElementMigrateEntry`

Same module and model base.

| Field | Type | Rule |
|-------|------|------|
| `name` | `str` | Previous attribute or relationship name; differs from the element's new name |

## How a load changes the stored list (FR-013)

| Key in the file | Payload walk records | Stored list after the load |
|-----------------|----------------------|----------------------------|
| Absent | nothing | Unchanged; no `kept_value` warning |
| `migrate:` with no value, read by the SDK | nothing (the SDK drops the key) | Unchanged |
| `migrate: null` or `migrate: ~` | clear | `None` |
| `migrate: []` | clear | `None` |
| `migrate: [a, b]` | value set | `[a, b]`; entries not listed are removed |

A change to the list alone gives a `node_property` or `element_property` operation and no migration
or constraint check (FR-023).

## In-memory records of a load

### `SchemaRenameResolution`

`backend/infrahub/core/schema/renames/resolver.py`. Frozen dataclass returned by
`SchemaRenameResolver.resolve(branch_schema, schemas)`.

| Field | Type | Content |
|-------|------|---------|
| `schemas` | `list[SchemaRoot]` | Copies of the files, with `id` set on each matched element and every definition of it |
| `resolved_ids` | `dict[SchemaPath, str]` | The `id` set per element, keyed by path type, kind in the file and field name, as `SchemaFieldClears.stored_ids` is |
| `warnings` | `list[SchemaWarning]` | One `renamed` per renamed element, and at most one `migrate_not_found` that lists every element whose entries match nothing |
| `errors` | `list[str]` | FR-007 errors |

### `SchemaRenameFileChecker`

`backend/infrahub/core/schema/renames/file_checker.py`. Entry method
`check(branch_schema, schemas, file_clears) -> list[str]`, returning the FR-008 errors.
`file_clears` holds one `SchemaFieldClears` per file, in the order of `schemas`, from
`SchemaFieldClearsReader.read_files`, because the parsed `SchemaRoot` drops a `null` (research
Decision 7). Reads no database and no raw payload.

Two lists with the same entries in a different order count as the same list.

### `SchemaFieldClears` (existing)

No new field. `stored_ids` gains the resolved IDs before the clearer runs (research Decision 6).
`SchemaFieldClearsReader` gains `read_files(payloads) -> list[SchemaFieldClears]`, one result per
file, which `read` combines (research Decision 7).

### `SubmittedSchemaCandidate` (existing, `api/schema.py`)

Gains `rename_warnings: list[SchemaWarning]`.

## Warning types

`SchemaWarningType` gains two values, in the backend and the SDK:

| Value | Meaning |
|-------|---------|
| `renamed` | Information: the element was renamed from a previous name |
| `migrate_not_found` | Warning: no entry matched and the new name does not exist; the element is created |

The SDK types `SchemaWarning.type` as `SchemaWarningType | str`, so it accepts any other string as
an unknown type (FR-019).

## State of an element across loads of one file

```text
previous name exists, new name does not   -> renamed (message "renamed")
new name exists, previous names do not     -> not renamed (no message); entries stored on the first load
neither exists                             -> created (message "migrate_not_found")
both exist, or two previous names exist    -> load refused (FR-007)
```

After the first load renames or creates the element, every later load of the same file is in the
second state and changes nothing, because the entries are already stored.
