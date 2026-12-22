# Quickstart: validate renames by previous name

**Spec**: [spec.md](spec.md) | **Contract**: [contracts/schema-load.md](contracts/schema-load.md)

## Prerequisites

- `python_sdk` holds the SDK change: the local submodule commit during implementation, then the
  merged commit on `infrahub-develop` once the pointer is bumped.
- `uv sync --all-groups`, then `uv run invoke backend.generate`.
- Docker running, for the `schema_lifecycle` tests.

## Automated checks

```bash
uv run pytest backend/tests/unit/core/schema/renames/
uv run pytest backend/tests/unit/core/schema/test_cleared_fields.py backend/tests/unit/core/schema/test_cleared_fields_clearer.py
uv run pytest backend/tests/unit/core/schema_change/test_operation_builder.py backend/tests/unit/core/schema_change/test_applier.py
uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/core/graph/test_graph_version.py
uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py
uv run invoke docs.validate
```

Expected: all pass, and `docs.validate` reports no stale generated file.

## Manual walk with `infrahubctl`

Run against three instances, or one instance and three branches created before each step.

1. Load `InfraDevice` with an attribute `name`, and create two devices.
2. Write `rename.yml` with `DcimDevice`, `migrate: [{namespace: Infra}]` and attribute `hostname`
   with `migrate: [{name: name}]` (see the contract).
3. `infrahubctl schema check rename.yml`: two `renamed` lines, and the diff shows `migrate` as an
   added property of the node and the attribute.
4. `infrahubctl schema load rename.yml`: the same two lines; the two devices are listed under
   `DcimDevice` with their `hostname`.
5. Load `rename.yml` again: no message, no change. On an instance that already had `DcimDevice`
   and `hostname`, the first load stores the entries (a change of `migrate` only, no message), and
   the second load changes nothing.
6. On an empty instance, load `rename.yml`: `DcimDevice` is created, and one `migrate_not_found`
   line names `DcimDevice` and `DcimDevice.hostname` and says that this is expected on a new
   environment.
7. Export with `infrahubctl schema export` in `BRIEF` and `FULL` modes: `migrate` is in both
   files. Load the export into an instance that still has `InfraDevice`: the node is renamed and
   no new node is created.
8. Change the file to `migrate: []` and load: `GET /api/schema/DcimDevice` returns no entries
   for the node and the attribute; export no longer writes the block.

## Git integration

Commit `rename.yml` to a repository connected to an instance with `InfraDevice` and data. The
schema load task log shows `schema load: Renamed from 'InfraDevice' through 'migrate' (DcimDevice)`
and the same for the attribute. With a typo in an entry, the log shows the `migrate_not_found` line
instead.
