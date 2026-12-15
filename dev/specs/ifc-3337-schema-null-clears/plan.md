# Implementation Plan: Clear a schema value by loading an explicit null

**Branch**: `schema-null-clears-ifc-3337` | **Date**: 2026-11-16 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3337-schema-null-clears/spec.md`

## Summary

A schema author cannot remove a value such as `parameters.regex` by loading the schema again: the API drops every `null` before the load, `HashableModel.update` skips `None`, and the merge checks keep the destination's value. The plan:

- records each explicit `null` from the raw request payload before it is lost, next to the parsed schema;
- applies the recorded clears in the candidate builder of a schema load, after `SchemaBranch.load_schema` and before its processing, for an allow-list of attribute and relationship fields, and makes the builder store an operation that sets each cleared field to `null`;
- keeps the stored `optional` value when the file has no `optional` key;
- makes the merge, rebase and proposed-change checks use the source branch's cleared value when the destination branch did not change the field since the branch was created;
- reports ignored nulls, and stored values kept because the file leaves out their key, as warnings in the existing response shape, and logs the response warnings in the Git repository sync;
- makes `infrahubctl schema format --strip-defaults` keep `optional: false` on attributes, because a missing key no longer means `false` (FR-011); the schema export, which runs on the server since #11745, writes `optional: false` in its `FULL` mode and needs no change;
- makes the SDK drop each key with no value when it reads a schema file, so only a written `null` clears a value, and makes `infrahubctl schema format` write a `null` as `null` (FR-013).

Details and the alternatives considered are in [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.14 (backend), SDK: the Python versions set by `requires-python` in `python_sdk/pyproject.toml` (two new `SchemaWarningType` values, `optional: false` kept by the schema formatter, empty keys dropped when a schema file is read, and `null` kept by the schema formatter)

**Primary Dependencies**: FastAPI, Pydantic 2, Prefect, Neo4j driver 6; no new dependency

**Storage**: Neo4j; no graph schema change and no new migration, because every cleared field already accepts `None`, except `parameters`, which gets a parameters object with no values

**Testing**: pytest unit tests for the payload walk, the clearer, the operation builder and the resolver; component tests for the load endpoint and the merge checks; functional test for the proposed change; integration Docker test for `computed_attribute: null`

**Target Platform**: Infrahub server and task workers (Linux containers)

**Project Type**: Web service (backend only; no frontend change)

**Performance Goals**: A schema load without any `null` does the same work as today plus one walk of the payload. The merge, rebase and proposed-change checks load the common-ancestor schema only when the hashes of the source and destination schemas differ and `has_schema_changes()` finds a schema change on the source branch. Comparing the hashes needs no query; `has_schema_changes()` runs one diff summary query when they differ. The proposed-change check loads the common-ancestor schema in addition to today's work.

**Constraints**: The response shape of `POST /api/schema/load` does not change. The two new warning types need the matching SDK release, because SDK versions released before this change fail to parse them (research Decision 5).

**Scale/Scope**: About 11 backend modules changed, 2 new modules, 3 SDK modules, 2 regenerated files (`schema/openapi.json`, frontend REST types), 1 docs page, 1 `dev/knowledge/backend/` note, 2 changelog fragments (the `optional` change has its own, added on 2026-12-04)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Schema-Driven Integrity | Pass | No schema definition changes. `schema/openapi.json` and the frontend REST types are regenerated for the new warning types, not edited by hand. Clears go through the normal processing and validation of the schema branch. |
| II. Branch-Safe by Default | Pass | Merge, rebase and proposed-change behavior is specified (FR-007, research Decision 7) and is covered by component and functional tests. |
| III. Type Safety & Explicit Contracts | Pass | New internal data uses frozen dataclasses. The REST contract is written before the code ([contracts/schema-load.md](contracts/schema-load.md)). |
| IV. Test Discipline | Pass | Unit, component, functional and integration Docker tests are planned. No E2E test, because the change makes no frontend change and the existing frontend tests cover how the schema viewer displays the schema (spec, Constitution Alignment). |
| V. Query Performance & Efficiency | Pass | No new Cypher query. The proposed-change check reuses `SchemaManager.load_schema_from_db`, under a condition that needs no query. |
| VI. Security & Input Boundaries | Pass | The payload walk runs only after the write contract validation succeeds. No authorization change. |
| VII. Simplicity & Maintainability | Pass | The allow-list limits the change to attribute and relationship fields. `HashableModel.update` is not changed. The proposed-change check reuses `MergeSchemaAnalyzer` instead of its inline copy. |

Governance gates from the spec: API behavior change (accepted, response shape unchanged, two new warning types that need the matching SDK release), GraphQL schema change only through `enum: null` with the `graphql_enums` experimental feature (accepted). No new database migration, and no dependency, CI or authorization change.

Post-design re-check: Pass. The design adds two components that take no collaborators. `MergeSchemaAnalyzer` takes `ClearedValueResolver` as a new required constructor parameter, passed by `build_branch_merge_orchestrator`, `rebase_branch`, the proposed-change check and the existing tests that build an analyzer. `SchemaOperationBuilder` takes `SchemaFieldClearer` as a new required constructor parameter, passed by `build_schema_candidate_builder`. A later change moved the clearer to `SchemaCandidateBuilder` (research Decision 3).

Re-check after the rebase on `develop` (2026-11-25, research Decisions 3 and 7): Pass. The clearer moves from the removed `evaluate_candidate_schemas` into `SchemaOperationBuilder.build`, and a later change moved it to `SchemaCandidateBuilder.from_schema_root`. Every load that changes the schema still compares the schema built from its operations with the directly loaded schema. A clear of a stored value always changes the schema, so a clear that the builder misses fails the load instead of passing unseen. A load that changes nothing skips the comparison, so the clearer's warnings must also reach the candidate on that path (re-checked on 2026-11-30 after the rebase on `develop` that added it).

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3337-schema-null-clears/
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
├── api/schema.py                              # SchemaLoadAPI keeps the raw payload; the endpoints read the clears with SchemaFieldClearsReader and pass them to build_candidate_from_submitted_schemas and build_candidate_from_schemas; the endpoints add candidate.warnings
├── core/schema/
│   ├── __init__.py                            # SchemaWarningType gets ignored_value and kept_value
│   └── cleared_fields.py                      # NEW: allow-list, SchemaFieldClears, SchemaFieldClearer (clears and the ignored_value and kept_value warnings), SchemaFieldClearResult
├── core/schema_change/
│   ├── operation_builder.py                   # build takes the laid-over copy and the cleared paths, and counts cleared paths as stated
│   ├── candidate.py                           # SchemaCandidateBuilder takes SchemaFieldClearer; from_schema_root runs it; SchemaCandidate gets warnings
│   └── factory.py                             # build_schema_candidate_builder passes SchemaFieldClearer to SchemaCandidateBuilder
├── core/merge/
│   ├── builder.py                             # build_branch_merge_orchestrator passes ClearedValueResolver to MergeSchemaAnalyzer
│   ├── cleared_value_resolver.py              # NEW: ClearedValueResolver
│   ├── graph_merger.py                        # _validate_constraints awaits get_candidate_schema
│   └── schema_analyzer.py                     # takes ClearedValueResolver; get_candidate_schema becomes async and runs it when the hashes differ and the source branch changed its schema
├── core/branch/tasks.py                       # rebase_branch passes ClearedValueResolver and awaits get_candidate_schema
├── proposed_change/tasks.py                   # schema integrity check uses MergeSchemaAnalyzer
└── git/integrator.py                          # import_schema_files logs the response warnings it has not logged already

backend/tests/
├── unit/core/schema/                          # payload walk, clearer, allow-list
├── unit/core/schema_change/                   # builder counts cleared paths as stated; applier sets each allow-listed field to None
├── unit/core/merge/                           # resolver, including profile and template kinds
├── component/api/                             # load endpoint: each allow-listed field, FR-003 to FR-006, FR-008, inherited attributes
├── component/core/merge/                      # merge and rebase with a cleared regex, conflicts
├── functional/proposed_change/                # proposed change with a cleared regex
├── integration_docker/                        # computed_attribute: null
└── component/git/                             # repository sync logs the warnings

Existing tests that change because a signature changes:

backend/tests/integration/schema_lifecycle/test_schema_rebase.py          # builds MergeSchemaAnalyzer
backend/tests/component/core/test_branch_merge.py                        # builds MergeSchemaAnalyzer
backend/tests/component/core/diff/test_coordinator_lock.py               # builds MergeSchemaAnalyzer
backend/tests/unit/core/schema_change/conftest.py                        # builds SchemaOperationBuilder or SchemaCandidateBuilder
backend/tests/unit/core/schema_change/test_operation_builder.py          # builds SchemaOperationBuilder or SchemaCandidateBuilder
backend/tests/unit/core/schema_change/test_candidate.py                  # builds SchemaOperationBuilder or SchemaCandidateBuilder
backend/tests/unit/core/schema_change/test_applier_known_bugs.py         # builds SchemaOperationBuilder or SchemaCandidateBuilder
backend/tests/unit/core/schema_change/test_applier_changed_target.py     # builds SchemaOperationBuilder or SchemaCandidateBuilder
backend/tests/component/cli/test_core_schema_update.py                   # builds SchemaOperationBuilder

The tests, the benchmark and the core schema update (`cli/db.py::update_core_schema`) that call `from_schema_root` pass an empty `SchemaFieldClears()`, because `clears` is required (revised on 2026-12-07).

python_sdk/infrahub_sdk/schema/__init__.py     # SchemaWarningType gets ignored_value and kept_value
python_sdk/infrahub_sdk/ctl/schema_format.py   # ATTRIBUTE_DEFAULTS no longer lists optional, so --strip-defaults keeps it (FR-011); a null is written as null (FR-013)
python_sdk/infrahub_sdk/yaml.py                # SchemaFile reads with a loader that drops keys with no value (FR-013)

schema/openapi.json                            # regenerated: SchemaWarningType enum
frontend/app/src/shared/api/rest/types.generated.ts  # regenerated: SchemaWarningType

docs/docs/schema/migration.mdx                 # "Remove existing text field values" section
dev/knowledge/backend/                         # note on how a schema load combines a file with the stored schema
changelog/                                     # one towncrier fragment (FR-009)
```

If the Git repository sync reuses `read_only_field_warnings` to recognize the read-only field warnings, the function moves from `api/schema.py` to `core/schema/` (research Decision 8).

**Structure Decision**: Backend, plus one SDK pull request. The SDK and `infrahubctl` already send `null` unchanged and print the response warnings. The SDK pull request, on the `infrahub-develop` branch, adds the two new warning types to its enum, makes the schema formatter keep `optional: false` on attributes (FR-011, research Decision 6), and makes `SchemaFile` drop keys with no value and the schema formatter keep `null` (FR-013, research Decision 10). The SDK branch builds on the server-side schema export from opsmill/infrahub-sdk-python#1554. It lands before the submodule pointer is updated here.

## Implementation order

0. The SDK pull request on `infrahub-develop` (the `ignored_value` and `kept_value` warning types, and `optional: false` kept by the schema formatter, FR-011), the two warning types in the backend, the submodule pointer update, and the regenerated `schema/openapi.json` and frontend REST types.
1. Allow-list constant and the payload walk (`SchemaFieldClearsReader.read`), with unit tests.
2. `SchemaFieldClearer`, with unit tests for each field, FR-003, FR-004, FR-005, FR-006 and FR-012.
3. `SchemaCandidateBuilder` runs the clearer and `SchemaOperationBuilder` counts cleared paths as stated, `SchemaCandidate.warnings`, the factory, and the applier test for `None` on each allow-listed field, with unit tests.
4. `SchemaLoadAPI`, `build_candidate_from_submitted_schemas` and `build_candidate_from_schemas` wiring, with component tests on the load and check endpoints (FR-001, FR-002, FR-006, FR-008, User Story 2, profiles and templates, attributes inherited from a generic, the stored operation with a `null` value).
5. `ClearedValueResolver` and the `MergeSchemaAnalyzer` change, `build_branch_merge_orchestrator`, then the merge (`GraphMerger`), rebase and proposed-change callers and the existing tests that build an analyzer, with component and functional tests (FR-007, User Story 1), including the merge-view check of the source branch's own schema changes.
6. Git repository sync logging (FR-010).
7. Integration Docker test for `computed_attribute: null`.
8. Docs page, changelog fragment (FR-009), `dev/knowledge/backend/` note on how a schema load combines a file with the stored schema.
9. Added on 2026-12-03, after #11745 and the quickstart walk: on the SDK branch, `SchemaFile` drops keys with no value and the schema formatter keeps `null` (FR-013); then the submodule pointer, a repository sync test for an empty key, and updates to the docs page, the changelog fragment, the knowledge note and the quickstart for FR-011 and FR-013.

## Exceptions not identified yet

- The exceptions that `SchemaManager.load_schema_from_db` raises when the common-ancestor schema cannot be loaded are not identified yet. They must be named in the implementation.

## Complexity Tracking

No constitution violations.
