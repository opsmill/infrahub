# Implementation Plan: Link each migration and failed validation of a schema load to the operation that caused it

**Branch**: `ifc-3614-migration-operation-link` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification [spec.md](spec.md), written from [idea-brief.md](idea-brief.md).

**Merged before**: [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623) (decision of the
owner, 2026-12-01). The plan is written against the code as it is today.

## Summary

A user who loads a schema file cannot view which change of the file caused each migration that
ran, and a refused load does not name the change that caused a failed constraint validation.

This plan links every migration and every validation of a load to the operations that caused it:

- **Schema processing returns derivation records.** Each step that calculates a value from another
  value returns what it derived and what it read. About 12 steps are expected to return records.
  The first task measures which ones.
- **A linker calculates the causes when the candidate schema is built.** A cause is `stated` when
  the operation changes the value that the item acts on, and `derived` when schema processing
  calculated that value from the value that the operation changes.
- **Each migration and each validation carries its causes.** A schema load stores them as one new
  edge type, from an operation to a migration record, in the statement that creates the migration
  records.
- **The `InfrahubSchemaChange` query returns the migrations of each operation**, paged, with the
  cause of each on the edge.
- **The refusal of a load and of a check starts each failed validation with one line** that names
  the operations that caused it.

The schema diff still decides which migrations and validations run.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, Pydantic 2, Graphene, Prefect, `aiodataloader`. No new
dependency.

**Storage**: Neo4j. One new edge type between two existing record labels, with one property. No
new vertex label, no new index, no graph migration ([research.md](research.md), R8).

**Testing**: pytest 9 ([research.md](research.md), R13).

- Unit tests with no database for the steps, the linker, the test matrix, the refusal text and
  the payload of the migration flow.
- Component tests through testcontainers for the stored edges, the page query, the GraphQL field,
  the core schema update and one refusal of the check endpoint.
- One functional test of a load, from the load endpoint to the GraphQL query. The refusal of a
  load is asserted in the same functional test.
- One Integration Docker test, where the causes travel in the payload of the migration flow to a
  task worker.

**Target Platform**: Linux server, API servers and task workers

**Project Type**: backend service

**Performance Goals**: the specification sets no limit (SC-004). The plan keeps the added cost to:

- one small record for each value that a step of schema processing changes;
- one pass over the items of the diff when a candidate is built;
- no added database round trip for a load, because the edges are created in the statement that
  creates the migration records;
- one query for each page of the new GraphQL field, for all the operations of a history page.

A task measures schema processing and the candidate builder before and after with the two existing
benchmarks ([research.md](research.md), R14).

**Constraints**:

- `core/models.py::SchemaUpdateValidationResult.process_diff` creates the same items as today. Its
  only change is that it reads six item names from named constants. The diff stays the only
  source of what runs.
- The four rejected approaches of the specification ("Constraints for the plan") are not used.
- Every caller of `SchemaBranch.process` keeps working without a change.
- The REST contract of the load and check endpoints does not change: only the error text gains
  lines.
- `schema/schema.graphql` and the generated front-end GraphQL types are regenerated, because CI
  checks both.
- The records of schema changes are best effort for migrations: a link that cannot be written
  does not fail a load.

**Scale/Scope**:

- Changed: `core/schema/schema_branch.py` (about 12 step methods and the three phase methods),
  `core/schema/basenode_schema.py` (the rewrite of path properties returns its result),
  `core/schema/node_inheritance_handler.py`, `core/models.py` (one field on two models),
  `core/schema_change/` (applier, candidate builder, enums, repository, history reader, runner,
  factory), `exceptions.py` (`SchemaDerivationError`), `api/schema.py`, and the three GraphQL modules
  of the schema change history.
- New: one module for the derivation records, one for the records of a path rewrite, one for the
  linker, one for the names after the load of the operations, one for the processing step of the
  applier, one for the refusal text.
- No front-end work, no SDK change, no CLI change, no new setting, no new REST endpoint.

## Constitution Check

*GATE: passed before Phase 0 research, checked again after Phase 1 design.*

| Principle | Assessment |
| --- | --- |
| I. Schema-Driven Integrity | Passes. The diff decides which migrations and validations run, as today. The causes are read by the records, the query and the refusal text only. |
| II. Branch-Safe by Default | Passes with a stated limit. The new edge has no `branch` property, like the four existing edges of the schema change records, which `dev/knowledge/backend/schema-changes.md` documents as outside the branching model. A merge and a rebase store no migration record today, so they store no link until IFC-3623. The deletion of a branch removes the links, and a test asserts it. |
| III. Type Safety & Explicit Contracts | Passes. The GraphQL contract and the refusal text are defined in [contracts/](contracts/) before the implementation. The new structures are frozen dataclasses, and the cause of an item is a Pydantic model because it crosses two workflow payloads. Query results are read through `get_data()`. |
| IV. Test Discipline | One deviation, recorded under "Complexity Tracking": no E2E test, because this work adds no front-end view. The owner accepted it on 2026-12-01. Every other tier has a test, including the Integration Docker test that the principle asks for a feature that involves schema migrations. |
| V. Query Performance & Efficiency | Passes. The new field is paged and read through one loader query for each page. The create statement is extended, not doubled. Both queries are parameterized and start from an indexed property. No new index. |
| VI. Security & Input Boundaries | Passes. The refusal line holds the kind, the attribute or relationship name and the property name of the user's own file, and no value of an operation other than the new name of a renamed kind, attribute or relationship. The new field needs the authentication of the existing query. |
| VII. Simplicity & Maintainability | One deviation, recorded under "Complexity Tracking": the steps of schema processing change. The rest follows the existing patterns: a `Query` class, a loader, the repository and the reader. |

**After Phase 1 design**: no new deviation from a principle. The design adds no vertex label, no
index, no setting and no dependency.

**Documentation requirement of the constitution**: a new feature is documented in `docs/` for
users. The owner decided on 2026-12-01:

- **For users**: `docs/docs/schema/create-and-load.mdx` gains a short section, after
  `infrahubctl schema check`, that shows one refusal and explains the line that names the cause,
  including "No cause is recorded". `docs/docs` has no page on the `InfrahubSchemaChange` query
  today. The new field waits for a page on the schema change history, which is a task of its own
  in the epic.
- **For developers**: what a user does not see is documented in `dev/knowledge/`, and its rule in
  `dev/guidelines/`:
  - `dev/knowledge/backend/schema-changes.md`: the new edge, and the query and the loader that read
    the links, with a link to a new document, `dev/knowledge/backend/schema-change-causes.md`, for
    how the causes are calculated, the derivation records that schema processing returns and the
    refusal renderer. As built (T054): `schema-changes.md` was above the size range of a knowledge
    document, so the causes got their own document;
  - `dev/guidelines/backend/checklist.md`: one question under "Database & Schema" for a change that
    adds or changes a step of schema processing, with the rule of
    [contracts/derivation-records.md](contracts/derivation-records.md);
  - `backend/AGENTS.md`: the entry of `schema-changes.md` says to read it before adding or changing
    a step of schema processing.

### Governance gates

The gates are the "Ask First" lists of `AGENTS.md` and `backend/AGENTS.md`.

- **Database schema change**: one new edge type with one property. No graph migration. The owner
  approved it on 2026-12-01.
- **GraphQL schema modification**: the owner approved one field, `migrations` on
  `InfrahubSchemaChangeOperation`, and on 2026-12-01 its shape, with the cause on the edge. The
  shape adds one enum, one page type and one edge type
  ([contracts/graphql-operation-migrations.md](contracts/graphql-operation-migrations.md)).
- **Not crossed**: a new index, a new dependency, a CI/CD workflow change, an authentication or
  authorization change, a new REST endpoint, a core schema definition change.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3614-migration-operation-link/
├── idea-brief.md        # the input of the specification
├── spec.md
├── plan.md              # this file
├── research.md          # decisions R1 to R17
├── data-model.md        # the new edge and the structures in memory
├── quickstart.md        # the validation scenarios and their commands
├── contracts/
│   ├── graphql-operation-migrations.md
│   ├── refusal-text.md
│   └── derivation-records.md
├── checklists/
│   └── requirements.md
└── tasks.md             # written by /speckit-tasks
```

These documents stay local and are not committed.

### Source Code (repository root)

```text
backend/infrahub/
├── core/
│   ├── constants/__init__.py             # CHANGED: SchemaOperationCause; the six item names that process_diff writes by hand
│   ├── models.py                         # CHANGED: SchemaItemCause; `causes` on the migration and the constraint info; process_diff reads the constants
│   ├── validators/models/validate_migration.py   # CHANGED: the payload leaves `causes` out
│   ├── schema/
│   │   ├── derivation.py                 # NEW: SchemaValueRef, SchemaDerivation and the builders of references
│   │   ├── path_rewrite_derivation.py    # NEW: path_property_derivations, the records of a rewrite of path properties
│   │   ├── basenode_schema.py            # CHANGED: rewrite_schema_paths returns a SchemaPathRewrite; set_rewritten_paths writes it
│   │   ├── schema_branch.py              # CHANGED: the steps of R4 and the three phase methods return records
│   │   └── node_inheritance_handler.py   # CHANGED: inherit_from_interface returns records
│   └── schema_change/
│       ├── enums.py                      # CHANGED: the new edge type
│       ├── cypher_names.py               # CHANGED: the name of the new edge type
│       ├── applier.py                    # CHANGED: SchemaProcessor; the applier takes a processor; apply returns AppliedSchema with the records of the path rewrite and of processing
│       ├── schema_processor.py           # NEW: SchemaBranchProcessor, the processor that the factory gives the applier
│       ├── field_name_changes.py         # CHANGED: rewrite_paths returns the records of the path rewrite
│       ├── candidate.py                  # CHANGED: reads AppliedSchema; calls the linker in _validate
│       ├── operation_names.py            # NEW: operation_names_after_load, for the linker and the refusal renderer
│       ├── cause_linker.py               # NEW: SchemaCauseLinker
│       ├── validation_refusal.py         # NEW: ValidationRefusalRenderer
│       ├── application_runner.py         # CHANGED: the warning of FR-004
│       ├── record_serializer.py          # CHANGED: the causes of a migration as query parameters; a link from properties
│       ├── repository.py                 # CHANGED: SchemaChangeMigrationCreateQuery creates the edges
│       ├── history_reader.py             # CHANGED: SchemaOperationMigrationPageQuery, list_operation_migrations
│       └── factory.py                    # CHANGED: builds the candidate builder with the linker, and the applier with SchemaBranchProcessor
├── exceptions.py                         # CHANGED: SchemaDerivationError
├── api/
│   └── schema.py                         # CHANGED: SchemaMigrationValidator.validate builds its text with the renderer
└── graphql/
    ├── types/schema_change.py            # CHANGED: the field, the enum, the page type, the edge type
    ├── resolvers/schema_change.py        # CHANGED: the value of an operation node; the new resolver
    └── loaders/schema_change.py          # CHANGED: the loader of the migrations of an operation

backend/tests/
├── unit/core/schema/
│   ├── test_schema_branch_derivations.py # NEW: the records of each step
│   ├── test_schema_branch_processing_step_guard.py   # NEW: SC-003, the guard on the steps of schema processing
│   ├── test_derivation.py                # NEW: the rules of a reference and a record; the text of an entry
│   ├── test_basenode_schema.py           # CHANGED: the result of the rewrite of path properties
│   └── test_node_inheritance.py          # CHANGED: the records of inherit_from_interface
├── unit/core/migrations/schema/
│   └── test_models.py                    # NEW: the causes of the migration flow payload through JSON
├── unit/core/validators/models/
│   └── test_validate_migration.py        # NEW: the validation workflow payload without the causes
├── unit/core/schema_change/
│   ├── cause_matrix_cases.py             # NEW: the scenarios and the contexts of the matrix
│   ├── test_cause_matrix.py              # NEW: SC-001, SC-002 (first part), SC-003 and its guard on derived values
│   ├── test_cause_linker.py              # NEW
│   ├── test_validation_refusal.py        # NEW
│   ├── test_applier*.py, test_candidate.py, test_operation_builder.py, conftest.py   # CHANGED: read AppliedSchema
│   ├── test_field_name_changes.py        # CHANGED: the records of the path rewrite
│   └── test_application_runner.py        # CHANGED: the warning of FR-004
├── component/core/schema_change/
│   ├── test_repository.py                # CHANGED: the edges; a cause whose operation is not stored
│   ├── test_history_reader.py            # CHANGED: the page of an operation
│   └── test_delete_by_branch.py          # CHANGED: no edge left
├── component/graphql/queries/test_schema_change.py   # CHANGED: the new field
├── component/api/test_40_schema.py       # CHANGED: one new test of the check endpoint; two expected texts
├── component/cli/test_core_schema_update.py          # CHANGED: builds the candidate builder with the linker; the links of an update
├── functional/schema_change/test_schema_change_history.py   # CHANGED: User Story 1, scenario 1; one expected text
├── integration/schema_lifecycle/test_schema_validator_stored_data.py   # CHANGED: one expected text
├── integration/schema_lifecycle/test_migration_attribute_kind.py       # CHANGED: two expected texts
├── integration_docker/test_schema_migration.py       # CHANGED: the migrations of an operation, through a task worker
└── helpers/schema_change.py              # CHANGED: a count of the edges of the new type

schema/schema.graphql                      # REGENERATED
frontend/app/src/shared/api/graphql/generated/   # REGENERATED
dev/knowledge/backend/schema-changes.md    # CHANGED: the edge, the reads, a link to schema-change-causes.md
dev/knowledge/backend/schema-change-causes.md  # NEW: the causes, the derivation records, the refusal renderer
dev/guidelines/backend/checklist.md        # CHANGED: the rule for a step of schema processing
backend/AGENTS.md                          # CHANGED: when to read schema-changes.md
docs/docs/schema/create-and-load.mdx       # CHANGED: the line of a refusal that names the cause
changelog/                                 # NEW: one fragment for the refusal text (the field waits for the fragment of the history)
```

**Structure Decision**: the feature stays inside the existing packages. The derivation records live
in `core/schema/`, because `SchemaBranch` returns them and `core/schema/` does not import
`core/schema_change/`. The linker and the refusal renderer live in `core/schema_change/`, beside
the operations they read.

## How the parts connect

The four call chains, with what each changes, are the ones the owner reviewed on 2026-12-01.

**Building the candidate** (schema load, schema check, core schema update, dropdown and enum
mutation):

```text
SchemaCandidateBuilder.from_schema_root  /  from_operations
├─ SchemaOperationBuilder.build            -> operations, direct-load schema, diff
├─ SchemaChangeApplier.apply               -> AppliedSchema(schema, rewrite_derivations,
│  │                                           processing_derivations)                   CHANGED
│  ├─ FieldNameChanges.rewrite_paths       -> records of the path rewrite                CHANGED
│  └─ SchemaProcessor.process              -> list[SchemaDerivation]                     NEW
│     └─ SchemaBranch.process()            -> list[SchemaDerivation]                     CHANGED
├─ SchemaCandidateComparer.differing_kinds
└─ SchemaCandidateBuilder._validate
   ├─ branch_schema.diff(schema)
   ├─ branch_schema.validate_update(...)   -> migrations, constraints                    not changed
   └─ SchemaCauseLinker.link(operations, validation, derivations)                        NEW
                                           -> the validation result with `causes` on each item
```

**A load stores the links**:

```text
SchemaChangeApplicationRunner.run(candidate)
├─ SchemaChangeRecorder.start(operations)
├─ a warning for each migration with no cause                                            NEW
└─ SchemaUpdateCoordinator.execute(migrations=candidate.validation.migrations, ...)      not changed
   └─ SchemaApplyMigrationData -> schema_apply_migrations -> SchemaMigrationRunner.run   not changed
      └─ ApplicationMigrationRecorder.register(migrations)                               not changed
         └─ SchemaChangeRepository.create_migration_records
            └─ SchemaChangeMigrationCreateQuery: the records and their edges             CHANGED
```

**The refusal**:

```text
api/schema.py::load_schema  /  check_schema
└─ SchemaMigrationValidator.validate(branch, candidate, context)                         CHANGED
   ├─ workflow SCHEMA_VALIDATE_MIGRATION   -> responses
   └─ ValidationRefusalRenderer.render(responses, constraints, operations)               NEW
```

**Reading**:

```text
InfrahubSchemaChange -> operations -> migrations(limit, offset)                          NEW
└─ SchemaChangeLoaders.operation_migrations(limit, offset).load(SchemaOperationKey)      NEW
   └─ SchemaChangeHistoryReader.list_operation_migrations                                NEW
      └─ SchemaOperationMigrationPageQuery                                               NEW
```

## The later goal: the operations determine the migrations

The owner's later goal is to determine the migrations and the validations directly from the
operations. It is not in this work: the brief lists it as out of scope, for a later issue of the
epic [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590). This design is built so that the
later issue starts from it and replaces nothing that a user reads:

- the test matrix proves that the operations and the derivation records explain every migration
  and validation, which is the condition for letting operations decide;
- each migration and each validation already carries the operations that caused it, which is the
  shape that a calculation from operations produces;
- the calculation of today stays in one place, `process_diff`, so the later issue has one
  implementation to compare with and then to replace.

[research.md](research.md), R17, gives the details.

## Order of the work

1. **Measure first.** Write the matrix scenarios and `find_items_without_cause`, with a linker that
   finds stated causes only. The rows are one change for each property whose change needs a
   migration or a validation, each add and removal, and one change for each property that a step
   reads as a source ([research.md](research.md), R13). Its first run lists the items that need a
   derived cause, and therefore the steps that return records. Compare the list with
   [research.md](research.md), R4, and correct the table.
2. **Derivation records.** The value reference and the record, then each step of the corrected
   list, each with its unit test. The matrix reaches 0 items without a cause.
3. **User Story 1.** The cause on the items, the edge, the create statement, the page query, the
   loader and the GraphQL field.
4. **User Story 2.** The refusal renderer and its call in `SchemaMigrationValidator.validate`.
5. **Close.** The warning of FR-004, the benchmarks, the knowledge document, the generated files
   and the changelog fragments.

User Story 2 needs steps 1 and 2 and nothing of step 3. User Story 1 needs steps 1 and 2 and
nothing of step 4.

## Risks

- **The list of steps is an expectation, not a measurement.** Step 1 of the order corrects it
  before any step is changed. A step that the reading missed adds one record and one unit test.
- **SC-003 has one case that no test detects.** The matrix and its two guards
  ([research.md](research.md), R13) detect a step that has no record when a scenario makes it
  write, and a new step that is not declared. They do not detect a new derivation inside an
  existing step, on a value that no scenario makes the step write.
  [contracts/derivation-records.md](contracts/derivation-records.md) asks the developer to add a
  scenario, and the knowledge document repeats it.
- **`core/schema/schema_branch.py` is read by every part of the backend.** The steps change what
  they return. Three places also gain a comparison before they assign
  ([research.md](research.md), R2), and they assign the same values as today. The schema unit
  tests and the equivalence suite of the applier keep their expected schemas. The tests of the
  applier change only where they read its return value.
- **A value that schema processing derives late in a run** could give its item in the next load,
  whose file did not cause it. This was read in the order of the steps and not run. Such an item
  would have no cause, and the first run of the matrix shows whether it exists.
- **The records are built on every processing run.** The benchmarks of SC-004 measure it. The
  fallback of [research.md](research.md), R14, is added only if they show a cost.
- **IFC-3623 changes two of the same places** ([research.md](research.md), R15). This work is
  merged first, and IFC-3623 adjusts the renderer and two queries when it is rebased.
- **An API server and a task worker of two versions.** The payload of the migration flow gains a
  field on each migration. A task worker of the earlier version would refuse it, because the model
  forbids unknown fields. `dev/knowledge/backend/schema-changes.md` says that the core schema
  update of an upgrade runs while no server or task worker runs. Whether every deployment upgrades
  its servers and its task workers together is not verified. The payload of the validation
  workflow does not change, so a schema check is not affected.

## Decisions of the owner after the critique

The critique of 2026-12-01 ([critiques/critique-20261201-0601.md](critiques/critique-20261201-0601.md))
raised these.

Decided on 2026-12-01:

- SC-003 gets two guards ([research.md](research.md), R13).
- The links are written in the statement of the migration records ([research.md](research.md),
  R8).
- A migration with no cause has no mark in the `InfrahubSchemaChange` query (FR-004).
- The refusal line is documented in `docs/`, and the backend changes in `dev/knowledge/` and
  `dev/guidelines/` (see "Constitution Check").
- The plan has no E2E test. The E2E test belongs to the task that builds the front-end view.

- The links are stored for the core schema update of an upgrade ([research.md](research.md), R16).

- The matrix runs every change in all six contexts, and the profile and the hierarchy contexts are
  required ([research.md](research.md), R13).
- The calculation of the migrations and the validations stays in `process_diff`. Its six item
  names that are written by hand become named constants, read by `process_diff` and by the linker
  ([research.md](research.md), R5).

Nothing is open. Four statements of the specification were proposed in the brief and kept as
written, with no objection of the owner: the first run of the matrix is the first task, the
rewrite of a path property records its cause, the deletion of a branch removes the links, and a
dropdown or enum mutation stores no link.

## Complexity Tracking

| Deviation | Why it is needed | Simpler alternative rejected because |
| --- | --- | --- |
| About 12 steps of `SchemaBranch.process` return records (principle VII) | A derived migration or validation has no line in the user's file. Only the step that calculated the value knows which value it read. | A table of which value derives from which goes out of date without an error. Processing the schema once for each operation costs about 275 ms each on the core schema. Linking an item to every operation of its kind names operations that are not causes. The brief rejects all three. |
| No E2E test (principle IV). Accepted by the owner on 2026-12-01 | The feature has no front-end view. A user reads it through the GraphQL query and the error text of two REST endpoints. | An E2E test with Playwright would drive no page. The functional test of a load, the component test of the check endpoint and the Integration Docker test cover the two user stories through the API. |
