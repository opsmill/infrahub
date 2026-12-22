# Contract: `TemplateFingerprintRepository` and carry-over

Internal contract. Nothing here is exposed through GraphQL, REST or the web interface. See [data-model.md](../data-model.md) for the record and [research.md](../research.md) Decisions 2, 3, 8, 9 and 10.

## Repository

`TemplateFingerprintRepository(db: InfrahubDatabase)`. Each method runs one Query class. Every query names the `TemplateFingerprint` label and uses parameters only (Principles V and VI).

| Method | Query shape | Notes |
|---|---|---|
| `get_by_family(family) -> list[RecordedFingerprint]` | `MATCH (f:TemplateFingerprint {family: $family}) RETURN f.branch, f.kind, f.fingerprint` | Returns only the three properties. Result read through a frozen dataclass `get_data()` |
| `upsert(records: list[RecordedFingerprint]) -> tuple[str, ...]` | `UNWIND $records AS r OPTIONAL MATCH (b:Branch {name: r.branch}) WHERE b.status <> 'DELETING' WITH r, b ORDER BY r.branch, r.kind SET b._template_fingerprint_lock = TRUE REMOVE b._template_fingerprint_lock WITH r, b WITH r, b IS NOT NULL AND coalesce(b.status <> 'DELETING', FALSE) AS writable FOREACH (_ IN CASE WHEN writable THEN [1] ELSE [] END \| MERGE (f:TemplateFingerprint {family: r.family, branch: r.branch, kind: r.kind}) ON CREATE SET f.uuid = r.uuid SET f.fingerprint = r.fingerprint) RETURN collect(DISTINCT CASE WHEN NOT writable THEN r.branch END)` | One query for all records. No-op on an empty list. A record whose branch has no `Branch` vertex or is being deleted is not written (research Decision 10). The `WHERE` on the match leaves out a `Branch` vertex that is being deleted, so a branch created again under the name of one whose deletion is unfinished is written and not reported as skipped; the status check after the lock still covers a deletion that starts while the write waits. The `SET`/`REMOVE` pair takes the write lock of the `Branch` vertex, so the status read waits for a deletion that has started; the query orders the records by branch before it takes the locks, so concurrent writes cannot deadlock. Returns the skipped branches, sorted, so the caller can log them |
| `insert_missing(records: list[RecordedFingerprint]) -> InsertMissingResult` | Same branch check, with `ON CREATE SET f.uuid = r.uuid, f.fingerprint = r.fingerprint` only | Used by the carry-over and the first-start seed; never overwrites. Returns the number created and the skipped branches |
| `delete(keys: list[FingerprintKey]) -> None` | `UNWIND $keys AS k MATCH (f:TemplateFingerprint {family: k.family, branch: k.branch, kind: k.kind}) DETACH DELETE f` | One query |
| `delete_for_branch(branch: str) -> None` | `MATCH (f:TemplateFingerprint {branch: $branch_name}) DETACH DELETE f` | One query, every family. Called only by `BranchDataDeleter`, which takes the repository as its `template_fingerprint_deleter` collaborator |

The records of a deleted branch are removed through the repository: `BranchDataDeleter` takes a `TemplateFingerprintRecordDeleter` (the repository, in production) and calls its `delete_for_branch` with the branch's other data, as it does for the schema change records. The branch lock of the write queries orders a write with the deletion, and a delete that resumes after an interruption runs every step again, so it also removes the records.

Every writer, including callers of `insert_missing`, holds the family lock from the read that determines the write until commit or rollback. Branch deletion is the delete-only exception.

## Collector

`TemplateFingerprintCollector(schema_branches)` takes the schema branches to read, by branch name: the default branch and the branches that own their schema. `schema/storage/branches.py::RegistrySchemaBranches.in_scope()` reads them from `registry.schema` for `registry.default_branch` and the branches of `registry.get_altered_schema_branches()` whose `graph_version` equals `GRAPH_VERSION`; a branch waiting for its upgrade rebase is left out, because its stored schema predates the migrations and caching it makes the next `load_schema` of that branch load incrementally on top of it: the first-start seed calls it directly, and the global upgrade gets them from `StoredSchemaLoader.load`, which calls it once the stored schemas are loaded. `collect(family) -> SchemaFingerprints` reads `get_template_nodes()` of the family from each given schema branch, and takes `get_hash()` of each entry. No database or task manager access.

## Carry-over

`PlaceholderFingerprintRecorder(repository, parser)` with `record_missing(automations: Sequence[Automation], schemas: Sequence[SchemaFingerprints]) -> int`. It computes the branches in scope of each family once from `schemas`, and passes them to `PlaceholderAutomationParser.parse(automation, in_scope) -> RecordedFingerprint | None` for each automation.

The global upgrade passes the live automation list. Schema-event workers pass the deleted automations from their setup report.

An automation is carried over when all of these hold:

1. Its name starts with `display_label_jinja2::` or `human_friendly_id::`.
2. Its trigger matches only the field `TRIGGER_PLACEHOLDER_FIELD`.
3. Its name, without the family prefix and split from the right on `::` three times, gives `<branch>`, `<kind>`, `by`, `<kind>` with the same kind twice.
4. Its description ends with `| hash:<value>` and `<value>` is not empty.
5. `<branch>` is in scope for the family.

The display label and HFID trigger definitions write the matched field label and the description suffix with `FIELD_NAME_LABEL` and `HASH_MARKER` from `infrahub/trigger/constants.py`, and the reader parses them with the same constants.

Each matching automation becomes one record passed to `insert_missing`. An automation that fails a check is skipped and logged at debug level. The branches that `insert_missing` skips are logged at debug level, and the function returns `InsertMissingResult.created`. The function is idempotent: running it twice creates no extra record and overwrites none.

Callers:

| Caller | When |
|---|---|
| `trigger/tasks.py::trigger_configure_all` | At the start of the flow, and again once it holds the two family locks, `schema/storage/loader.py::StoredSchemaLoader` loads from the database the schema of each migrated branch that owns its schema, as `RegistrySchemaBranches.altered_names()` lists them, when the registry of the process holds another schema or none, under the local schema lock, and keeps a branch that another writer caches while the schema loads: `infrahub upgrade` loads only the default branch's schema at its start, and a setup flow can store a newer one before the locks are taken. The flow then calls `trigger/configurator.py::TriggerConfigurator.configure_all`, which takes the locks, reloads the stored schemas, builds the collector from the schema branches that the reload returns, gathers the display label and HFID trigger definitions and the live automations, commits missing records for both families in one `insert_missing` call, then calls `setup_triggers` to remove placeholders. On failure before cleanup, retry the same sequence. |
| Display label and HFID setup flows | Copy from `report.deleted` before the recompute decision, as in step 2 of [recompute-decision.md](./recompute-decision.md) |

## First-start seed

`core/template_fingerprint/seeder.py::TemplateFingerprintSeeder(db, schema_branches).seed()` calls `insert_missing` with the collector output of both families for every branch in scope. On initial setup (the database has no `Root` node yet), the API server startup in `server.py` calls `InfrahubServices.initialize_workflow`, which calls `WorkflowWorkerExecution.initialize` when the workflow adapter of the server is `WorkflowWorkerExecution`; that method delegates to `services/adapters/workflow/initializer.py::TaskManagerInitializer`, which runs the identifier setup of `services/adapters/workflow/task_manager_setup.py::PrefectTaskManagerSetup` and then the seed, both under the two family locks. No recompute is submitted (research Decision 9).
