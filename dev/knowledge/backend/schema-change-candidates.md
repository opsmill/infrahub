# Schema Change Candidates

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-causes.md](schema-change-causes.md), [schema-change-merge.md](schema-change-merge.md)

How a schema load, a schema check and a dropdown or enum mutation turn what they receive into the
operations that [Schema Changes](schema-changes.md) stores, and into the schema they save. A merge
builds the candidate of each of its steps with the same builder
([Schema Changes at Merge](schema-change-merge.md#the-plan)).

## How a load, a check and a mutation build their schema

All three build a `SchemaCandidate` (operations, processed schema, `SchemaUpdateValidationResult`)
with `SchemaCandidateBuilder`, which `factory.py::build_schema_candidate_builder` builds. The
candidate schema is the schema that `SchemaChangeApplier` builds from the operations, except when a
schema file changes nothing (see step 3 below).

A schema load, a schema check and a staging call
`core/schema_change/submitted_candidate.py::build_candidate_from_submitted_schemas` with the
files, what they state together (`clears`) and what each file states (`file_clears`). It resolves
the renames and IDs of the files in this order, and any refusal is a `SchemaNotValidError` (HTTP
422) raised before an operation is built:

- `SchemaRenameFileChecker` first checks the `migrate` blocks of the files on their own. It runs before
  the ID resolver, which would remove an `id` copied from another instance and hide the refusal of
  an element that sets both `id` and a `migrate` list with entries.
- `SchemaRenameResolver` then looks up the previous names on the branch, and returns copies of the files
  with the `id` of each renamed element set, the IDs it set (`resolved_ids`) and the `renamed` and
  `migrate_not_found` warnings.
- `SubmittedSchemaIdResolver` runs on those copies. It keeps only the IDs that the branch holds for
  the same element, removes or skips the others with a warning, or refuses the load.
- The resolved IDs join the IDs that the payload walk read from the files, in
  `SchemaFieldClears.stored_ids`. The walk reads the raw payload, which has no `id` for an element
  renamed by `migrate`, and the clearer finds the stored element of each path through
  `stored_ids`. Without the resolved IDs, the clearer would look a renamed element up by its new
  name and find nothing, so it would not keep the stored `optional` of the attribute and would
  return no `kept_value` warning for it.

Both resolvers are described in *Renames by previous name in a submitted schema* and *IDs in a
submitted schema* in `schema-definitions.md`. `SubmittedSchemaCandidate` returns the warnings of the
ID resolver and of the rename resolver, which the load, the check and the staging add to their
warnings in that order. The function then calls `from_schema_root` through
`build_candidate_from_schemas` of the same module:

1. When the file gives a kind of the branch schema an ID that the branch schema does not hold, it
   raises `SchemaNotFoundError` before any operation is built. Laying that file over the branch
   schema would replace the kind whole, which no operation states. A load or a check does not
   reach this error, because the resolver has already removed or refused such an ID; it guards the
   other callers of `from_schema_root`.
2. When the file renames a kind and states a kind without an ID under the old name of that kind,
   it raises `SchemaNameReusedError` (HTTP 422) before any operation is built. Laying the file over
   the branch schema (`SchemaBranch.load_schema`) and saving the schema
   (`SchemaManager.update_schema_to_db`, which saves generics before nodes and, within each, added
   kinds before changed kinds) both find a kind without an ID by its name. Depending on the order
   of the two kinds in the file, the new kind is merged into the renamed kind and lost, or it
   overwrites the stored row of the renamed kind.
3. The candidate builder lays the merged file over a copy of the branch schema with
   `LaidOverSchema.lay_over`, which the difference builder of a rebase also uses, and runs
   `SchemaFieldClearer` on it, which clears each allow-listed field that the file sets to `null`
   and each `migrate` list that it sets to `null` or `[]`, except `parameters` on a `NumberPool` attribute, which it ignores with an `ignored_value` warning,
   and sets `optional` from the file or, for an existing attribute, from the stored value; the
   candidate builder keeps its warnings for `SchemaCandidate.warnings` (see
   [schema-load.md](schema-load.md)). `SchemaOperationBuilder` then reads the stated kinds from the
   copy, so the copy must not have been processed yet (the builder raises a `ValueError` when
   `SchemaBranch.is_processed` is true; `process()` sets that flag when it starts, because its steps change the kinds before validation can raise, copies and `to_dict_schema_object` keep it,
   and `load_schema()` clears it, even for a file with no kind; `set()` and `delete()` leave it as it is), processes it, diffs it against the branch
   schema, and keeps each path of that diff that the file states as an operation. A file states the fields its model has as set, so `SchemaRoot.merge` and
   `SchemaRoot.duplicate`, which the check of submitted IDs uses, dump the files with `exclude_unset`:
   a field that no file states stays unset and gives no operation. The operation builder counts
   each path that the clearer cleared as stated, so it gives an operation.
   That processed copy is the direct-load schema. When its diff is empty, the file gives no operation,
   and `from_schema_root` returns the direct-load schema as the candidate without steps 4 to 6:
   applying no operation would rebuild the branch schema, which the direct-load schema equals. A
   core schema update with no change to the core schema, and a load of an unchanged file, therefore
   process the schema once. A renamed kind gives one
   `node_rename` operation that sets its name and namespace together, so the kind never passes
   through a kind between the two. The operations of removed kinds come first, then those of
   changed kinds, then the `node_add` operations. Within a kind, the renames of attributes and
   relationships come before the additions, so an added relationship can take a name that a rename
   frees. A changed element is matched to the file's element by ID first, because before
   processing a node can hold an element inherited from a generic beside its own element of the
   same name. An added relationship, alone or in an added kind, holds the identifier that processing
   generated from the names of its kind and its peer when the file states none or sets it to null, because the edges of
   the relationship carry that identifier, and a merge that applies the addition under a later name of
   its kind would otherwise generate another one.
4. When the operations free an attribute name of a kind, or a kind, and give it to another owner
   in the same load, the builder raises `SchemaNameReusedError` (HTTP 422) before any operation is
   applied. A name is freed by a rename or a removal, and taken by a rename or an add. An attribute
   name that a generic frees or takes counts for every kind that inherits from the generic
   (`used_by`). The data migration of the generic's attribute skips the kinds that define their own
   attribute with that name, so counting those kinds changes no verdict. The exception is a load
   that replaces a kind's own attribute with the inherited one of the same name: that load gets no
   data migration for the kind, so its nodes would keep the old attribute's values, and it is
   refused. The data migrations of attribute renames, adds and removals find attributes by name, and
   those of kind renames find nodes by the label of the kind. The phases run removals, then renames,
   then additions (see [The order of the migrations](schema-change-recording.md#the-order-of-the-migrations)), but all the
   renames of a load run in one phase, so a chain or a swap of names in one load can reach the wrong
   attribute or node. The refusal also covers a name that a removal or a rename frees and an
   addition takes, although the phase order would apply such a load correctly. The message tells
   the user to load the changes in separate steps. Relationship names are not refused, and neither
   is a name that moves between an attribute and a relationship: the data of a relationship is
   keyed by its identifier, which a load cannot change (`UpdateSupport.NOT_SUPPORTED`), and a
   relationship rename has no data migration. Chained and swapped relationship renames therefore
   load.
   After that check, when a generic renames an attribute to a name that a kind inheriting the
   attribute uses for its own attribute, the builder raises `SchemaInheritedNameTakenError`
   (HTTP 422) before any operation is applied. The kind uses the name when it defines that
   attribute before the load, or when the same load adds that attribute to the kind or renames an
   attribute of the kind to it. The rename of the generic's attribute reaches every kind that
   inherits it, so each node of such a kind would get two attributes with that name. The message
   names the kind. When the kind owns the attribute before the load, it tells the user to rename
   or remove that attribute in a separate load. When the kind gets the name in the same load, it
   tells the user to use a different name for one of the two attributes. A
   kind that defines its own copy of the renamed attribute is not checked, because the rename skips
   it. A kind that the same load removes is not checked either: the node removal runs before the
   rename and deletes the nodes, the profile nodes and the template nodes of the removed kind, so
   the rename does not select them. A kind that the same load takes out of the generic is still
   checked, because the `node.inherit_from.update` check refuses that load anyway.
   A load that also frees the name on the kind still raises `SchemaNameReusedError`, because the
   check of reused names runs first. When the two attributes have different attribute kinds,
   processing the direct-load schema in step 3 already refuses the file.
5. The applier applies the operations to a copy of the branch schema and processes it. An element
   operation names its element by its name before the load. While a chain or a swap of renames
   runs, two elements of a kind can share a name; the applier then picks the element that no
   earlier operation renamed, tracking renamed elements by ID. After the last operation, a rename
   that leaves two elements of a kind with the same name raises
   `SchemaOperationTargetExistsError`. `FieldNameChanges` then rewrites the path properties of
   each kind (`SCHEMA_PATH_PROPERTIES`: `uniqueness_constraints`, `human_friendly_id`,
   `display_labels`, `order_by` and `default_filter`) to the names after the load, except the ones
   that a `node_property` operation set. A value that an operation set already uses the names
   after the load, as the direct load keeps a value that the file states over the rewritten one.
   So the builder makes a `node_property` operation for each path property that the file states,
   unless the branch value, both as it is and rewritten, equals the file's value.
6. `SchemaCandidateComparer` compares the applied schema with the direct-load schema, kind by kind,
   without the IDs of the kinds and of their attributes and relationships: saving a schema gives a
   new kind or element a database ID whatever ID the file set, and the operations hold no ID.

`SchemaBranch.diff` skips a kind that both schemas store under the same hash, so the diff of step 3
and the diff that the validation of the candidate reads trust the hash stored for each kind. Code that changes a kind therefore
changes a copy (`SchemaBranch.get(..., duplicate=True)`) and stores it with `SchemaBranch.set`. A node
read with `duplicate=False` and changed in place keeps the hash it was stored under, so the diff, and
with it the operations, the migrations and the save of a load, miss that change.

`SchemaBranch.process_inheritance` also trusts the stored hashes. At the end of each run it records,
for each node that inherits, the hash of the node and the hashes of its generics, and
`SchemaBranch.duplicate` and `SchemaBranch.duplicate_with_own_cache` carry the record to the copy. A
later run skips the copy, the inheritance and the store of a node while all these hashes are
unchanged. It still validates the node against each generic and, unless the namespace of the node is
`Internal`, lists it in the `used_by` of its generics, as it does for a node it does not skip. A
generic changed in place keeps its hash, so the nodes that inherit from it miss that change too.

The hash of a kind leaves out `source_attribute_id`, the ID of the generic's attribute that an
inherited attribute comes from. `NodeInheritanceHandler` finds a renamed attribute of a generic
through that ID only, and a generic's attribute has no ID until it is saved, so a candidate built
before the save holds inherited attributes without it. Two places set it afterwards:

- `SchemaManager.update_schema_to_db` saves generics before nodes, and sets the ID on a copy of each
  node before it saves the node.
- `SchemaBranch.set` keeps the copy already cached under a hash. When the copy it is given holds a
  `source_attribute_id` that the cached copy lacks, it replaces the cached copy with a duplicate of
  it that has that ID. It does not change a `source_attribute_id` that the cached copy already holds.

When the applier refuses an operation, raises a `ValueError` (a malformed operation, or an applied
schema that processing refuses), or a kind differs, the builder raises
`SchemaOperationsRebuildError` (HTTP 422), whose message says that the error is in Infrahub, not in
the file, and names the kinds. It is not a 5XX, because the SDK retries those and the same file always
gives the same result. For a `ValueError` it names every kind that the operations name. The
same file laid over the branch schema was already processed without an error, so such a `ValueError` comes
from the operations, and it does not reach the API as `SchemaNotValidError` (HTTP 422). The load saves nothing, and the check returns the same error. A load
that changes the schema therefore processes it twice. A file that gives a new kind, or a new attribute or
relationship of an existing kind, an ID loads as if it gave none.

A dropdown or enum mutation (`graphql/mutations/schema.py::apply_attribute_property_change`) reads
the list of the attribute, validates the change and builds the new list inside the schema lock. It
builds one `element_property` operation on `choices` or `enum` that sets the whole list, with the
list it read as the previous value, and calls `from_operations`, which applies it without a
comparison.

The applier raises `SchemaOperationTargetNotFoundError` for an operation whose kind, attribute or
relationship the schema does not have, and `SchemaOperationTargetExistsError` (HTTP 422) for an add
whose kind, attribute or relationship the schema already has.

## Every load checks its operations

Because every load and check of a file that changes the schema compares the applied schema with the
direct-load schema, every test that loads a schema fails when the operations miss a change of the
file. No setting or test fixture
turns the comparison off, and a server or task worker in a container compares the same way.
