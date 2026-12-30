# Creating Graph Migrations

> Part of: `dev/guides/backend/` | Related: [Database Schema](../../knowledge/backend/database-schema.md), [Query Pattern](../../knowledge/backend/query-pattern.md), [Backend Checklist](../../guidelines/backend/checklist.md)

Step-by-step guide for adding a new graph migration that transforms existing Neo4j data during upgrade.

## When to Create a Migration

Create a migration when you need to:

- Modify node/relationship properties or labels
- Drop or replace an index, or add or remove a constraint (adding an index needs no migration: the API server creates every declared index when it starts — see [Database Indexes](../../knowledge/backend/database-indexes.md))
- Normalize stored values to a new format
- Backfill data after a schema change
- Clean up orphaned or malformed data

Schema definition changes that can be resolved by normal schema migrations (renames, type changes) do not need a graph migration.

When a bug's root cause is a migration that failed to materialize or transform data (e.g. on an
inheritance change), fix the migration layer — do not compensate by lazily repairing state in
runtime paths like `Node.save()`, even when that is the smaller diff. A runtime repair leaves the
stored data wrong for every path that doesn't go through it, and the repair code itself runs after
validation hooks that the normal write path relies on.

## Migration Types

Choose the right base class in `backend/infrahub/core/migrations/shared.py`:

- **`GraphMigration`** — Runs a fixed list of `Query` classes in sequence. Use when transformations can be expressed purely in Cypher.
- **`ArbitraryMigration`** — Implements a custom `execute()` method. Use when you need Python logic (e.g., JSON parsing, conditional branching, batching decisions driven by fetched data).
- **`InternalSchemaMigration`** — Modifies internal schema definitions. Rarely used directly.

`SchemaMigration` is a separate family under `backend/infrahub/core/migrations/schema/`, registered in `MIGRATION_MAP` and selected by the schema diff rather than by `GRAPH_VERSION`. Steps 1-3 below do not apply to it, but the retry rule does. A new `MIGRATION_MAP` class sets `phase`, and overrides `get_changed_kinds` when it changes vertices that hold the data of kinds other than those `SchemaBranch.get_dependent_kinds` gives for its path kind, as a relationship removal does with the Relationship vertices it shares with its peer: outside the kind update phase, which runs one migration at a time, migrations of one phase whose changed kinds do not overlap run at the same time. Shared `AttributeValue` vertices and the vertices of the migration's own attribute do not count (see [Recording a Schema Change — The order of the migrations](../../knowledge/backend/schema-change-recording.md#the-order-of-the-migrations)). It also needs a case in `backend/tests/component/core/migrations/schema/test_migration_second_run.py`, which runs the migration twice on one branch; `test_every_migration_class_has_a_second_run_case` fails until it has one. It also needs a test in `backend/tests/component/core/migrations/schema/test_migration_count_changes.py` that counts its changes on data it changes, named in `COUNT_CASES`; `test_every_migration_class_has_a_count_case` fails until it has one.

Every `SchemaMigration` query inherits `backend/infrahub/core/migrations/query/selection.py::MigrationSelectionQuery` through `MigrationBaseQuery`. Put the Cypher that selects the nodes in `render_selection()`: the match on the kinds and every active-state check. The selection ends with the selected node in scope, under the name in `selected_node` (`active_node` unless the query sets another). The write then inserts that selection, so `count_changes()` counts, per kind, exactly the nodes the write runs on. Nodes of other kinds that the write changes as a side effect are not counted. Keep write-only steps, such as a `MERGE` that creates shared vertices, out of the selection.

`SchemaMigration.count_changes()` counts the queries that `build_queries()` returns, and by default those are the classes of `get_queries_to_run()`, which returns `queries`. A migration that overrides only `execute()` therefore reports counts for queries that it does not run. Keep the count in step with the write:

- A query whose write deletes values, such as attribute values, relationship peers or whole nodes, sets `deleted_item` to the variable of its selection that holds what it deletes, so that `count_changes()` also counts the deleted items of each kind. A query without it reports a deleted count of 0. `NodeRemoveMigration`, `NodeAttributeRemoveMigration` and `NodeRelationshipRemoveMigration` are examples.
- A migration whose `execute()` skips some queries under a condition, such as a property that did not change, overrides `get_queries_to_run()` to return only the queries that it runs for that input, as `NodeAttributeAddMigration` and `AttributeKindUpdateMigration` do.
- A migration whose `execute()` runs nested migrations, or builds its queries from data it reads, overrides `build_queries()` to return the queries of those nested migrations, as `NodeKindUpdateMigration`, `NodeUniquenessConstraintsUpdateMigration` and `NodeRelationshipRemoveMigration` do.

Read the schema of a kind other than the migration's own from `MigrationInput.get_new_schema_branch()`, never from `db.schema` or the registry: a migration can run on a branch whose schema in memory does not hold the kinds of the schemas it is given. The migration's own kind is in `previous_node_schema` and `new_node_schema`. `backend/tests/component/core/migrations/schema/test_migration_given_schema.py` runs each `MIGRATION_MAP` entry for such a kind, and `test_every_migration_has_a_case_with_a_kind_that_only_its_given_schemas_hold` fails until a new entry has a case. The number pool path of `NodeAttributeAddMigration` is the exception: it still reads the schema of the branch to give a number to each existing node.

Open the selection with `render_node_match()`, not a hand-written `MATCH`, so that the caller's node scope (`MigrationInput.node_ids`) applies. Without a scope it renders a `MATCH` on the kinds; with one it adds `USING INDEX SEEK` on `Node(uuid)`, so the query starts from a seek on the `node_uuid` index instead of a scan of the kinds. The scope applies to profile and template nodes too: the selection includes a profile or template node only when its ID is in the scope. A write can still change a node outside the scope as a side effect, such as the peer of a removed relationship.

## Migrations run at the current timestamp

Each caller supplies `MigrationInput.at` for its operation: the graph upgrade and branch-version runner use a fresh timestamp, while rebases derive it from the diff timestamp and schema-migration batches forward `message.at`. Keep `from <= $at` predicates and historical-`at` tests whenever the migration query is time-scoped.

## Steps

### Step 1: Create the Migration File

Place the file at `backend/infrahub/core/migrations/graph/m{NNN}_{descriptive_name}.py` where `{NNN}` is the next sequential number (check existing files for the highest).

The file **must** contain a class named `Migration{NNN}` matching the number — `discovery.py` auto-registers it via naming convention.

```python
from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.migrations.shared import ArbitraryMigration, MigrationInput, MigrationResult, get_migration_console

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

console = get_migration_console()


class Migration070(ArbitraryMigration):
    """Short description of what this migration does."""

    name: str = "070_index_hfid_values"
    minimum_version: int = 69

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:  # noqa: ARG002
        return MigrationResult()

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        db = migration_input.db
        try:
            # migration logic
            ...
        except Exception as exc:
            return MigrationResult(errors=[str(exc)])
        return MigrationResult()
```

Set `minimum_version` to the current `GRAPH_VERSION` (the migration runs when upgrading from that version).

**Transient database errors.** `SchemaMigration` and `GraphMigration` own their transaction and carry `retry_db_transaction`, so a transient error (a deadlock, or an entity a concurrent migration removed) is replayed on a fresh transaction with backoff and jitter instead of failing the migration; their inner query loops let those errors propagate to the transaction owner. This matters because, outside the kind update phase, which runs one migration at a time, schema path migrations of one phase run at the same time when their changed kinds do not overlap, and their writes can still meet other writes on the same vertices. The catch-all `except` shown above belongs to `ArbitraryMigration`/`execute` overrides that run serially during upgrade and record every error as a failed `MigrationResult`; if you override `execute` to own a transaction on a concurrent path, add `retry_db_transaction` and do not catch retriable errors inside the transaction. See [Database Schema — Transaction Retry](../../knowledge/backend/database-schema.md#transaction-retry).

**Overriding `execute` discards the decorator.** A `SchemaMigration` subclass that overrides `execute` to open its own transaction must reapply `@retry_db_transaction(name="schema_migration")` — `node_relationship_remove.py` is the worked example. A subclass that only guards a condition and then delegates to `super().execute(...)` is already covered by the base and must not add it again, or the two retries nest.

### Step 2: Bump `GRAPH_VERSION`

Update `backend/infrahub/core/graph/__init__.py`:

```python
GRAPH_VERSION = 70  # Match the new migration number
```

### Step 3: Batching Large Datasets

Migrations can touch millions of nodes. Always batch to avoid memory exhaustion and long-held transactions.

**Python-side batching** (when transformations require Python logic):

```python
update_batch_size: int = 1000

async def _transform(self, db: InfrahubDatabase) -> None:
    offset = 0
    while True:
        results = await db.execute_query(
            query=FETCH_QUERY, params={"offset": offset, "limit": self.update_batch_size}
        )
        if not results:
            break

        updates = [build_update(r) for r in results if needs_update(r)]
        if updates:
            await db.execute_query(query=APPLY_QUERY, params={"updates": updates})

        offset += self.update_batch_size
```

**Cypher-side batching** (when the whole transformation is expressible in Cypher):

```cypher
MATCH (n:SomeNode)
WHERE <filter>
CALL (n) {
    SET n.new_prop = value
} IN TRANSACTIONS OF 1000 ROWS
```

`CALL ... IN TRANSACTIONS` requires the `MATCH` to be outside the subquery — move all matching up front.

Size batches by the unit that actually bounds transaction memory. `IN TRANSACTIONS OF n ROWS`
counts input rows, so when one row fans out to an unbounded set of edges or attributes (deleting a
node deletes everything attached to it), the per-transaction cost is unbounded no matter how small
`n` is. Batch over the fan-out unit where possible, and cap a fan-out-prone batch with
`min(configured_size, ceiling)` rather than inheriting `query_size_limit` unchanged.

**Pitfall — don't carry candidate ids across phases in application memory.** A multi-phase migration (phase 1 computes candidate node/edge ids, phase 2 acts on them — e.g. deleting orphans or restoring metadata for what phase 1 touched) must not hold those candidates in a Python list to drive the later phase. A crash between phases loses that in-memory list, and a resumed run can no longer tell what still needs cleanup. Keep candidate selection and its dependent cleanup database-side: re-derive candidates by the same filter inside the same `CALL ... IN TRANSACTIONS` pass as the write that produces them, rather than collecting ids in Python. Distinct logical phases (e.g. reopening edges vs. deleting edges) can and should stay as separate passes when planner or transaction-memory limits require it — each pass just needs to clean up after its own candidates rather than depending on ids collected by an earlier pass. See [Merge Failure Recovery](../../knowledge/backend/merge-failure-recovery.md) for a worked example.

**Pitfall — one bad item must not hide the rest.** An `ArbitraryMigration` that owns its `execute`
and iterates independent items (branches, nodes, kinds) as auto-commit statements wraps each item in
its own `try`, collects per-item failures into `MigrationResult.errors`, and keeps going —
`m075_finish_deleting_branches.py` is the house example. A single `try` around the loop aborts on the
first failure, reports one error, and leaves the state of every remaining item unknown — on re-run
the operator cannot tell what was reclaimed and what was never attempted.

This does not extend to `GraphMigration` and `SchemaMigration`: their `execute` wraps the work in
`db.start_transaction()`, and a failed statement aborts that transaction, so catching per item and
continuing inside it cannot work. There, let the error reach the transaction owner.

### Step 4: Beware of Shared Nodes

Some nodes in the graph are de-duplicated via `MERGE` (e.g., `AttributeValue` on `value` + `is_default`). Multiple relationships from different parents can point to the same node. Before modifying a node's properties or labels, verify it isn't shared — or create a new node and transfer the relevant edges. See [Database Schema — AttributeValue](../../knowledge/backend/database-schema.md) for details.

### Step 5: Idempotency

Every migration must be safe to run twice. After a successful run, a second run should be a no-op.

- Check preconditions inside the query (e.g., `WHERE NOT n:AlreadyProcessed`)
- Skip Python transformations when `new_value == raw_value`

### Step 6: Validate What the Migration Changes

When `validate_migration` counts the rows that are left, select them with the same `MATCH` and `WHERE` as the write. A wider count finds rows that the migration never touches, so validation fails on every run and the upgrade stops. Share the pattern in one constant, as `m077_delete_orphaned_account_children.py` does with `ACTIVE_NODES_WITHOUT_ACCOUNT`.

```cypher
// ❌ The write skips a node without an IS_PART_OF edge, but the validation counts it
MATCH (n:CoreExample)-[:IS_PART_OF]->(:Root) DETACH DELETE n   // write
MATCH (n:CoreExample) RETURN count(n)                          // validation
```

### Step 7: Write a Component Test

Create `backend/tests/component/core/migrations/graph/test_{NNN}_{name}.py`.

Prefer inserting test data with `Node.init()` / `Node.new()` / `Node.save()` so the graph state matches what production code produces. Use raw Cypher only when you need to set up intentionally malformed or legacy data that the normal API wouldn't create.

Run the migration, verify the post-state, and include an idempotency check (run the migration twice and verify the result is unchanged).

### Step 8: Verify the Build

Run the graph version test:

```bash
uv run pytest backend/tests/unit/core/graph/test_graph_version.py
```

This verifies `GRAPH_VERSION` matches the last migration number and that `minimum_version` is set correctly.

## Renumbering a Migration After a Rebase

If the base branch gained a migration with your number, keep the base branch's migration and move
yours to the next free number. Git often merges the clash without a conflict, because the file
names differ and an identical `GRAPH_VERSION` bump merges cleanly, so it shows up only as
`ImportError: Duplicate migration number` when the migrations load.

1. `git mv` the migration (file or package) and its component test to the new number.
2. Rename the class to `Migration{NNN}`, update the number in its `name`, and set
   `minimum_version` to the new number minus one.
3. `git grep` the old number and update every hit: a package's `__init__.py` re-exports the
   class, and tests and docs name the migration by its number.
4. Set `GRAPH_VERSION` to the new number and rerun
   `uv run pytest backend/tests/unit/core/graph/test_graph_version.py`.

## See Also

- [Database Schema](../../knowledge/backend/database-schema.md) — Graph structure, edge properties, temporal/branch rules
- [Query Pattern](../../knowledge/backend/query-pattern.md) — Branch-aware edge resolution, Cypher shadowing rules
- [Backend Checklist](../../guidelines/backend/checklist.md) — Pre-merge checks for backend features
