# Schema Load: Nulls, Missing Keys and `optional`

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [merge-schema-checks.md](merge-schema-checks.md), [git-sync.md](git-sync.md)

How a schema load combines the files with the stored schema when a file sets a field to `null`,
leaves out a key, or leaves out `optional`, and how a merge, a rebase and the proposed-change check keep
a value that the source branch cleared.

## Where a `null` is lost

Record a `null` from the raw request payload, never from the parsed schema. A load lays each file over
the branch schema with `HashableModel.update`, which skips every `None`, and
`SchemaLoadAPI.internal_schema` is dumped with `exclude_none`, so a `null` and a missing key reach
`SchemaRoot` as the same thing. The field validators of `SchemaRoot` also turn `parameters: null` into
an empty parameters object, the same value as `parameters: {}`.

`SchemaLoadAPI.validate_write_contract` therefore keeps the raw dict as `SchemaLoadAPI.payload` after
the write contract has accepted it. The load and check endpoints pass the payloads of the request to
`SchemaFieldClearsReader.read_files`, which returns one `SchemaFieldClears` per file, and combine them
with `SchemaFieldClearsReader.combine`: the combined result goes to the clearer, and the per-file
results go to the rename file check, which has to tell a `null` in one file from a list in another
(see *Renames by previous name in a submitted schema* in
[schema-definitions.md](schema-definitions.md)).

## Where an empty key is dropped

The SDK drops a key with no value, such as `parameters:`, when it reads a schema file as YAML,
because the server cannot: YAML reads both `parameters:` and `parameters: null` as `None`, and the
load request is JSON, where both are `null`. Only the YAML node tells them apart. An empty key is a
plain scalar with the null tag and the value `''`. A written `null`, `Null`, `NULL` or `~` keeps its
text. `infrahub_sdk.yaml.SchemaLoader`, the loader of `SchemaFile`, leaves out each such mapping key at
every depth, including keys copied in by a YAML merge key (`<<:`), so the key reaches the server as a
missing key. When the key is an allow-listed field with a stored value, the load keeps that value and
returns a `kept_value` warning. `infrahubctl schema load`, `schema check`, `validate schema`,
`protocols --schemas` and `InfrahubRepositoryIntegrator.import_schema_files` all read through
`SchemaFile`. A JSON request or a dict passed to `client.schema.load` has no empty key, so a `null`
there always clears an allow-listed field. `infrahubctl schema format` writes a written null with its
original text and an empty value as empty. Its check compares the file before and after formatting
with `SchemaLoader`, so it refuses a change between the two forms.

## The payload walk

`core/schema/cleared_fields.py::SchemaFieldClearsReader` reads the keys of each node, generic and
node extension, of their attributes and relationships, and the keys directly inside `parameters`. A
`null` deeper than that, such as `start: null` in a number pool range, is not recorded and keeps its
meaning. It skips the read-only keys of the write contract (`READ_ONLY_FIELDS` in the SDK), which get
their own warning. It records:

- `clears`: each `null` on an allow-listed field (`CLEARABLE_FIELDS`): `parameters`, each field inside
  it, `default_value`, `computed_attribute` and `enum` on an attribute, `common_parent` on a
  relationship; and each `null` or `[]` on a list field that a file replaces as a whole
  (`REPLACED_LIST_FIELDS`), which is `migrate` on a node, generic, attribute and relationship. A
  node-level clear path has the kind and the property name and no field name
- `ignored`: each `null` on any other key, including the deprecated top-level `regex`, `min_length`
  and `max_length`. A node extension replaces no list: a `null` on `migrate` of one of its fields
  is recorded here, a list or `[]` there is not recorded, and neither reaches the path of the node of
  the same kind. The file check refuses `migrate` on an extension field
- `values_set`: each allow-listed or replaced list field set to a value; a value on a deprecated
  top-level field counts as the field of the same name inside `parameters`
- `listed_elements`: each attribute and relationship the file lists
- `stored_ids`: the `id` that the file gives a node, generic, attribute or relationship
- `optional_keys`: the `optional` value of each attribute, or `None` when the key is missing. The value
  is converted to a bool as the load converts it, so `"false"`, `"no"` and `0` are recorded as `False`

It skips an attribute or relationship with `state: absent`, because the load removes it and no stored
value is left to keep or clear.

`SchemaFieldClearsReader.combine` (and `read`, which calls it) combines the records of the files in request order into one
`SchemaFieldClears`: a value in a later file drops an earlier file's `null` on the same path (a
later field inside `parameters` drops an earlier `parameters: null`), and the last file that has an
`optional` key decides.

## The clearer

`SchemaCandidateBuilder` takes a `SchemaFieldClearer`, and `from_schema_root` calls it once, after laying
the merged file over a copy of the branch schema and before `SchemaOperationBuilder.build` reads the
unprocessed copy of each kind and processes the copy. The clear runs before processing because
processing copies attribute values to the generated profile and template kinds and to the kinds that
inherit a generic. `SchemaFieldClearer.apply` changes only that copy, never the branch schema:

- It sets each cleared field to the value of a field that was never set: `parameters` becomes the
  default parameters object of the attribute kind and also sets the deprecated top-level fields to
  `None`, and every other field becomes `None`. A cleared field inside `parameters` that has a
  deprecated top-level twin clears the twin too, because processing copies the top-level value back
  into an empty parameter.
- It skips a path whose kind or element is not in the copy, and a `parameters` path on a `NumberPool`
  attribute, which gives an `ignored_value` warning naming the attribute: clearing them would change
  the pool, because `number_pool_id` cannot be updated and `ranges: null` means one range up to the
  largest supported number.
- It sets `optional` on each listed attribute (see the next section).
- It returns the warnings and the set of cleared paths, which holds each parameter and deprecated field
  of a cleared `parameters`.

The candidate builder passes the cleared paths to `SchemaOperationBuilder.build`, which counts a
cleared path as stated, so it builds an operation that sets the field to `None`.
Without that operation the applied schema keeps the old value, the comparison with the direct-load
schema fails, and the load fails with `SchemaOperationsRebuildError` (see *Every load checks its
operations* in [schema-change-candidates.md](schema-change-candidates.md)). A cleared path carries the kind and element
names of the file and no ID.

The warnings are `ignored_value` (one per field name, for each `ignored` path) and `kept_value` (one
per field path, for each listed attribute or relationship that existed before the load and holds a value for an allow-listed path that no file states, except the `parameters` of a `NumberPool` attribute). An attribute that a later file of
the same load removes with `state: absent` gives no `kept_value` warning, because laying that file over
the copy removes the element. Neither does an attribute or relationship of a node or generic that the
load removes with `state: absent`: the reader still records the elements the file lists under it, so
the clearer keeps their stored `optional` values and the load makes no operation on them, and the
clearer skips them when it builds the `kept_value` warnings. The candidate builder keeps the warnings of the clearer, and
`SchemaCandidate.warnings` returns them on both returns of `from_schema_root`, because a file whose only effect is a warning
changes nothing and takes the early return. A Git repository sync
(`InfrahubRepositoryIntegrator.import_schema_files`) logs each warning of the response, except the
read-only field warnings that its own validation already logged.

A `null` on a generic's attribute reaches every node that inherits the attribute, because processing
copies the generic's attribute to those nodes on every load. Profile and template schemas are generated from the node, so a
clear on the node reaches them.

## `migrate`: a list replaced as a whole

A `migrate` list in a file replaces the stored list, which `HashableModel.update` already does for a
list value. `migrate: null` and `migrate: []` both remove the stored list, on all four holders, and
store `None`: the walk records `[]` as a clear, and `SchemaFieldClearer.apply` sets `migrate` to `None`
on the node, generic, attribute or relationship of each such path and returns the path in the cleared
set. One stored value for "no entries" keeps a `[]` and a `null` equal and lets the export leave the
key out. `SchemaOperationBuilder` counts a node-level cleared path as stated, as it does for an element,
so the cleared list becomes an operation that sets `None`, which the applier replays and a merge of the
branch applies.

`migrate` is in `REPLACED_LIST_FIELDS`, not in `CLEARABLE_FIELDS`. A file that leaves out `migrate`
keeps the stored list with no warning, because `SchemaFieldClearer._kept_field_paths` and the merge's
`ClearedValueResolver` read only `CLEARABLE_FIELDS`: listing `migrate` there would return a
`kept_value` warning on every load that leaves out the key, and add a resolver entry for a property
that has no constraint check. A `migrate:` key with no value is dropped by the SDK like any other
empty key (see *Where an empty key is dropped*), so it keeps the list too.

## The `optional` rule

A missing `optional` key on an attribute keeps the stored value; only `optional: false` makes an
attribute required. A missing key loads as `optional: false`, and processing sets `optional: true` on
every attribute with a default value, so without the rule clearing `default_value` would make the
attribute required. The clearer sets `optional` from the file when the key is present, and from
the branch schema before the load when it is missing. It finds the attribute in that schema by the `id`
the file gives the attribute or its node, so a rename by `id` keeps the stored value, and otherwise by
name. The `kept_value` warnings find the stored element the same way. A new attribute without the key keeps the value
the load gives it.

`infrahubctl schema format --strip-defaults` keeps `optional: false` on attributes for the same
reason. The schema export (`schema/export/exporter.py`) writes `optional: false` in the `FULL` mode
and leaves it out in the `BRIEF` mode, as it leaves out every value that a load into an empty
instance derives again, so only a `FULL` export keeps a required attribute required on an instance
that already has the attribute as optional. The export writes no `null` in either mode
(`_export_element` dumps with `exclude_none`), so it never carries a clear to another instance.

## Cleared values in a merge

A merge does not build a candidate schema. It applies the stored schema changes of the branch to the
schema of the default branch (see [schema-change-merge.md](schema-change-merge.md)), and the schema
change of a load that cleared a field holds an `element_property` operation that sets the field to
`None`. When the default branch changed the same field since the branch was created, the diff holds a
conflict on the property of the `SchemaAttribute` or `SchemaRelationship` vertex, and `ConflictDecider`
refuses the merge until a proposed change selects a branch for that conflict. A clear written without
a schema load, which records no schema change, does not reach the default branch.

## Cleared values in the rebase and the proposed-change check

`SchemaBranch.update` keeps the destination's value wherever the source holds `None`, so a candidate
built from it loses a value cleared on the source branch.
`MergeSchemaAnalyzer.get_candidate_schema` builds the candidate with
`SchemaBranch.update`, then, when the schemas differ, loads the common-ancestor schema (the
destination's schema at the source branch's `branched_from`) and passes it to
`core/merge/cleared_value_resolver.py::ClearedValueResolver`.

The resolver gives each allow-listed field of the candidate the value of the only branch that
changed it since the source branch was created, for each attribute and relationship present in all
three schemas: the source's value when the destination's value equals the common ancestor's, and the
destination's value when the source's value does. `SchemaBranch.update` alone loses both: it keeps
the destination's value where the source cleared one, and puts back the source's old value where
the destination cleared or changed one. A field that both branches changed keeps the value of
`SchemaBranch.update`, and the data diff reports the conflict. The resolver compares and copies
`parameters` as one value, and resolves the deprecated top-level `regex`, `min_length` and
`max_length` as separate fields, because a `URL` attribute and the other kinds without these fields
in `parameters` still read them, and processing copies a top-level value back into `parameters`.
It leaves out `parameters` on a `NumberPool` attribute.

The analyzer runs the resolver when the hashes of the source and destination schemas differ and
`MergeSchemaAnalyzer.has_schema_changes()` finds a schema change on the source branch, for the rebase
(`core/branch/tasks.py::rebase_branch`) and the proposed-change check
(`run_proposed_change_schema_integrity_check`) alike. Only a branch that changed its schema can hold a
cleared value. The hash comparison needs no query and skips the diff query when the schemas are equal.
A branch that changed no schema does not load the common-ancestor schema, even when the destination's
schema changed since the branch was created.

When the schemas differ and the source branch's schema changes cannot be read, or the source branch
changed its schema and the common-ancestor schema cannot be read,
`get_candidate_schema` raises the error, so a rebase stops before it checks or writes anything. It does not continue without the
resolver after a transient error, which would drop the branch's clear. The proposed-change check
calls `get_candidate_schema_for_check` instead: it catches `ValueError`, `ValidationError`,
`SchemaNotFoundError`, `DatabaseError` and `QueryTimeoutError`, logs a warning naming the source
branch and the destination branch, and continues with the destination's values, because a check
changes nothing.
