# Implementation Plan: Stage a schema change on a branch, view its impact, then apply or discard it

**Branch**: `ifc-3621-stage-schemas` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Branches from**: `develop`, which holds the IFC-3623 work since its pull request was merged
(`01464e0240`, 2026-12-11): the impact record, validation records, failing nodes, `plan_direction`
and `StepValidationRunner`. This branch holds no commit of its own; it is moved to the latest
commit of `origin/develop` before the first task, and the code references of
[research.md](research.md) are checked again then.

**Input**: [spec.md](spec.md), from the idea brief for
[IFC-3621](https://opsmill.atlassian.net/browse/IFC-3621), project D1 of the design document
[INFP-719](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633).

## Summary

A schema owner cannot view what a schema change will do to a branch's data before it runs.
`POST /api/schema/check` returns the diff and the failing constraint messages, but not the
migrations, the nodes they change, the values they delete, or which nodes fail which constraint.

This plan lets the schema owner stage one schema change on a branch, read its impact, then apply
or discard it:

- `POST /api/schema/stage` builds the operations of a schema file against the branch's current
  schema, stores them as a schema change with the status `staged`, and starts a workflow that
  calculates the impact. Nothing in the branch's schema or data changes.
- The impact is the existing `SchemaChangeImpact` record with the new type `staged`, written for
  the first time: one `direct` step with planned migration records, each with a count of nodes and
  deleted values per kind, and validation records with their failing nodes. The counts come from
  the selection of each migration's own queries, run without the write.
- The impact also lists the operations that no longer fit the branch's current schema, and reads
  `out_of_date` when the branch's schema or `branched_from` changed, and `data_changed` when a
  node of a named kind changed since the calculation.
- `InfrahubSchemaChange(status: [STAGED])` returns the staged change with two new fields,
  `impact` and `expected_version`.
- Three mutations recalculate, apply and discard. The apply recalculates, refuses on a failing node
  or an invalid operation, and otherwise applies the change through the schema update path of a
  load, which rolls back completely on failure.
- While a change is staged, a merge of the branch is refused until the change is applied or
  discarded, and a schema load and the dropdown and enum mutations are refused without `force`. A
  Git repository sync passes `force`.
- An apply holds a lock of its branch that names its worker, and sets the branch to `APPLYING`,
  which blocks every change on the branch until the apply ends. When the rollback of a failed
  update does not complete, or a detection task finds that the worker stopped, the branch takes
  `APPLY_FAILED` and stays blocked until an operator runs `infrahub recover apply`, which rolls the
  apply back, leaves the change staged and reopens the branch.
- `staged=true` on three schema GET endpoints returns the schema the staged change would produce,
  built in memory and cached in each worker.

[research.md](research.md) holds the decisions and their reasons.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, Pydantic 2, Graphene, Prefect, `aiodataloader`. No new
dependency.

**Storage**: Neo4j. No new vertex label. One new edge type outside the branch-aware model
(`SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`), new fields on `SchemaChangeImpact` and
`SchemaChangeMigration`, new enumeration values, and one new range index,
`SchemaChangeImpact(uuid)` ([data-model.md](data-model.md)). No graph migration: no release holds
the records.

**Testing**: pytest 9. Unit tests without a database for the operation checker and the impact
builder; component tests through testcontainers for the queries, the migration counts and the
GraphQL layer; functional tests for the acceptance scenarios; benchmarks in
`backend/tests/benchmark/intensive/` ([research.md](research.md), R15 and R16).

**Target Platform**: Linux server, API servers and task workers

**Project Type**: backend service, with one SDK and `infrahubctl` change in a separate repository

**Performance Goals**: SC-001, the times of `POST /api/schema/check` and of the impact
calculation, by part, on the same file and data, reported with no threshold; SC-003, the first `staged=true` read on a worker
processes the schema once, with its time reported, and a repeated read takes the same time as a normal read.

**Constraints**:

- The calculation writes no schema and no data. Its validations read the branch view
  (`is_isolated=True`), as a schema load does.
- The count of a migration and its write must render the same selection
  (`MigrationSelectionQuery`), so the count matches what the apply changes (SC-002).
- A Prefect flow takes identifiers only and returns nothing
  (`dev/guidelines/backend/prefect-payloads.md`).
- The staged schema cache must see a load, a replacement or a discard made on another worker on
  the next request, with no message between workers (spec FR-018).
- The SDK's `schema.load` gets `force`, and `infrahubctl schema load` gets `--force`, in a pull
  request on `opsmill/infrahub-sdk-python` that merges before the submodule pointer moves here
  (`AGENTS.md`, "Submodules").

**Scale/Scope**: one new back-end package, `core/schema_change/staging/`; changes to the schema
change repository, history reader, serializer, migrations, three schema GET endpoints, the schema
load endpoint, six existing GraphQL mutations, the GraphQL middleware and types; three new GraphQL
mutations, one new REST endpoint, two new workflows, one new subcommand `infrahub recover apply`.
No front-end work. `infrahubctl schema load --force` comes with the SDK pull request.

## Constitution Check

*GATE: passed before Phase 0 research, checked again after Phase 1 design.*

| Principle | Assessment |
| --- | --- |
| **I. Schema-Driven Integrity** | Pass. Staging writes no schema and no data. The apply validates every constraint of the candidate on the branch's data immediately before it applies, refuses on any failing node or invalid operation, and applies through `SchemaUpdateCoordinator.execute`, which rolls the schema and the data back on failure. No generated file is edited by hand. |
| **II. Branch-Safe by Default** | Pass. The records are outside the branching model. Merge behaviour is specified: a merge ignores staged changes (IFC-3623 FR-030), and a merge of a branch with a staged change is refused until the change is applied or discarded. A discard, a replacement and a branch deletion hard-delete standalone records, as the IFC-3623 work already does for its records; the owner decided on 2026-12-04 that the principle covers branch-aware graph data only. The data change check reads the branch and the global branch with the edge `from` and `to` filters of each edge type. |
| **III. Type Safety & Explicit Contracts** | Pass. The GraphQL, REST and internal contracts are in [contracts/](contracts/) before implementation. Records and values are frozen dataclasses, statuses and reasons are enumerations, every query returns a typed result. |
| **IV. Test Discipline** | Pass, with two items justified in "Complexity Tracking": no end-to-end test, because the feature has no user interface, and no Integration Docker test, although the apply runs schema migrations (owner, 2026-12-12). Each tier is used for what it can prove (research R15). Existing schema fixtures are reused (`tests/functional/schema_change/shared.py`, `tests/helpers/schema/`). |
| **V. Query Performance & Efficiency** | Pass. All Cypher is parameterized. The migration counts run at the same time with a bound, each in its own session. The data change check is one query for all kinds, read through the `from` and `to` indexes, and reads at most `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT` changed edges. Records are created in bulk in one statement. Failing nodes are read in pages and limited to 1,000 per validation. SC-001 and SC-003 are measured. |
| **VI. Security & Input Boundaries** | Pass. Stage, recalculate, apply and discard need `manage_schema`, plus `edit_default_branch` on the default branch. The staged change and its impact need an authenticated account, as `InfrahubSchemaChange` does. `staged=true` keeps the access rule of the schema endpoints. Failing nodes are filtered by the view permission. Refusal texts hold schema names and counts, not node values. |
| **VII. Simplicity & Maintainability** | Pass with the items in "Complexity Tracking". The impact builder takes planned steps because the spec requires it for project N (FR-005); nothing else is made general for N. |

**After Phase 1 design**: no new violation. The design adds no dependency, no setting and no
vertex label.

**Gates that need approval before implementation** (`AGENTS.md`, "Ask First", and
`backend/AGENTS.md`): the new index, the new record fields and edge type, the GraphQL changes, the
new REST endpoint and REST parameters, and the permission checks. The spec lists them under
"Governance gates crossed", and the owner accepted them, including the refusal of every merge of a
branch with a staged change, with no `force` (owner, 2026-12-15; research R11). The owner also
decided that a migration lists only the kinds whose nodes it would change, and the example of spec
FR-004 was corrected (owner, 2026-12-12; research R7). No item is open before `/speckit-tasks`.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3621-stage-schema-changes/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── staged-schema-change.graphql
│   ├── rest-api.md
│   └── internal-interfaces.md
├── checklists/
│   └── requirements.md
└── tasks.md                 # created by /speckit-tasks
```

### Source Code (repository root)

```text
backend/infrahub/
├── core/
│   ├── schema_change/
│   │   ├── models.py                     # + fields on SchemaChangeImpact and SchemaChangeMigration
│   │   ├── enums.py                      # + staged impact type, impact status, invalid reason, apply type, edge type
│   │   ├── constants.py                  # + lock namespace and TTL, count concurrency
│   │   ├── record_serializer.py          # + the new fields
│   │   ├── repository.py                 # + staging, discard and apply queries
│   │   ├── impact_repository.py          # new: SchemaChangeImpactRepository
│   │   ├── history_reader.py             # + impact steps; constraint name filter on validations
│   │   ├── factory.py                    # + factories of the staging components
│   │   └── staging/                      # new package
│   │       ├── operation_checker.py      # StagedOperationChecker
│   │       ├── migration_counter.py      # MigrationImpactCounter
│   │       ├── impact_builder.py         # SchemaChangeImpactBuilder
│   │       ├── calculator.py             # StagedImpactCalculator
│   │       ├── applier.py                # StagedSchemaChangeApplier
│   │       ├── apply_admission.py        # StagedApplyAdmission: may the apply start
│   │       ├── apply_gate.py             # StagedApplyGate: the staged change and the state of its apply
│   │       ├── apply_lock_reader.py      # StagedApplyLockReader: the apply lock and its holder
│   │       ├── apply_state.py            # StagedApplyState: an apply runs, stopped, or none; refusal texts
│   │       ├── branch_schema_reader.py   # BranchSchemaReader: the stored schema of a branch
│   │       ├── apply_recoverer.py        # StagedApplyRecoverer
│   │       ├── data_change_checker.py    # StagedDataChangeChecker, DataChangedQuery
│   │       ├── impact_data_change_reader.py  # StagedImpactDataChangeReader
│   │       ├── guard.py                  # StagedSchemaChangeGuard
│   │       ├── staged_schema.py          # StagedSchemaProvider
│   │       ├── staged_schema_cache.py    # the per-worker cache, its getter and clear
│   │       └── tasks.py                  # the two flows
│   ├── migrations/
│   │   ├── query/selection.py            # deleted_item; count_changes returns deleted counts
│   │   ├── shared.py                     # SchemaMigration.count_changes
│   │   └── schema/*.py, schema/tasks.py  # one query-choice method per overriding migration; shared construction
│   └── graph/index.py                    # SchemaChangeImpact(uuid)
├── schema/load_applier.py                # the refresh and event send move into a notifier that the apply reuses
├── api/schema.py                         # stage_schema; staged on three GET endpoints; force on load_schema
├── graphql/
│   ├── mutations/schema_change.py        # new: the three mutations
│   ├── mutations/branch.py               # BranchMerge: the guard
│   ├── mutations/proposed_change.py      # ProposedChangeMerge and the update to merged: the guard
│   ├── mutations/schema.py               # dropdown and enum mutations: force
│   ├── types/schema_change.py            # impact type, kind counts, impact and expected_version, constraint_name
│   ├── resolvers/schema_change.py, loaders/schema_change.py
│   ├── middleware.py                     # discard allowed on need-rebase and during a merge
│   └── schema.py                         # registration
├── workflows/catalogue.py                # two workflow definitions
├── git/integrator.py                     # force=True on the SDK schema load
├── cli/recover.py                        # infrahub recover apply
├── message_bus/messages/refresh_registry_staged_schema.py   # RefreshRegistryStagedSchema
├── message_bus/operations/refresh/registry.py               # its handler: clear the branch's cache entry
├── events/branch_action.py               # BranchDeletedEvent also sends RefreshRegistryStagedSchema
├── events/schema_change_action.py        # new: the staged, discarded and applied events
├── graphql/types/event.py                # SchemaChangeEvent in EVENT_TYPES
└── exceptions.py                         # StagedSchemaChangeRefusedError, StagedSchemaChangeNotFoundError, StagedSchemaChangeInvalidError

python_sdk/infrahub_sdk/schema/__init__.py   # force on load (separate pull request, then the pointer)

backend/tests/
├── unit/core/schema_change/staging/
├── component/core/schema_change/, component/core/migrations/schema/, component/graphql/
├── functional/schema_change/test_staged_schema_change.py
└── benchmark/intensive/test_staged_schema_impact.py, test_staged_schema_reads.py

schema/schema.graphql, schema/openapi.json        # regenerated
frontend/app/src/shared/api/                     # generated types regenerated
dev/knowledge/backend/schema-change-staging.md   # new; schema-changes.md, schema-change-merge.md, branch-status.md updated
docs/docs/schema/                                # guide on staging and applying a schema change
changelog/                                       # fragments
dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md   # notes on T083, T084, T088, T089, T093 (FR-020)
```

**Structure Decision**: the feature adds `core/schema_change/staging/` next to `replay/`, because
its components use the planner, the records and the migrations, and the merge must not import them.
The impact repository sits beside the other repositories in `core/schema_change/`, because project
N writes `before_merge` impacts through it.

## Delivery order

The work is delivered as a stack of four pull requests, because one pull request would hold too
many changes to review (owner, 2026-12-12). The first pull request targets `develop`, and each
later one targets the branch of the one before it. Each ends with its tests passing, and carries its own documents, generated files and changelog
fragments. The four merge into `develop` in order and ship in the same release, so the three user
stories are released together (spec, "User Scenarios"). Between two merges, `develop` can hold a
part of the feature, for example staging without the refusal of a merge. All four merge before the
next release is cut (owner, 2026-12-12), so no release holds part of the feature.

1. **Records and migration counts.** The enumeration values, the record fields, the edge type, the
   index, the serializer, the impact repository and the history reader changes; `deleted_item`,
   `SchemaMigration.count_changes`, the query-choice methods of the six overriding migrations and
   the shared construction; component tests, including those that compare each count with the
   write. No caller yet, and no user-visible change. (FR-005, FR-019, SC-002)
2. **The calculation and staging (User Story 1).** The operation checker, the counter, the impact
   builder, the calculator and its flow; `POST /api/schema/stage`; the recalculate and discard
   mutations; the GraphQL fields, `out_of_date` and `data_changed`; the SC-001 benchmark; the notes
   on the IFC-3623 tasks; the staged and discarded events and their GraphQL event type. (FR-001 to
   FR-011, FR-013, FR-014, FR-020, FR-022, SC-001)
3. **Apply and the refusals (User Story 2).** The apply queries of the repository, the applier,
   its flow and mutation; the guard on the three merge paths and in the merge flow; the guard and
   `force` on the schema load and the dropdown and enum mutations; the Git sync with `force` and
   the submodule pointer; the apply lock, the branch statuses `APPLYING` and `APPLY_FAILED` with
   their write block, the detection of a stopped apply and `infrahub recover apply`; the applied
   event with `SchemaUpdatedEvent` as its child. (FR-012 to FR-017, FR-021, FR-022)
4. **The staged schema view (User Story 3).** The provider, the cache, `staged=true` on the three
   GET endpoints, the broadcast that clears the cache, and the SC-003 benchmark. (FR-018, SC-003)

Pull request 4 needs only pull request 2, but stays on top of pull request 3 so the stack has one
line.

No pull request is opened before every phase is complete and reviewed (owner, 2026-12-12): the
four branches are pushed to preserve the work, with no pull request, so their history can still
be rewritten, and the four pull
requests and the SDK pull request for `force` are opened together. Until the SDK pull request
merges, the submodule pointer names the commit of its branch; pull request 3 merges after the
pointer is moved to the merged commit. A review runs after each group of tasks of a phase, for
correctness and for adherence to the testing, component design and Cypher guidelines
([tasks.md](tasks.md), "Reviews between and inside the phases").

## Risks

| Risk | What the plan does |
| --- | --- |
| A migration count drifts from its write | The count and the write call the same query-choice method and render the same selection; a component test per migration compares the count with what the write changes (research R7) |
| The calculation is much slower than `POST /api/schema/check` | The counts are extra read queries; they run at the same time with a bound. The SC-001 benchmark reports the time of each part, so the slowest is known |
| A calculation stores an impact for a replaced change | Every replacement deletes the impact first, and the completion write matches the impact and its staged change; a functional test replaces the change during a calculation (FR-010) |
| A worker's registry holds an older schema of the branch, after a lost broadcast | The calculation, the apply and the staged schema view read the schema through `BranchSchemaReader`, which compares the registry hash with the stored hash and refreshes the branch first; the impact stores the hash of the schema it used (research R5) |
| The SDK pull request is late | Only the merge of pull request 3 waits for it; the Git sync change is built and tested against the commit of the SDK branch |
| The worker of an apply stops partway, or the rollback of a failed update does not complete, leaving the new schema with partly migrated data and the apply `running` | The branch takes `APPLYING` during the apply and `APPLY_FAILED` when the rollback fails or a detection task finds that the worker named by the apply lock stopped; a write block refuses every change on the branch until `infrahub recover apply`, which rolls back the writes at the apply's timestamp and reopens the branch (research R19); tested by hand on a local stack and by component tests |

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| A query-choice method in six migrations that override `execute` | The count must take the same early returns and parameters as the write | Separate count logic in the counter would drift from the write, and SC-002 requires equal numbers |
| The impact builder takes planned steps, not a candidate | Spec FR-005 requires it, so project N reuses it | Calling `from_operations` directly would give N a second builder to write |
| A `running` impact stored at staging | The spec lists `running` as a status a client reads (FR-004) | Storing the impact only at the end leaves a client unable to tell a running calculation from none |
| A per-worker cache of staged schemas | SC-003 requires a repeated read to cost the same as a normal read | Building the schema on every request processes the whole schema each time |
| No end-to-end test (Principle IV) | The feature has no user interface; the spec puts front-end work out of scope | `tests/e2e/` holds browser tests, which have nothing to drive here; the functional tests cover the API scenarios |
| No Integration Docker test (Principle IV), owner, 2026-12-12 | CI runs `backend/tests/integration_docker/` on every backend pull request and the tests take long | The stopped apply is tested by hand on a local stack (quickstart, section 8); a component test covers the recovery's writes (research R15, R19) |
| A second `recover` subcommand and an apply lock | A stopped apply leaves the branch blocked and its data partly migrated, and only a rollback at the apply's timestamp restores it | Closing the stopped apply in the next request would keep the partial data; branch deletion cannot recover main (research R19) |
