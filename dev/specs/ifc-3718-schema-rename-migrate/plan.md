# Implementation Plan: Rename schema elements by previous name with a `migrate` block

**Branch**: `feat-schema-rename-by-name-ifc-3718` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3718-schema-rename-migrate/spec.md`

## Summary

A schema owner renames a node, generic, attribute or relationship by listing its previous names in
`migrate`. The plan:

- adds `migrate` as a stored, write-visible list property of nodes, generics, attributes and
  relationships, whose entries are not `HashableModel`, so a loaded list replaces the stored list
  (research Decision 2);
- checks the files for the FR-008 errors first, before `SubmittedSchemaIdResolver` can remove an
  `id` copied from another instance (Decision 7);
- resolves the entries against the in-memory branch schema and sets the matched `id` on the parsed
  files, so the rest of the load is a rename by `id` (Decision 1);
- passes the resolved IDs into `SchemaFieldClears.stored_ids`, because the clearer finds stored
  values through IDs read from the raw payload, not from the parsed files (Decision 6, FR-010);
- clears `migrate` on `null` and `[]` in the clearer on nodes, generics, attributes and
  relationships, through a second allow-list that gives no `kept_value` warning, and counts a
  cleared node path as stated in the operation builder (Decisions 4 and 5);
- adds the `renamed` and `migrate_not_found` warning types, and makes the SDK accept unknown types
  (Decision 8);
- adds graph migration `m086` (Decision 9).

Both builds of a load (the merged build and the replayed build of PR 11640) see the same files with
the same IDs. `SchemaCandidateBuilder.from_schema_root` runs the clearer on the laid-over copy
before processing and passes the cleared paths to `SchemaOperationBuilder.build`, which builds an
operation for each one, so the comparison holds.

## Technical Context

**Language/Version**: Python 3.14 (backend); SDK at the Python versions of
`python_sdk/pyproject.toml`

**Primary Dependencies**: FastAPI, Pydantic 2, Neo4j driver 6; no new dependency

**Storage**: Neo4j. One graph migration adds the `migrate` attribute to the stored schema kinds
`SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship`.

**Testing**: pytest unit tests (file checker, resolver, payload walk, clearer, operation builder,
applier, export, SDK enum, Git log line) and `backend/tests/integration/schema_lifecycle/` tests
(scenarios, export round trip, branch merge, graph migration, clearing). No E2E, UI, component or
functional tests (spec, Constitution Alignment IV).

**Target Platform**: Infrahub server and task workers; `infrahubctl`

**Project Type**: Web service, plus the SDK submodule

**Performance Goals**: A load without `migrate` adds one walk of the parsed files to find that no
element has `migrate`. A load with `migrate` adds in-memory lookups only; no new Cypher query.

**Constraints**:

- The response shape does not change; two new warning types need the matching SDK (FR-021).
- Every load that changes the schema must pass the comparison of the two builds
  (`SchemaOperationsRebuildError` otherwise).

**Scale/Scope**: About 8 backend modules changed and 5 new modules (including the graph migration), the SDK
generator and 2 SDK modules, regenerated files, 2 docs pages, 4 `dev/knowledge/backend/` notes, 2
changelog fragments.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Schema-Driven Integrity | Pass | The property is defined in `internal.py` and generated. A rename through `migrate` goes through the rename-by-`id` path and its migrations. |
| II. Branch-Safe by Default | Pass | Entries resolve against the target branch schema only. Merge behavior is the existing conflict handling, tested in FR-015 (research Decisions 5 and 10). |
| III. Type Safety & Explicit Contracts | Pass | Entries are typed Pydantic models; new internal records are frozen dataclasses. The REST contract is written first ([contracts/schema-load.md](contracts/schema-load.md)). |
| IV. Test Discipline | Deviation, approved by Patrick Ogenstad on 2026-12-11 (spec) | Unit and `schema_lifecycle` integration tests only; no E2E or UI tests because the feature has no web UI. The graph migration is tested in `schema_lifecycle` instead of a component test (research Decision 9). |
| V. Query Performance & Efficiency | Pass | No new query. Resolution reads the in-memory branch schema. |
| VI. Security & Input Boundaries | Pass | `migrate` is validated by the write contract before any processing. No authorization change. |
| VII. Simplicity & Maintainability | Pass | No new rename path: entries become `id`. `CLEARABLE_FIELDS`, `HashableModel.update` and `ClearedValueResolver` do not change. |

Governance gates from the spec: database migration (m086), REST change (`migrate` in the read and
export endpoints, two `SchemaWarningType` values, regenerated `openapi.json` and frontend REST
types), SDK submodule PR first.

Post-design re-check: Pass. The two new components take no collaborators beyond what their entry
methods receive (`branch_schema`, `schemas`, and the per-file `SchemaFieldClears` for the file checker), and `build_candidate_from_submitted_schemas` builds
them as it builds `SubmittedSchemaIdResolver`.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3718-schema-rename-migrate/
├── spec.md
├── plan.md               # This file
├── research.md           # Phase 0
├── data-model.md         # Phase 1
├── quickstart.md         # Phase 1
├── contracts/
│   └── schema-load.md    # Phase 1
├── checklists/
│   └── requirements.md
└── tasks.md              # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
backend/infrahub/
├── api/schema.py                                  # build_candidate_from_submitted_schemas: takes the per-file clears, file checker, rename resolver, resolved IDs into clears, rename_warnings; endpoints read the per-file clears and add rename_warnings
├── git/integrator.py                              # import_schema_files: deduplication key reads an unknown warning type as a string (research Decision 8)
├── core/schema/
│   ├── __init__.py                                # SchemaWarningType: renamed, migrate_not_found
│   ├── migrate_entry.py                           # NEW: KindMigrateEntry, ElementMigrateEntry
│   ├── definitions/internal.py                    # migrate on node, generic, attribute, relationship
│   ├── generated/*.py                             # regenerated
│   ├── cleared_fields.py                          # MIGRATE_FIELD, REPLACED_LIST_FIELDS; walk records migrate null/[] as a clear on all four holders; clearer sets None, node paths included; SchemaFieldClearsReader.read_files gives one result per file
│   └── renames/
│       ├── __init__.py
│       ├── file_checker.py                        # NEW: SchemaRenameFileChecker (FR-008)
│       └── resolver.py                            # NEW: SchemaRenameResolver, SchemaRenameResolution (FR-002 to FR-007, FR-009, FR-011)
├── core/schema_change/operation_builder.py        # _is_cleared takes the path type; node property loop counts a cleared node path as stated (the cleared paths come from SchemaCandidateBuilder)
├── core/migrations/graph/m086_add_schema_migrate_attr.py   # NEW: Migration086
├── core/graph/__init__.py                         # GRAPH_VERSION = 86
└── schema/export/exporter.py                      # expected: no change (keep_in_export); verified by tests

backend/templates/                                 # imports for the entry models in the generated schema files, if the template needs them
tasks/backend.py                                   # SdkSchemaGenerator writes the two entry write models and maps their internal kinds

backend/tests/
├── unit/core/schema/test_migrate_entry.py         # NEW: entry ordering and frozen models
├── unit/core/schema/test_migrate_property.py      # NEW: replacement by HashableModel.update, hash ignores order
├── unit/schema/test_read_schema.py                # NEW: migrate with no entries reads like another property with no value
├── unit/api/test_schema_load_contract.py          # migrate on extensions.nodes refused by the write contract
├── unit/core/schema/renames/                      # NEW: test_file_checker.py (each FR-008 case, each restricted namespace), test_resolver.py (field names looked up on the owner's stored kind, one grouped migrate_not_found)
├── unit/core/schema/test_cleared_fields.py        # walk: migrate null/[]/list/absent on each holder
├── unit/core/schema/test_cleared_fields_clearer.py  # clearer: node paths; no kept_value for migrate; resolved IDs find optional and kept values
├── unit/core/schema_change/test_operation_builder.py  # cleared node path gives an operation; migrate list gives one operation
├── unit/core/schema_change/test_applier.py        # migrate list and None on each holder
├── unit/schema/export/                            # BRIEF and FULL keep migrate; field coverage
├── unit/git/                                      # schema_load_warning_line for the two new types
├── unit/core/graph/test_graph_version.py
└── integration/schema_lifecycle/test_schema_rename_migrate.py   # NEW: scenarios 1 to 4, FR-003 equivalence with id, FR-009, FR-010, FR-011, a generic renamed through migrate (modelled on test_migration_generic_renaming.py), every FR-013 value on each of the four holders through the full load with and without a rename, FR-015 merge, FR-016 round trip, FR-017 migration followed by a schema load, FR-023
backend/tests/helpers/schema/export_variations.py  # a variation that sets migrate

python_sdk/infrahub_sdk/schema/__init__.py         # SchemaWarningType: two values; SchemaWarning.type typed SchemaWarningType | str
python_sdk/infrahub_sdk/schema/generated/*.py      # regenerated by backend.generate
python_sdk/tests/unit/                             # enum accepts an unknown type; load and check responses parse

schema/openapi.json                                # regenerated
frontend/app/src/shared/api/rest/types.generated.ts  # regenerated
docs/docs/reference/schema/*.mdx                   # regenerated by docs.generate
docs/docs/schema/migration.mdx                     # "Rename existing elements" uses migrate; clear entries with migrate: [] in the release after the last instance has the rename, why deleting the key is not enough, and running infrahubctl schema check against each instance before merging a schema change that adds migrate (FR-020)
docs/docs/learn/tutorials/build-your-first-schema.mdx  # rename step (FR-020)
dev/knowledge/backend/schema-definitions.md        # renames by previous name next to "IDs in a submitted schema"; fix the stale "only type the SDK accepts"
dev/knowledge/backend/schema-load.md               # migrate in the payload walk and the clearer
dev/knowledge/backend/schema-change-candidates.md  # step order in build_candidate_from_submitted_schemas
dev/knowledge/backend/schema-export.md             # migrate in BRIEF and FULL
changelog/                                         # two fragments (FR-021)
```

**Structure Decision**: Backend plus one SDK pull request on `infrahub-develop`, which carries the
regenerated SDK models and the `SchemaWarningType` change. It merges before the `python_sdk`
pointer bump here. The JSON schema that editors use (`infrahub dev export-node-schema`, through
`core/schema/write_json_schema.py::build_write_json_schema`) is built from `SchemaLoadAPI`, so it
gains `migrate` from the regenerated SDK write models with no change here; it is written to the
ignored `.generated/` directory and published outside this repository. The docs pages are written with the `opsmill-docs-writing-infrahub-docs` skill.

## Load path after the change

`api/schema.py::build_candidate_from_submitted_schemas`:

1. `SchemaRenameFileChecker.check(branch_schema, schemas, file_clears)`; errors raise
   `SchemaNotValidError` (FR-008). Runs before step 3, which would remove an `id` from another
   instance. The endpoints read one `SchemaFieldClears` per file with
   `SchemaFieldClearsReader.read_files`, because the parsed files drop a `null` (research
   Decision 7).
2. `SchemaRenameResolver.resolve(branch_schema, schemas)`; errors raise `SchemaNotValidError`
   (FR-007). Returns the files with IDs set, `resolved_ids` and the messages.
3. `SubmittedSchemaIdResolver.resolve` on the resolved files (unchanged).
4. `clears` gains `resolved_ids` in `stored_ids` (FR-010).
5. `build_candidate_from_schemas` (unchanged): `SchemaCandidateBuilder.from_schema_root` lays the
   merged file over a copy of the branch schema (`LaidOverSchema.lay_over`), runs the clearer
   (which now also clears `migrate`) and passes the cleared paths to the operation builder, which
   builds the operations; the applier replays them and the comparer checks the two builds.

## Implementation order

0. SDK pull request: generator changes for the entry models, `backend.generate`, the two
   `SchemaWarningType` values and acceptance of unknown values, SDK unit tests. Then the backend
   `SchemaWarningType` values and the submodule pointer.
1. `migrate_entry.py`, the `internal.py` definitions, regenerated schema files, `openapi.json`,
   frontend REST types and reference docs; unit tests for hashing, ordering and replacement by
   `HashableModel.update`.
2. Graph migration m086 and `GRAPH_VERSION`.
3. Payload walk, clearer and operation builder changes (Decisions 4 and 5), with unit tests,
   including the applier on `None` and a list.
4. `SchemaRenameFileChecker` with unit tests for each FR-008 case.
5. `SchemaRenameResolver` with unit tests for FR-002 to FR-007, FR-009, FR-011 and the edge cases.
6. Wiring in `api/schema.py`, resolved IDs into the clears (FR-010).
7. `schema_lifecycle` integration tests.
8. Export tests and variation (FR-016), Git log line test (FR-018).
9. Docs pages, `dev/knowledge/backend/` notes, changelog fragments.

## Questions raised for the critique and how they were settled

- **Inherited-field check reads the branch schema.** FR-008 runs "before any lookup on the
  instance". To know that a node's attribute is inherited when its generic is not in the files,
  the check reads the generic from the in-memory branch schema. It reads no database.
- **Merge of a cleared list.** A merge replays the branch's stored schema changes (IFC-3623), so
  a branch's clear reaches the default branch as the property operation with `None` that the
  cleared path gives, and a conflict comes from the diff of the stored schema vertex. The plan
  does not extend `ClearedValueResolver`, because `migrate` has no constraint check (research
  Decisions 5 and 10).
- **`GET /api/schema` value for no entries.** Decided 2026-12-15: no handling of its own. The
  plan stores `None`, and the read endpoints and the exporter treat it as any other property with
  no value.
- **Conflicting lists on two branches.** Decided 2026-12-15: a schema conflict that the user
  resolves before the merge (FR-015).

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| Principle IV: no E2E, UI, component or functional test | The feature has no web UI; it is reached through `infrahubctl` and the Git integration (spec) | E2E tests would test `infrahubctl` output that the `schema_lifecycle` tests already assert through the same endpoints |
