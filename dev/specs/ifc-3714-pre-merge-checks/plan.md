# Implementation Plan: Replace the Schema Integrity check of a proposed change with the pre-merge schema checks

**Branch**: `ifc-3714-pre-merge-checks` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3714-pre-merge-checks/spec.md`

## Summary

A reviewer of a proposed change reads, in the checks, the calculation that the merge runs: for each
schema change of the branch, its validations as "Passes" or "Would fail", the refusals of the merge
as a whole, and the violations of the constraints that the data changes raise. The pipeline stops
running the Schema Integrity check. The nodes of the kinds `CoreSchemaValidator` and
`CoreSchemaCheck` are deleted, and the kinds stay in the schema as deprecated for this release.

Technical approach ([research.md](research.md)):

- three components, `BeforeMergeReader`, `BeforeMergeStepValidator` and
  `BeforeMergeMigrationCounter`, calculate the result for the merge gate and for a runner that a new
  flow builds, which the pipeline and a mutation request (R2);
- the result is a `SchemaChangeImpact` of type `before_merge`, one per branch, written by its own
  repository: the flow replaces it with a running record and completes it; the merge writes it in
  one statement (R4);
- a lock in the cache with a time to live of 60 seconds tells whether a calculation still runs (R5);
- the GraphQL types of the static contract are merged in, then served from the stored records (R1,
  R12);
- a graph migration deletes the nodes of the two removed kinds (R13).

## Technical Context

**Language/Version**: Python, the versions in `dev/guidelines/backend/supported-python-versions.md`; TypeScript for the removal of four front-end references

**Primary Dependencies**: FastAPI, Graphene, Prefect (flows), Neo4j driver, Redis cache (locks), Pydantic. No new dependency

**Storage**: Neo4j: `SchemaChangeImpact`, `SchemaChangeStep`, `SchemaChangeMigration` and `SchemaChangeValidation` vertices outside the branch-aware graph; the cache for the lock of a calculation

**Testing**: pytest: unit, component (testcontainers) and functional suites under `backend/tests/`

**Target Platform**: Infrahub API server and task workers on Linux

**Project Type**: web service (backend), with generated GraphQL schema and front-end types

**Performance Goals**: a read of the query runs a fixed number of statements for the result, one cache read only for a running record, and no schema load from the database. A merge that its validations refuse adds, before it refuses, the count of the migrations of its steps and one write statement; an accepted merge adds neither (FR-009, FR-020, R7).

**Constraints**: a calculation must not hold the diff lock while its validations run; the merge never waits for a calculation and never reuses a stored result; the time to live of the lock does not limit how long a calculation runs; a text of `refusals` holds no node ID (FR-022)

**Scale/Scope**: about 10 new backend modules, 15 changed ones, one graph migration, 4 front-end files, 8 knowledge and user doc pages. A validation record stores at most `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` failing nodes

The upgrade removes a core kind from the stored schema when `deprecated_models` marks it absent
(R13).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I. Schema-Driven Integrity**: passes. Two core kinds are removed from the schema definitions,
  and the generated files are regenerated, not edited. The owner decided the removal in the brief.
- **II. Branch-Safe by Default**: passes. The result is one record per branch, deleted with the
  branch. The validations read the merge view (`is_isolated=False`) for the steps and the branch
  view for the data-diff constraints, as the merge does. The migration deletes the nodes of the two
  removed kinds, which are branch-agnostic, with a hard delete: see Complexity Tracking.
- **III. Type Safety & Explicit Contracts**: passes. Frozen dataclasses for the reading and the
  result; queries return typed data through `get_data()`; the GraphQL contract is written before
  the code ([contracts/graphql.md](contracts/graphql.md)).
- **IV. Test Discipline**: passes with two deviations. Unit and component tests are planned, and
  one functional test (R14). No end-to-end test is added, because this feature adds no view, and no integration
  Docker test is added: see Complexity Tracking.
- **V. Query Performance & Efficiency**: passes. Parameterized statements, each record written in
  one statement, pages for steps and validations, no query per step.
- **VI. Security & Input Boundaries**: passes. The query and the mutation need an authenticated
  account; failing node IDs go through the existing filter on the viewer's permissions; a refusal
  of the result names a number of nodes and no node ID (FR-022, R2); a stored error names a stage
  and holds no text of an exception.
- **VII. Simplicity & Maintainability**: passes. No new dependency. The calculation reuses
  `MergeSchemaPlanBuilder`, the two detectors, `BeforeMergeCheck` and `MergeConstraintValidator`.
  The result has its own repository instead of a second shape in the staged statements (R4).

**After Phase 1 design**: the same result. The design added two stored properties (R8), and no
new gate.

## Decisions taken with the owner on 2026-12-17

The first version of this plan took five decisions that the specification did not state. The owner
decided each one, and the specification now holds them.

1. **The calculation of the checks goes on after a refusal** (R3, FR-021). A refused step does not
   stop the validations of the steps before it.
2. **The migrations of a step are counted on the nodes that the merge migrates** (R7, FR-020). The
   result lists the steps of both directions. A migration whose count cannot be known is listed
   without a count, with its reason.
3. **A calculation that waits for a worker reads `RUNNING` with a waiting stage** (R5, FR-019),
   until the time of the setting `main.merge_failure_grace_period_seconds` has passed since the
   request. After that time it reads `FAILED` with its own error text, and a worker that starts it
   later calculates nothing. Once a worker started it in time, only the lock tells whether it runs.
   No status is added.
4. **The pipeline calls the component behind the mutation** (R11, FR-006), as it submits its other
   checks. With a Git merge conflict it requests no calculation, as today.
5. **A calculation holds the diff lock only while it updates and reads the diff** (R10, FR-005,
   FR-009). A merge that starts at that moment waits for it, and never for the validations or the
   counts. The diff lock has no time to live, so a worker that stops at that moment leaves it held
   until the scheduled cleanup of locks deletes it.

## Decisions taken with the owner on 2026-12-19

1. **The merge runs only the checks that its decision needs** (R3, FR-021). It stops at its first
   refusal, so a merge refused for a conflict on data runs no validation.
2. **A refusal of the merge lists every refusal that the merge has already read** (FR-021), so a
   refused step no longer hides a change on a renamed field or kind.
3. **The merge stores a pre-merge result only when it can store a complete one** (R4, R7, FR-009).
   A merge that its validations refuse counts its migrations, then stores the result. Any other
   merge stores none.
4. **A merge refused for a conflict on data or a violated data-diff constraint records a refused
   merge application** (FR-014), with no step when the branch has no schema change.
5. **The kinds `CoreSchemaValidator` and `CoreSchemaCheck` stay in the schema as deprecated** for
   this release (R13, FR-016).

Two effects outside the backend follow from FR-016 and are in scope of this plan:

- four front-end files stop naming `CoreSchemaCheck` and `CoreSchemaValidator`, and one component
  is removed, because no node of these kinds exists after the upgrade. IFC-3745 adds the views of
  the schema checks and is released together with this feature;
- the SDK keeps both kinds in its generated protocols for this release. A change to
  `infrahubctl protocols` on the SDK repository comes before the removal of the kinds.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3714-pre-merge-checks/
├── plan.md              # This file
├── research.md          # Phase 0: decisions R1 to R15
├── data-model.md        # Phase 1: records, states, in-memory types
├── quickstart.md        # Phase 1: how to validate the feature
├── contracts/
│   └── graphql.md       # Phase 1: additions and removals on the static contract
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
backend/infrahub/
├── core/
│   ├── schema_change/
│   │   ├── before_merge/                 # new package
│   │   │   ├── reader.py                 # BeforeMergeReader: the reads of the diff
│   │   │   ├── step_validator.py         # BeforeMergeStepValidator
│   │   │   ├── migration_counter.py      # BeforeMergeMigrationCounter
│   │   │   ├── record_builder.py         # BeforeMergeRecordBuilder
│   │   │   ├── runner.py                 # BeforeMergeCalculationRunner: lock, stages, diff lock
│   │   │   ├── out_of_date_reader.py     # BeforeMergeOutOfDateReader
│   │   │   ├── protocols.py
│   │   │   ├── models.py                 # BeforeMergeReading, BeforeMergeFacts, BeforeMergeResult
│   │   │   ├── repository.py             # BeforeMergeResultRepository
│   │   │   ├── selection_hash.py         # SchemaConflictSelectionReader
│   │   │   ├── state_reader.py           # BeforeMergeCalculationStateReader
│   │   │   ├── requester.py              # BeforeMergeResultRequester
│   │   │   └── tasks.py                  # flow calculate_before_merge_result: builds the runner
│   │   ├── queries/before_merge.py       # new statements of the result
│   │   ├── queries/branch_deletion.py    # also delete the data validations of an impact
│   │   ├── queries/impact.py             # stage write; remove stage on complete and fail
│   │   ├── constants.py                  # lock, grace time, stage and error texts
│   │   ├── enums.py                      # SCHEMA_IMPACT_HAS_VALIDATION
│   │   ├── staging/migration_counter.py  # counts on the node IDs of a scope
│   │   ├── models.py                     # stage, two stored properties, out-of-date comparison
│   │   ├── record_serializer.py          # new properties
│   │   ├── history_reader.py             # page of the data validations of an impact
│   │   ├── replay/validation_runner.py   # outcome builder shared with the constraint validator
│   │   ├── staging/impact_builder.py     # split into PlannedStepValidator and PlannedStepMigrationCounter
│   │   ├── staging/calculator.py         # writes its stages
│   │   └── factory.py                    # builders of the new components
│   ├── merge/
│   │   ├── schema_gate.py                # calculate, store, then raise in today's order
│   │   ├── graph_merger.py               # raise the constraint refusal from the gate result
│   │   ├── constraints.py                # read_constraints, validate, validations
│   │   └── builder.py                    # wiring
│   ├── migrations/graph/m087_delete_schema_validators.py
│   ├── graph/__init__.py                 # GRAPH_VERSION 87
│   ├── schema/definitions/core/propose_change_validator.py   # two kinds removed
│   └── constants/infrahubkind.py
├── graphql/
│   ├── types/schema_change.py            # stage, data_validations, descriptions
│   ├── queries/schema_change.py          # resolver on stored records
│   ├── mutations/schema_change.py        # calls the requester
│   ├── resolvers/schema_change.py        # out_of_date, merge_application, target_version, scope
│   ├── loaders/schema_change.py          # data validations, target versions
│   ├── middleware.py                     # mutation allowed during a merge
│   └── static_before_merge/              # deleted
├── proposed_change/tasks.py              # request in the pipeline; Schema Integrity removed
├── proposed_change/models.py
└── workflows/catalogue.py                # one workflow added, one removed

backend/tests/
├── unit/core/schema_change/before_merge/
├── component/core/schema_change/before_merge/
├── component/core/merge/                 # acceptance scenarios, SC-001 and count checks in helpers.py
├── component/core/migrations/graph/
├── component/graphql/{queries,mutations}/
└── functional/schema_change/            # one test through the API

frontend/app/src/entities/{diff,navigation}/   # four references and one component removed
schema/schema.graphql, backend/infrahub/core/protocols.py, frontend generated types   # regenerated
dev/knowledge/backend/, docs/docs/, changelog/
```

**Structure Decision**: the feature lives in the existing backend packages. The calculation, its
records and its flow go in a new package `core/schema_change/before_merge/`, beside
`core/schema_change/staging/`, which holds the same parts for the staged impact. The merge keeps its
gate in `core/merge/` and calls the new package.

## Order of the work

Each item leaves the branch in a state where its own tests pass.

1. Merge the static contract branch and regenerate the two generated front-end files (R1).
2. Records: enumeration values, constants, model rules, serializer, `BeforeMergeResultRepository`
   and its statements, deletion with the branch (R4, R8, data model).
3. `stage` for the staged calculation (R9).
4. Split of `MergeConstraintValidator` and the shared outcome builder (R2).
5. The scoped count: the test that compares each count with what the merge records, then the
   node IDs in `MigrationImpactCounter` and the shared function that builds the two scopes (R7).
6. `BeforeMergeReader`, `BeforeMergeStepValidator`, `BeforeMergeMigrationCounter` and the
   selection hash (R2, R3, R6, R7, R8).
7. The merge gate runs the validations, raises at its first refusal and stores a result only when
   its validations refuse the merge; SC-001 check in the merge tests.
8. The lock, the state reader, the requester and the flow (R5, R9, R10, R11).
9. GraphQL: resolvers on stored records, `stage`, `data_validations`, `out_of_date`,
   `merge_application`, `target_version`; delete the static package (R12).
10. The pipeline requests the calculation; the Schema Integrity check, its model and its workflow
   are removed (R11, R13).
11. The migration deletes the nodes of the two kinds, and the kinds are described as deprecated,
    with the regenerated files, the front-end references and the end-to-end test line (R13).
12. Knowledge docs, user docs, reference docs and changelog fragments (R15).

## Complexity Tracking

Two deviations from the constitution, each with its reason.

- **Principle II, hard delete in the migration.** The graph migration deletes only the nodes of
  the two kinds. The kinds stay in the core schema as deprecated (R13). A hard delete is
  needed because SC-004 asks that no node exists, and because each run of the Schema Integrity
  check added history to these nodes. Simpler alternative rejected: no graph migration, where the
  nodes and their history stay in the database and a failed validator still refuses the merge of
  its proposed change.
- **Principle IV, no end-to-end test.** This feature adds no view; the Checks tab views are
  IFC-3745, which owns their end-to-end tests. The existing end-to-end test of the checks stays,
  without its wait for "Schema Integrity". Simpler alternative rejected: an end-to-end test that
  calls GraphQL only, which the functional tests already cover in one process.
- **Principle IV, no integration Docker test.** FR-019 depends on a lock that one process holds and
  another reads. A component test covers it with two lock registries on one Redis: one takes the
  lock, the other reads it. The reader takes a clock in its constructor and the runner takes the
  time to live as an argument, so no test waits 60 or 180 seconds (R14). Simpler alternative rejected: none is simpler; the
  alternative is a test on the full stack that stops a task worker, which takes minutes for each
  run.
