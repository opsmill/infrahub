# Schema Definitions

> Part of: `dev/knowledge/backend/` | Related: [Database Schema](database-schema.md), [Code Generation](code-generation.md)

Infrahub's schema is defined in Python using Pydantic models in `backend/infrahub/core/schema/definitions/`. These definitions drive code generation, GraphQL schema export, and the runtime schema registry.

## Schema Types

| Class | Purpose | Example |
|-------|---------|---------|
| `GenericSchema` | Abstract base shared by multiple node types | `CoreWebhook` |
| `NodeSchema` | Concrete instantiable node type | `CoreStandardWebhook` |
| `AttributeSchema` | Attribute on a node (scalar value) | `name`, `url`, `active` |
| `RelationshipSchema` | Relationship between nodes | `headers`, `transformation` |

`SchemaBranch.get_node()` raises `ValueError` for a generic, and `get_generic()` raises it for a node. When the kind can be a node or a generic — the target of a profile, the peer of a relationship — call `get_node_or_generic_schema()`.

## Defining a Node

Schemas live in `backend/infrahub/core/schema/definitions/core/`. Each file typically exports one or more `GenericSchema` / `NodeSchema` instances.

```python
from infrahub.core.schema.definitions.core import GenericSchema, NodeSchema
from infrahub.core.schema.attribute_schema import AttributeSchema as Attr
from infrahub.core.schema.relationship_schema import RelationshipSchema as Rel
```

A `NodeSchema` can inherit from generics via `inherit_from`:

```python
core_standard_webhook = NodeSchema(
    name="StandardWebhook",
    namespace="Core",
    inherit_from=["CoreWebhook", "CoreTaskTarget"],
    ...
)
```

## RelationshipSchema Fields

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *required* | Relationship name (lowercase, 3-64 chars) |
| `peer` | `str` | *required* | Kind of the peer object (e.g., `InfrahubKind.KEYVALUE`) |
| `kind` | `RelationshipKind` | `GENERIC` | Relationship type (see below) |
| `identifier` | `str \| None` | `None` | Names the shared relationship edge; auto-generated if omitted. Not unique within a node schema, see Direction |
| `cardinality` | `RelationshipCardinality` | `MANY` | `ONE` or `MANY` |
| `optional` | `bool` | `True` | Whether the relationship is mandatory |
| `order_weight` | `int \| None` | `None` | Frontend display ordering (lower = first) |
| `label` | `str \| None` | `None` | Human-friendly name (auto-generated if omitted) |
| `description` | `str \| None` | `None` | Short description (max 128 chars) |
| `min_count` | `int` | `0` | Minimum peers allowed |
| `max_count` | `int` | `0` | Maximum peers allowed (0 = unlimited) |
| `direction` | `RelationshipDirection` | `BIDIR` | `BIDIR`, `OUTBOUND`, or `INBOUND` |
| `branch` | `BranchSupportType \| None` | `None` | Branch support override (auto-determined from peers if omitted) |
| `on_delete` | `RelationshipDeleteBehavior \| None` | `None` | `None` (no-action) or `cascade` |
| `allow_override` | `AllowOverrideType` | `ANY` | Whether inheriting nodes can override this relationship |
| `read_only` | `bool` | `False` | Prevents user modification |
| `deprecation` | `str \| None` | `None` | Deprecation message shown to users; name the version after which the field is removed (applies to GraphQL `deprecation_reason` too). A deprecated field is always made optional; the server logs a warning each time it processes the schema, except for kinds in the restricted namespaces |
| `common_parent` | `str \| None` | `None` | Constrains peer's parent to match this object's parent |
| `common_relatives` | `list[str] \| None` | `None` | Peer relationships that must share the same set of peers |

### Cascade deletes (`on_delete`)

A relationship marked `on_delete=cascade` deletes its peers when the owner is deleted. When you build a cascade to make a node deletable, the closure must reach **every** node that holds a *mandatory* relationship pointing **into** the deleted subtree — not just the direct children. Such a mandatory referrer lives on *another* schema (e.g. `CoreRepositoryGroup.repository` is mandatory and targets the repository); if that referrer is not itself in the cascade closure, the delete still fails, because Infrahub refuses to orphan a mandatory child — even though the top-level cascade looks complete.

When wiring a new cascade, inspect every schema for a mandatory relationship that *targets* each reachable node: any such inbound referrer must either be pulled into the cascade or be reconsidered. Assert the exact cascade closure in a test so a missing (or unexpected) edge is caught.

### Relationship Kinds

| Kind | Purpose |
|------|---------|
| `GENERIC` | Standard association between nodes |
| `ATTRIBUTE` | Peer is semantically part of the parent (e.g., headers on a webhook) |
| `COMPONENT` | Triggers template generation for the peer (see [Object Templates](templates.md)) |
| `PARENT` | Marks the peer as the owning parent of this node |
| `GROUP` | Group membership |
| `HIERARCHY` | The generated `parent` / `children` pair on a hierarchical node |
| `PROFILE` | Links a node to its profile |
| `TEMPLATE` | Links an instance to the object template it came from |

### Direction

- **`BIDIR`** (default) — traversable both ways. Use when peers are different kinds.
- **`OUTBOUND`** / **`INBOUND`** — needed when the same model appears on both sides (self-referencing relationships).

Both sides of one relationship share a single `identifier`, so it is not unique within a node
schema. A hierarchical node carries two relationships under the identifier `parent__child`
(`PARENT_CHILD_IDENTIFIER` in `core/constants/schema.py`): `parent` (`OUTBOUND`, cardinality
`ONE`) and `children` (`INBOUND`, cardinality `MANY`). Both come from
`SchemaBranch.add_hierarchy_node()` and `add_hierarchy_generic()`.

`get_relationship_by_identifier()` therefore cannot resolve a hierarchy. It returns whichever side
is declared first. Use `get_relationships_by_identifier()` instead and select the side whose
`direction` equals the local relationship's `direction.neighbor_direction`.

### Branch Support Auto-Determination

When `branch=None`, the branch support is resolved from both peers' settings. If both are `AGNOSTIC`, the relationship is `AGNOSTIC`. Only override when you need explicit control.

## Attribute Requirements

All `AttributeSchema` entries must include a `description` field. This is enforced by `backend/tests/component/core/schema/test_schema_documentation.py`. Omitting `description` will cause a test failure.

The value of an attribute of kind `Any` or `JSON` can be a list or a dict, and the value of an attribute of kind `List` is a list, so code that handles attribute values of every kind must not hash them: no set, no dict key. Compare with `value is None or value == NULL_VALUE`, not `value in {None, NULL_VALUE}`.

## Read-only Attributes

`read_only=True` marks a field system-managed. Read-only attributes and relationships are excluded from the generated GraphQL `Create` / `Update` input types, so a mutation that supplies one fails at GraphQL **parse time** (`Field '<name>' is not defined by type '<Kind>UpdateInput'`) rather than at runtime; read-only relationships are additionally rejected at the relationship-mutation layer. A read-only field is therefore writable only by server-side code that constructs the node directly, never through GraphQL, REST, or a schema load. Pair it with `allow_override=AllowOverrideType.NONE` to stop an inheriting node from dropping the flag. Input-generation enforcement lives in `backend/infrahub/graphql/manager.py`; the relationship-mutation guard in `backend/infrahub/graphql/mutations/relationship.py`. `CoreAccountGroup.origin` is defined this way, combining `read_only=True` with `allow_override=AllowOverrideType.NONE`; it also sets `display=extra`, a frontend-only concern (see [the extra-field tier](../frontend/entities-structure.md#schema-driven-rendering-the-extra-field-tier)).

## Constraint Count Test

`backend/tests/component/message_bus/operations/requests/test_proposed_change.py::test_get_proposed_change_schema_integrity_constraints` contains hardcoded constraint counts. These counts change whenever schemas are added or removed because `ConstraintValidatorDeterminer` iterates all schemas in the registry and generates one `SchemaUpdateConstraintInfo` per validatable property. After schema changes, run the test to get actual counts and update the assertions.

## Runtime schema registry cache

Each worker keeps per-branch `SchemaBranch` objects cached in `registry.schema`. The codebase relies on this cache being kept up-to-date, so read the current schema of a branch via `registry.schema.get_schema_branch(name=...)` — do not add defensive `load_schema_from_db` reloads "just in case". One caveat: `get_schema_branch` silently creates an *empty* `SchemaBranch` for a name it has never seen rather than raising, so it is only valid for branches the process has loaded or registered.

In branch merge/rebase tasks, schema loads needed only for migrations (common-ancestor baseline, pre-rebase rollback schema) belong inside the `obj.has_schema_changes` guard so data-only operations skip them.

## Field Visibility and the Write / Read / Internal Models

Every schema field carries a `visibility` classification in its `extra` metadata, defined by
the `Visibility` enum in `backend/infrahub/core/constants/schema.py`. The three levels are
ordinal and nested — `write ⊆ read ⊆ internal`:

| Level | Who may see/set it | Examples |
|-------|--------------------|----------|
| `WRITE` | User may submit it on load | `name`, `namespace`, `attributes`, `relationships` |
| `READ` | Returned on `GET /api/schema` but not settable | `inherited`, `used_by`, `hierarchy`, derived `kind` |
| `INTERNAL` | Backend-only, never exposed | internal bookkeeping fields |

Fields default to `INTERNAL` unless their definition sets a higher `visibility`, so a new
field is hidden until it is deliberately classified.

### Model families

The `internal.py` definitions remain the single source of truth. `invoke backend.generate`
renders two model families from them by filtering each field on its visibility level (see
`SdkSchemaGenerator` in `tasks/backend.py`, entered through `_generate_schemas_sdk`):

- **write models** — include only `WRITE` fields and set `extra="ignore"`, so a read-only,
  internal, or unknown field in a submitted payload is dropped by pydantic itself instead of
  reaching the loaded schema. That holds at every nesting level, and the per-kind discriminated
  unions (attribute kinds, computed-attribute kinds) resolve first, so each variant keeps only
  the fields valid for it. Constrained values that *are* settable are still validated and
  rejected when out of range. No hand-written filtering step is needed at the boundary.
- **read models** — include `WRITE` and `READ` fields, describing the shape returned by
  `GET /api/schema`.

Because both families are generated from the same definitions, a field's classification is
declared once and both the write contract and the read shape follow automatically.

Item models nested in a schema list get their own family. `SectionSchema{suffix}` (the items of
`sections`) is built from `SdkSchemaGenerator.section_schema_fields`, not from `internal.py`:
`name`, `label`, `description`, `order_weight`, `collapsible` and `collapsed` through `_field`, and
`state` as an explicit `SchemaAttribute` because `_field` takes no `enum_class`. Without that `state` entry the
write contract drops `state: absent` and a reload cannot remove a section. `inherited` is in the
list with read visibility: the API returns it, and a payload that sends it gets a read-only warning.
`builtin` has read visibility too; it is true on the sections that Infrahub provides: `details`,
which processing puts first on every kind, and the `builtin_profile` and `builtin_template`
sections of generated profiles and templates. `SchemaManager` stores only the sections whose
`inherited` and `builtin` are false (`BaseNodeSchema.local_sections`), as it stores only a node's
own attributes and relationships; processing rebuilds the inherited copies from the generics and
adds Details again. The node diff and the schema export leave out the built-in sections, but the
node hash includes them, because `SchemaBranch` caches each kind by its hash.

### Reporting the fields a payload sets but the contract drops

`extra="ignore"` decides that a non-write field has no effect; it does not decide whether the
user hears about it. That split is driven by a third generated artifact,
`python_sdk/infrahub_sdk/schema/generated/contract.py`, holding the non-settable field names of
each write class:

- a name **in** the table is dropped and reported as a **warning** — a `READ`-level field, the
  `id`/`state` bookkeeping every internal schema model carries on the nested value models
  (parameters, computed attribute, extensions; on a dropdown choice only `id`), or a field
  belonging to a sibling variant of a discriminated union. These are all names a schema read
  back from Infrahub can carry, so accepting them is what keeps the read → edit → load round
  trip working. `state` on a choice is settable, because `state: absent` is how a schema file
  removes a single choice; only the write variant declares it, so the read shape leaves it out.
- a name **not** in the table is an **error**, since the only ways to produce one are a typo and
  a field that no longer exists.

The table is built by `SdkSchemaGenerator._read_only_fields` from two diffs: the read variant of
a class against its write variant, and the internal pydantic counterpart of a value model against
its generated write model. Root-level keys that `GET /api/schema` adds over the write root
(`main`, `profiles`, `templates`, `namespaces`) are listed explicitly and pinned against
`SchemaReadAPI` by a test.

Applying the table means knowing which model governs each place in the payload.
`_collect_extra_fields` in `validate.py` walks the submitted payload alongside the *validated*
write document: the validated document resolves the model at every location — including which
union member an attribute matched — so the raw keys are compared against the fields that location
actually accepts. One consequence: extra fields are reported only once the payload validates,
so a payload rejected for another reason names them on the next run.

A field whose valid values are a closed set is generated as a dedicated `(str, Enum)` class in
`python_sdk/infrahub_sdk/schema/generated/enums.py` and referenced by both families, rather than
as a bare `str` or an inline `Literal`. The allowed values therefore travel with the model, so a
client — or an agent reading the contract — can enumerate them without consulting the server.

`version` is required on the write root. The load endpoint has always required it, so the
generated model requires it too; otherwise offline validation would accept a payload the server
rejects.

### Backend → SDK dependency

The generated write/read models are rendered **into the Python SDK**, at
`python_sdk/infrahub_sdk/schema/generated/{write,read}.py`. The output is self-contained
(only `pydantic` + `typing`) so it imports with just the SDK installed — no backend, no
server. This inverts the usual direction: the backend's schema definitions are the source,
and the generator writes the artifact into the SDK submodule, where it is committed and
shipped inside the published package.

`POST /api/schema/load` enforces the write contract at the boundary by calling the SDK's
`validate_schema()` (`python_sdk/infrahub_sdk/schema/validate.py`) from the
`validate_write_contract` validator on `SchemaLoadAPI` (`backend/infrahub/api/schema.py`).
The same validator runs offline in the SDK, so a client gets the identical field-level
verdict before submitting. A rejected payload gets a standard 422 request-validation response
with one `detail` entry per violation: `loc` runs from `["body", "schemas", <index>]` down to
the offending field, `input` is the value received there and `msg` is the reason on its own.
The three map one-to-one onto the `loc`, `input` and `reason` of the SDK validator's error
details, so `infrahubctl` and any other client can name the field without parsing text.
The mapping requires the SDK error detail to expose `loc`, `input` and `reason`; bump the
`python_sdk` pointer alongside any change to that shape.

Each entry carries its reason twice, in `msg` and in `ctx.reason`, because it is built from a
message *template* whose placeholder the reason fills at render time. The template parameter is
typed as a literal, so passing the runtime reason in its place would need a type-checker
suppression the repo does not allow. The duplication is the cost of that constraint, not a
signal that consumers should read `ctx`: `msg` is the rendered reason and stays the field to
read.

After changing a field's `visibility` (or adding a field), run
`invoke backend.generate` and commit the regenerated SDK models alongside the backend
change; CI fails if the generated artifact is stale.

## Renames by previous name in a submitted schema

A node, generic, attribute or relationship lists its previous names in `migrate`
(`backend/infrahub/core/schema/migrate_entry.py`: `KindMigrateEntry` with an optional `name` and
`namespace` for nodes and generics, `ElementMigrateEntry` with a required `name` for fields). The
property is defined with `UpdateSupport.ALLOWED`, so changing it runs no migration and no
constraint check. A new schema-of-schema attribute still needs a graph migration that adds its row
to the stored schema vertices, because `Attribute.save` writes nothing for an attribute without a
stored row (Migration086 for `migrate`, Migration087 for `sections` and `section`). `core/schema_change/submitted_candidate.py::build_candidate_from_submitted_schemas`
turns the entries into the stored `id` of each renamed element before `SubmittedSchemaIdResolver`
runs, so the merge, the operations and the save see a rename by `id`:

1. `core/schema/renames/file_checker.py::SchemaRenameFileChecker` refuses the blocks that no
   lookup can make valid, such as `id` and a `migrate` list with entries on one element, two
   elements that list the same previous name, a previous name that the load also marks
   `state: absent`, a list with entries on a node's inherited field or on an extension field, and
   two files that give different lists. A file defines every field it lists on a node, so a node
   field is refused as inherited only when the stored node (found under its kind or a previous
   kind) inherits it under the new name or a previous name; a load on an instance without the node
   accepts the list. It reads each file with that file's `SchemaFieldClears`,
   because the parsed file drops a `null`, and it reads the branch schema only for the nodes of
   the files and the fields of the inherited generics, each looked up under its kind or a previous
   kind from its entries: a load keeps a stored generic field that the files leave out, unless
   they mark it `state: absent`. It runs first because the ID resolver removes an `id` copied
   from another instance, which would hide the `id` and `migrate` refusal.
2. `core/schema/renames/resolver.py::SchemaRenameResolver` looks up each previous name in
   `SchemaBranch.get_schema_element_ids`: a node or generic by kind, a field on the kind its owner
   has before the load, so owners are resolved before their fields. It reads only the entries in
   the files, never the stored ones. On one match it sets the `id` on every file definition of the
   element, returns it in `resolved_ids` and adds one `renamed` warning for the element. A
   previous name and the new name both on the branch, or two previous names, refuse the load. So
   does an entry of a node field that names a field the stored node inherits, because `migrate`
   does not move a field from a generic to a node.
   Elements whose entries match nothing and whose new name is not on the branch share one
   `migrate_not_found` warning.
3. `SubmittedSchemaIdResolver` checks the resolved copies as below. The IDs the resolver set are
   held by the branch, so it keeps them.

Both refusals are 422s raised before anything is written. The step order and where
`resolved_ids` goes next are in [Schema change candidates](schema-change-candidates.md).

## IDs in a submitted schema

A schema load and a schema check pass the submitted files through
`backend/infrahub/core/schema/submitted_ids/resolver.py::SubmittedSchemaIdResolver` before
merging them into a copy of the branch schema, which only a load then saves, so the merge and the
save only ever see IDs the branch holds. The merge pairs elements by a shared `id` (that is how a file renames an element), and the
save looks up each element's vertex by its `id`; an `id` from another instance or another branch
would otherwise reach the save and fail it. For the `id` of each node, generic, attribute and
relationship, the resolver checks, in this order:

1. If an element earlier in the load (generics, then nodes, then extensions, file by file) was
   given the same `id` and is a different
   element, the load is refused. Two elements are the same when they have the same type, the same
   target node and the same name, such as a node repeated in two files or an extension field that
   repeats a node's field. Only the later element is refused; the first is checked as below.
2. Otherwise, if the branch holds the `id` for an element of the same type on the same node (the
   node the file's node maps to by its own `id`, otherwise by kind): the `id` is kept, and a
   different name is a rename. A node without an `id`, or an extension, whose kind is the new
   kind of a node renamed by `id` anywhere in the load maps to the renamed stored node, as the
   merge applies renames first.
3. Otherwise, if the branch holds the `id` for anything else (a field of another node, the other
   field type, a generic for a node): the load is refused.
4. Otherwise, if no schema vertex has ever held the `id`, on any branch: the `id` is removed with
   a warning and the element is matched by name, so it keeps its stored ID or gets a new one.
5. Otherwise (a deleted element, or one on another branch only): an element marked `state: absent`
   is skipped with a warning, which keeps reloading a file that removed an element by `id` a
   no-op; any other element refuses the load.

The branch's IDs come from the in-memory registry (`SchemaBranch.get_schema_element_ids`); the
"ever held" lookup is one `SchemaElementIdsQuery` for all the remaining IDs, through the
`SchemaElementIdLookup` protocol. A refusal is a 422 raised before anything is written.
The warnings of this check join the response's `warnings`, typed `deprecation`; the rename
resolver adds `renamed` and `migrate_not_found`. The SDK types `SchemaWarning.type`
as `SchemaWarningType | str` and parses a type it does not know as its string, but an SDK without
that typing fails to read the response of a load that Infrahub has already applied, so a new
warning type needs `infrahubctl` and the SDK upgraded together with Infrahub. The fields of a skipped node or generic are skipped with it, unless a field repeats
an `id` given to another element, which still refuses the load. A load in which no element carries
an `id` skips the check.

## Key Locations

| Component | Path |
|-----------|------|
| Core schema definitions | `backend/infrahub/core/schema/definitions/core/` |
| Internal schema definitions | `backend/infrahub/core/schema/definitions/internal/` |
| Generated schemas (do not edit) | `backend/infrahub/core/schema/generated/` |
| `Visibility` enum | `backend/infrahub/core/constants/schema.py` |
| SDK write/read generator | `SdkSchemaGenerator` in `tasks/backend.py` |
| Generated SDK write/read models (do not edit) | `python_sdk/infrahub_sdk/schema/generated/{write,read}.py` |
| Generated non-settable field table (do not edit) | `python_sdk/infrahub_sdk/schema/generated/contract.py` |
| Offline write-contract validator | `python_sdk/infrahub_sdk/schema/validate.py` |
| Submitted schema ID checks | `backend/infrahub/core/schema/submitted_ids/` |
| Renames by previous name (`migrate`) | `backend/infrahub/core/schema/renames/` |
| RelationshipSchema class | `backend/infrahub/core/schema/relationship_schema.py` |
| AttributeSchema class | `backend/infrahub/core/schema/attribute_schema.py` |
| GenericSchema class | `backend/infrahub/core/schema/generic_schema.py` |
| NodeSchema class | `backend/infrahub/core/schema/node_schema.py` |
| SectionSchema class (a fixed-type family of `_external_internal_kind`) | `backend/infrahub/core/schema/section.py` |
| `SectionValidator` (plug-in registered in `SchemaBranch.validators`) | `backend/infrahub/core/validators/schema_branch/section_validator.py` |

## See Also

- [Code Generation](code-generation.md) — How schema definitions become generated code
- [Database Schema](database-schema.md) — How schemas map to Neo4j graph structure
- [ADR 0010](../../adr/0010-generated-user-facing-schema-contract.md) — Why the user-facing
  contract is generated into the SDK, and how submission reports the fields it does not apply
