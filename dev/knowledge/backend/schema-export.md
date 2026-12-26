# Schema Export

> Part of: `dev/knowledge/backend/` | Related: [schema-definitions.md](schema-definitions.md),
> [code-generation.md](code-generation.md), [display-labels-and-hfid.md](display-labels-and-hfid.md)

How `GET /api/schema/export` builds a schema file from the stored schema of a branch, and why its output
looks the way it does. The user documentation is `docs/docs/schema/export.mdx`.

The endpoint is `backend/infrahub/api/schema.py::export_schema`. It hands the request to
`backend/infrahub/schema/export/runner.py::SchemaExportRunner`, which runs
`backend/infrahub/schema/export/exporter.py::SchemaExporter` in a thread. The response model is
`backend/infrahub/schema/export/models.py::SchemaExportDocument`, a subclass of the SDK
`InfrahubSchemaWrite`, so a document that validates as a response also validates as a load payload.

## The runner runs the export in a thread pool of its own

A `BRIEF` export processes the schema once or more, which took 1.1 to 1.6 seconds for `models/base/` in local
runs once the processed core schema was built. A `FULL` export processes it only when a stored node or generic
holds a generated relationship: once, plus once more after each pass that adds generated relationships (see
below), which took about 0.5 seconds for `models/base/`.

`server.py::app_initialization` builds one `SchemaExportRunner` per API worker with
`runner.py::build_schema_export_runner` and stores it on `app.state`; the route reads it through
`api/schema.py::get_schema_export_runner`, and `server.py::shutdown` stops its pool. The runner takes the
registry, not its `SchemaManager`, because migrations and test fixtures replace the manager after startup.

The runner runs each export in a `ThreadPoolExecutor` of `SCHEMA_EXPORT_MAX_CONCURRENT` (2) threads that only
exports use, so the API worker keeps answering other requests and at most two exports run at the same time.
Further requests wait for one of `SCHEMA_EXPORT_MAX_CONCURRENT` slots, an `asyncio.Semaphore`, before the
runner copies the branch schema, so a waiting request holds no copy. The copy stays on the event loop because
a schema refresh changes the registry's schema branch and its cache there. The limit exists because nothing
else bounds the exports: the admission middleware does not shed `/api/schema` paths (`EXCLUDED_PATHS` in
`api/admission/middleware.py`). An export that has started runs to the end when its request is cancelled,
because the pool cannot stop a running thread, so a cancelled request keeps its slot until its export ends. An
export whose request is cancelled while it waits for a slot never runs, and `shutdown` cancels the requests
that wait for one. The runner runs the export in a copy of the request's
`contextvars`, so the thread logs with the request's log context, as `asyncio.to_thread` would.

The export still slows down the other requests of the worker while it runs, because the thread holds the
interpreter lock while it runs Python code. Measured with `BRIEF` exports of `models/base/` and the test
variation schemas on Python 3.12: with no export running, an `asyncio` timer that wakes every 1 ms waited
0.06 ms per `await` (median); with one export running, 5.1 ms (median) and up to 200 ms; with two, 5.1 ms
(median) and up to 244 ms. The design stays because few export requests are expected.

The thread reads `SchemaBranch.duplicate_with_own_cache()` of the registry's branch schema, taken on the event
loop. A copy made with `duplicate()` would share the registry's cache dict, and
`SchemaManager.purge_inactive_branches` deletes the hashes no active branch uses from that dict when a schema
change reaches this worker, so a running export could no longer read a kind it started with.

An export of a branch with no user-defined nodes or generics returns the empty document without processing
the core schema.

The processed core schema is built once per process (`exporter.py::copy_core_schema_baseline`), and each pass
loads into `SchemaBranch.duplicate_with_own_cache()` of it, which takes about 1 ms instead of about 0.6 s for
a new build. The copy shares the cached schema objects, because processing replaces an object it changes
rather than changing it in place, but it has its own cache dict and kind lists, so a pass never adds to the
shared schema. `SchemaBranch.duplicate()` would share the cache dict, and every export would grow it.

## A namespace the export cannot select returns 404

`SchemaExporter.export` checks `namespaces` before any work and raises
`backend/infrahub/exceptions.py::SchemaNamespaceNotFoundError` (HTTP 404) for each namespace that does not
exist on the branch or is restricted. Each error names its namespace in `extensions.namespace`, through
`Error.error_extensions`. Infrahub's catch-all route answers an unknown `/api` URL with a 404 in the same
envelope (`backend/infrahub/api/__init__.py::not_found`), so clients recognize the namespace error by that
field, not by the status or the message. A namespace that exists but holds only kinds Infrahub defines, such
as `Ipam` on an instance with no user kinds in it, returns an empty document.

## A field's visibility decides whether the export can write it

The export writes only the fields of the generated SDK write models (`NodeSchemaWrite`,
`GenericSchemaWrite`, the `AttributeSchemaWrite` union, `RelationshipSchemaWrite` and the
attribute-parameter write models in `infrahub_sdk/schema/generated/write.py`). The exporter validates a
`model_dump()` of each stored element against its write model, and the write models ignore extra fields.

The write models are generated from the schema definitions: a field is in them when its definition has
`Visibility.WRITE` (`backend/infrahub/core/constants/schema.py::Visibility`). So:

- A new field with `WRITE` visibility reaches the export with no change to the exporter.
- A field that belongs to the source instance only, such as `parameters.number_pool_id`, gets `READ`
  visibility. Do not add an export rule to leave it out.

On top of that, both modes remove:

- `id` and `state` on every node, generic, attribute, relationship and dropdown choice
  (`exporter.py::INSTANCE_FIELDS`). A stored element is always `present`, so `state` gives no information.
  The backend `DropdownChoice` has no `state` at all, so without this rule the write model's default would be
  written on every choice.
- Nodes and generics in `RESTRICTED_NAMESPACES`, which also removes profile and template schemas.
- Nodes and generics whose kind the core schema definitions define (`internal_schema`, `core_models`,
  `deprecated_models`), whatever their namespace: `exporter.py::CORE_SCHEMA_KINDS`. Today this adds
  `IpamNamespace`, which is in the unrestricted `Ipam` namespace. The set is read from the definitions, so a
  kind Infrahub adds later in an unrestricted namespace is left out too. A change or an extension the
  schema owner made to one of these kinds is not exported, with no warning.
- Attributes and relationships with `inherited: true` on a node. They are written on the generic only.
- The six relationships processing adds, identified by kind, name and identifier
  (`exporter.py::GENERATED_RELATIONSHIPS`), unless processing does not give them again as stored (see the next
  section). A relationship the schema owner defined with kind `Group`, `Profile`, `Hierarchy` or `Template`
  but another name or identifier is always exported. A unit test fails when processing adds a relationship of
  these kinds that the set does not hold. The schema does not record whether processing added a relationship,
  so the set is kept by hand.

`migrate` on nodes, generics, attributes and relationships has `WRITE` visibility and the
`keep_in_export` mark, so both `BRIEF` and `FULL` write the stored entries. A `None` list is left out as
any other unset value is, and a load stores `None` for `migrate: []`, so an element without entries
writes no `migrate` key. Processing copies the entries of a generic's field to the nodes that inherit it,
and the entries of a node's attributes to its profile and template schemas. The rules above leave those copies out,
because inherited fields and the restricted namespaces are not exported, so a loaded export stores the
entries only on the elements that held them. Keep the copies out: a node-level `migrate` on an
inherited field refuses the load.

Deprecated forms are converted, not removed, by `exporter.py::convert_deprecated_attribute_fields`: top-level
`regex`, `min_length` and `max_length` move under `parameters` when the parameters model of the kind has the
field (Text and TextArea have all three, List has only `regex`, so List keeps top-level `min_length` and
`max_length`), and NumberPool `start_range` and `end_range` become one `ranges` entry.

Loaded back into the source instance, an export of a NumberPool attribute stored with `start_range` and
`end_range` is a schema update: the stored parameters change to `ranges`, the hash changes and the workers sync
the new schema. Pools do not change, because the pool sync compares the effective ranges, which are the same in
both forms (`schema_number_pool_synchronizer.py::_update_pool_from_schema`). Top-level `regex`, `min_length` and
`max_length` give no update, because processing stores them both at the top level and under `parameters`, so
both forms load to the same stored values.

Attributes and relationships are written sorted by `order_weight`, then by name, because a schema read back
from the database does not keep the order in which they were loaded. Nodes and generics are sorted by kind.

## A generated relationship is written when processing gives it other values

A schema owner can write a relationship with the kind, name and identifier of a generated one, for example
`parent` with `optional: true` and a label of their own. A load keeps those values while the parent kind stays
the same: processing adds `parent`, `children`, `member_of_groups` and `subscriber_of_groups` only when the
element has no relationship with that name. It changes the peer of an existing `parent` or `children` when the
node names another kind on that side, and calculates `optional` and `min_count` of `parent` again when that peer
changes or when the node inherits `parent` from its generic. On `profiles` and `object_template`, processing sets
the fields it generates and keeps the others. The stored schema does not record who wrote the relationship,
so the exporter compares instead:

- `SchemaExporter._build_full_document` keeps the stored relationships that match a generated one aside, out
  of the document.
- After processing (each `BRIEF` or `FULL` pass), `_changed_generated_relationships` compares each of
  them with the relationship of the same name in the processed schema. One that differs, or that processing
  does not add at all, is added to the document.
- A relationship whose `order_weight` alone differs is added only when no other relationship differs, because
  processing gives a generated relationship the next free order weight. Without this rule, a missing `parent`
  would shift the order weight of `children` and the export would write `children` too.
- In `BRIEF`, the relationship is added to the candidate without its optional fields, except `direction`,
  which `parent` and `children` need because they share an identifier. The next passes put back each field
  that still differs. Generated relationships are compared only on a pass that put back no other field,
  because their derived values, such as `order_weight`, depend on the rest of the candidate.
- In `FULL`, the relationship is added with every field, and the pass repeats until it adds none. When the
  `FULL` document fails to load, the export returns it without these relationships and logs a warning.

Every stored field is compared. On an instance created by an earlier Infrahub release, a stored generated
relationship can hold a value that processing no longer gives, for example the `optional` and `min_count`
that release 1.1.6 changed on `parent`. The export then writes that relationship, which keeps the behavior of the
source instance on the target.

## How `BRIEF` decides which values to leave out

`FULL` is the document described above. `BRIEF` starts from it and leaves out every value that processing
produces again on load. It does not use a list of derived fields; it asks processing
(`SchemaExporter._reduce`):

1. Build a candidate from the `FULL` document with every optional field removed, except the fields a node
   takes from its generic (see the last section), the fields marked `keep_in_export`, and the attribute and
   relationship lists. The fields in `exporter.py::FULL_MODE_ONLY_FIELDS` are removed in every case.
2. Load the candidate into a copy of the core-only schema, the schema of an empty instance
   (`copy_core_schema_baseline` in the route), and run `SchemaBranch.process`, as a schema load does. When
   processing raises `ValueError`, `ValidationError`, `SchemaNotFoundError` or `AttributePathParsingError`, the
   export logs a warning and returns what a `FULL` export returns, generated relationships included, without
   the fields in `FULL_MODE_ONLY_FIELDS`.
3. Compare every write-visible field of each processed element with the stored element, both normalized
   by `normalize_element_for_comparison` (IDs dropped, deprecated forms converted). The fields in
   `FULL_MODE_ONLY_FIELDS` are not compared, so they are never put back and their absence logs no warning.
   An empty field that the database stores with a default, today `include_in_menu`, is compared as that
   default (`exporter.py::ELEMENT_DATABASE_DEFAULTS`). Processing leaves the field empty, while a schema read
   back from the database holds the default, so a `BRIEF` export writes `include_in_menu` only when it is
   `false`, unless the export falls back to the `FULL` values.
4. Copy each differing field that the candidate does not hold back from the `FULL` document.
5. When step 4 copied no field, add each generated relationship that processing gives other values (see the
   previous section).
6. Repeat from step 2 while the previous pass copied a field or added a relationship.

`FULL_MODE_ONLY_FIELDS` holds the deprecated node and generic fields that `BRIEF` never writes, today
`default_filter`. Processing sets and changes `default_filter`: a node takes it from its generic
(`NodeInheritanceHandler.inherit_from_interface`), and a renamed attribute renames it, so the stored value is
not always one the schema owner wrote. This is the one case where a `BRIEF` export does not load to the same schema: on the target,
a node has no `default_filter` unless it takes one from a generic that Infrahub defines and does not export,
such as `BuiltinIPPrefix`. The round-trip tests therefore leave these fields out of the `BRIEF` comparison
(`tests/helpers/schema/export_variations.py::comparable_elements`).

The candidate is a dict at every step, so the final document's set fields are the keys the loop kept. The
route serializes with `response_model_exclude_unset=True`; without that, every write-model default would
come back. `infrahubctl schema export` writes the JSON body it received, not the SDK models, so the files
also keep a field that a newer server returns and the SDK's write models do not declare. Before it writes a
file, the CLI passes the YAML through `format_schema_text`, the function of `infrahubctl schema format`, with
no option set: the file gets the `---` marker, the `yaml-language-server` header and the key order of that
command. The CLI renders every file before it writes any, so when the function raises `FormatError` for a file
whose values would change, the CLI prints the error, writes no file and exits with code 1.

In two cases the loop returns a document instead of failing the request. Any other error the loop raises
fails the request.

- When processing a candidate raises `ValueError`, `ValidationError`, `SchemaNotFoundError` or
  `AttributePathParsingError`, the exporter logs the warning
  `A schema export candidate failed validation, the export holds every value instead` with the branch and the
  error, and returns the `FULL` document without the fields in `FULL_MODE_ONLY_FIELDS`.
- When differences remain that writing more values cannot remove (the candidate already holds the `FULL`
  value of each), the exporter returns the candidate and logs the warning
  `The schema export loads to values that differ from the stored schema` with each kind, element and field.
  This happens when the stored schema is not what current processing produces, for example a schema stored
  by an earlier release.

### Finding out why a value is or is not in a `BRIEF` export

A value is in a `BRIEF` export only when the loop put it back, or when step 1 kept it. Run the export with
`INFRAHUB_LOG_LEVEL=DEBUG`:

- `Schema export put back a value that processing changes` is logged once per field put back, with `kind`,
  `element` (the attribute or relationship name, `None` for a field of the node itself) and `field` (an attribute parameter
  is `parameters.<name>`).
- `Schema export built` gives the branch, mode, number of passes and duration.

A value that is absent and not in the debug log is one processing derived to the same value.

### `BRIEF` output follows schema processing

Because the loop asks processing, the `BRIEF` output of the same stored schema can change between releases
with no change to the exporter, for example when processing starts deriving a value it did not derive
before. The export still loads to the same schema, apart from `FULL_MODE_ONLY_FIELDS`. Do not treat a text difference between two exports made
on different releases as a defect on its own.

## Fields kept unless they hold their default: `keep_in_export`

A candidate without some optional fields fails validation, which sends the export to the `FULL` fallback.
This holds for fields processing never sets, such as `inherit_from`, and for fields it derives, such as a
relationship `identifier` (`SchemaBranch.generate_identifiers`) or an attribute `unique` (set from
`uniqueness_constraints`). Without `inherit_from`, a `human_friendly_id` that names an inherited relationship
no longer validates. These fields are marked in the schema definitions, next to
`visibility`, with `"keep_in_export": True` in the `extra` of the field
(`backend/infrahub/core/schema/definitions/internal.py::ExtraField`). The mark never reaches the database.

| Element | Marked fields |
|---------|---------------|
| Node | `inherit_from`, `migrate` |
| Generic | `migrate` |
| Attribute | `read_only`, `choices`, `unique`, `migrate` |
| Relationship | `identifier`, `cardinality`, `optional`, `migrate` |

The fields other than `inherit_from` were marked because a `BRIEF` export of `models/base/` reached the
fallback without them. A marked field is still removed when its value equals the write-model default,
because a load sets the same default (`exporter.py::_removable_fields`). Stored relationship identifiers are
never empty, so `BRIEF` writes every relationship `identifier`.

`uv run invoke backend.generate` writes the marked fields into `KEEP_IN_EXPORT_FIELDS` in
`python_sdk/infrahub_sdk/schema/generated/contract.py`, keyed by write model name, and the exporter reads that
constant. To mark a field, set the key in `internal.py` and regenerate; never add a list of fields to the
exporter.

A field that needs the mark and does not have it shows in CI as a failure of
`backend/tests/unit/schema/export/test_brief_mode.py::test_brief_export_loads_to_the_same_schema_without_the_fallback`,
which exports all variation schemas merged into one schema and asserts that the export logs no fallback or
difference warning. The variation schemas use distinct kinds and namespaces
(`test_variation_schemas.py::test_variation_schemas_have_distinct_kinds_and_namespaces`), and each one is
loaded and processed alone in `test_variation_schemas.py`. A new write
field cannot skip that test: `backend/tests/unit/schema/export/test_field_coverage.py` fails until a variation
schema in `backend/tests/helpers/schema/export_variations.py` sets the field, or the field's table entry
records why none is needed.

## A derived value can be written next to its source

Accept a `BRIEF` export that writes a derived value next to its source; do not add a second removal pass.
Step 1 removes a derived value and the value it is derived from together. After processing, both differ, so
both are put back, and the loop does not try to remove them again. Example: an attribute loaded with
`default_value: active` and no `optional` is stored with `optional: true`, which processing derives from the
default value, and `BRIEF` writes both. The export still loads to the same schema, because every value it
writes is the stored value, but it can be longer than the files the schema owner wrote. Removing the pair
again would cost one processing per attempt, and the order of the attempts would decide which value of the
pair stays.

A derived value whose source is marked `keep_in_export` is not in this case. `unique` is marked, so the
candidate keeps `unique: true`, processing derives the `human_friendly_id` and `uniqueness_constraints` again,
and `BRIEF` leaves them out.

## Properties a node keeps from its generic

Processing copies a fixed set of node properties from the first generic in `inherit_from` that sets them, to
a node that has no value of its own. The set is
`backend/infrahub/core/schema/node_inheritance_handler.py::PROPERTIES_INHERITED_FROM_GENERIC`, which both the
inheritance handler and the exporter read:

- `human_friendly_id`
- `display_label`
- `display_labels`
- `default_filter`
- `menu_placement`
- `uniqueness_constraints`
- `icon`
- `order_by`

The stored schema cannot tell a value the node took from its generic from the same value written on the node.
So on a node with `inherit_from`, `BRIEF` keeps each of these properties whose value equals the stored value of
the first generic that sets it (`SchemaExporter._pinned_properties`). A property whose value differs from the
generic's, for example `uniqueness_constraints` that processing extended with the node's own unique attribute,
goes through the loop like any other field. A property added to the constant is kept with no change to the
exporter.

`default_filter` is the exception: it is in `FULL_MODE_ONLY_FIELDS`, so `BRIEF` removes it even when it is
pinned.

Consequence: a load of the export also writes the deprecated `display_labels`, and in `FULL` `default_filter`,
on each node that took them from a generic, so the load gives a deprecation warning for each of those nodes.
