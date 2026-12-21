# The Staged Schema View

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [schema-change-apply.md](schema-change-apply.md), [schema-changes.md](schema-changes.md), [message-bus.md](message-bus.md)

The staged schema change of a branch and its impact are described in [Staged Schema
Changes](schema-change-staging.md). The code of the view is in
`backend/infrahub/core/schema_change/staging/`.

## What the view returns

`GET /api/schema`, `GET /api/schema/summary` and `GET /api/schema/{schema_kind}` take `staged=true`
to describe the schema that the staged schema change of the branch would produce, in the response
model of the call without it and with the same access rule: a reader without an account can call
them when anonymous read access is on. The `InfrahubSchemaChange` GraphQL query needs a logged-in
account because the history holds error text that can include a database exception
(`dev/specs/ifc-3614-store-schema-changes/spec.md`, decision 3); the view returns no error text of
the history.
`staging/staged_schema.py::StagedSchemaProvider.get` gives them that schema:

- It reads the stored `schema_hash` of the branch, the stored `schema_hash` of the default branch and
  the ID of the staged schema change of the branch in one statement
  (`SchemaChangeStagedVersionQuery`), on every request. A branch with no staged schema change raises
  `StagedSchemaChangeNotFoundError` (404), whose message ends with the next step: stage schema files,
  or read the schema without `staged`. That read, and a read that finds no branch, drop the entry of
  the branch from the cache.
- It returns the cached schema when the entry of the branch was built from the same two hashes and
  the same ID, so a request never serves a replaced, discarded or applied change, even when this
  process missed the broadcast below. The hash of the default branch is part of the check because
  processing reads the schema of the default branch, for example to find a number pool.
- Otherwise it reads the staged schema change, then the schemas of the branch and of the default
  branch through `BranchSchemaReader.read_with_own_cache`, which copies each schema with
  `SchemaBranch.duplicate_with_own_cache` under the schema lock of the process, in the same step as
  the read. A refresh of the registry changes its schemas in place, and
  `SchemaManager.purge_inactive_branches` deletes from the registry's node cache every node that no
  branch of the registry uses, so the view never works on the registry's own objects.
- `StagedOperationChecker` checks the operations and processes the result once, and returns that
  schema when it finds no problem. The checker of the view processes with `SavedSchemaProcessor`,
  which first deletes every kind marked absent, stored kinds included; the calculation of the impact
  keeps `SchemaBranchProcessor`. Processing alone keeps a removed kind that has an ID, because the
  apply deletes it when it saves the schema. The view is therefore the schema that the endpoints
  return after the apply, but for the IDs, the order of the elements of a kind and for a removed
  kind read alone (last item below): a kind, attribute or relationship that the change adds has no
  ID. `id` is part of the hash of a kind, which leaves out only `attributes` and `relationships`, so
  the hash of an added kind, the hash of a kind that gains an attribute or relationship, and the
  `main` hash of the branch differ from those after the apply. The order of `attributes` and
  `relationships` can differ too: the applier appends an element that the change adds to its
  section. After the apply, the process that ran the update keeps the order of its candidate, while
  another process reads the kind from the database again, and `SchemaManager.load_schema_from_db`
  returns its elements in no fixed order: two reads of the same stored kind can list them
  differently. The hash of a kind adds the hashes of its elements sorted by name, so the order
  changes no hash, and the view does not sort them, because no order matches every process. Because
  the view processes the schema without the removed kinds, a node that still inherits from a removed
  generic is a schema error of the view, as of the impact and the apply, but the view reports that
  the generic is missing.
- The build reads the staged schema change through
  `staging/apply_gate.py::StagedApplyGate.refuse_unfinished_apply`, so while an apply of it runs or
  after one stopped, it raises `StagedSchemaChangeApplyUnfinishedError` (422), as a staging or a
  discard does ([the states](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped)).
  The apply saves the schema of the branch before it marks the change applied, so the operations
  would otherwise be applied a second time and every one of them would be reported as invalid. An
  entry built before the apply changed the schema of the branch still matches the version and is
  returned.
- An invalid operation or a schema error raises `StagedSchemaChangeInvalidError` (422), with one
  entry of `errors` for each invalid operation, whose extensions hold its position, reason and
  `current_value`, or with the schema error. Each message ends with the next step: stage the file
  again against the current schema of the branch, or discard the staged schema change. The refusal
  (`StagedSchemaRefusal`, which holds the invalid operations or the schema error rather than the
  error, because raising one stored error again adds to its traceback) becomes the branch's entry,
  under the hashes and the ID it was built from, so a repeated request raises it again without a
  build. Before it stores or raises the refusal, the provider calls `refuse_unfinished_apply` and
  reads the version again, because an apply, a discard or a staging during the build can make its
  operations not fit. An apply can start after the first call of the gate and save the schema of the
  branch before the build reads it, while the change is still staged: the second call raises
  `StagedSchemaChangeApplyUnfinishedError` and stores nothing, so the process does not keep a
  refusal under the hash that the apply saved. A change that is no longer staged gives the 404, and
  a change that a staging replaced is built once more, which raises its own 422 when its operations
  do not fit either.
- `SchemaBranch.purge_unused_cache_entries` then deletes from the node cache of the copy every node
  that none of its kinds uses, so an entry does not hold the node cache of every branch.
- A kind that the staged schema does not have, a removed kind included, gives the 422 that the call
  without `staged` gives for an unknown kind. Without `staged`, `SchemaManager.get` reads a kind that
  the branch lacks from the default branch, so after the apply `GET /api/schema/{schema_kind}` on a
  branch other than the default branch returns the default branch's definition of a removed kind
  when the default branch has it, where `staged=true` gave 422.

## The cache of each process and its broadcast

Each process keeps at most one entry for each branch, in
`staging/staged_schema_cache.py::StagedSchemaCache`, a process-global that
`staging/staged_schema_cache_registry.py::get_staged_schema_cache` builds on first use. The cache has
no size limit: a newer build replaces the entry of its branch, and the entry is dropped when the
branch holds another staged schema change or none (below). A first request processes the schema
once, in the operation check; a later request with the same hashes and ID returns the entry.

The broadcast `RefreshRegistryStagedSchema` (`refresh.registry.staged_schema`, under the
`refresh.registry.*` binding of every API server and task worker) drops the entry of a branch in
every process, the one that sends it included. Every event after which a branch holds another staged
schema change, or none, sends it in its `get_messages`. Unlike the other `refresh.registry.*`
handlers, its handler does not skip a message of its own process, because dropping an entry sends
nothing and so cannot cause a loop ([Broadcast Messages](message-bus.md#broadcast-messages)). The
broadcast only frees memory: a lost broadcast, or an event that cannot be sent, leaves an entry that
the check of the hashes and the ID never serves.
