# Implementation Plan: Ordered schema changes at merge, with their records and a before-merge result

**Branch**: `ifc-3623-replay-migrations-on-merge` | **Date**: 2026-11-25 | **Spec**: [spec.md](spec.md)

**Branches from**: `ifc-3614-migration-operation-link`, which holds `develop` and the stored link
from each migration record to the operations that caused it

**Input**: the idea brief `idea-brief-ifc-3623.md` for
[IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623), project F2 of the design document
[INFP-719](https://app.notion.com/p/402228b830258193b43ed097d965f633).

## Summary

A reviewer cannot view what a merge will run on the default branch, which nodes will refuse it,
or what a merge ran. A merge also combines the branch's schema loads into one calculation, which
damages data when a branch uses a name again.

This plan changes the merge and adds one stored result:

- The graph merge copies the branch's data and leaves out the schema vertices. The merge then runs
  one step for each schema change: first the default branch's schema changes on the nodes that
  the merge copied from the branch, then the branch's schema changes on the nodes that the default
  branch created after `branched_from`. Each step has its own timestamp and runs its migrations; a
  step of the branch's schema changes also saves the schema first. No step validates a constraint.
  After the last step, the merge validates once, on
  every node, the difference between the default branch's schema at `branched_from` and its schema
  after the last step, which holds the schema changes of both branches. A failure rolls the merge
  back.
- One planner builds the steps of both directions in memory before any write. It follows the
  renames of each side, leaves operations out with a reason, and states why a schema change
  cannot be applied.
- A step is a stored record between an application and a schema change. It holds its migration
  records, and in a before-merge result its validation records. A merge is one application with
  one step for each schema change. The records of the merge's final check hang from the
  application.
- The before-merge result is a stored record with the same steps. It validates each of the
  branch's schema changes on every node, without the constraints that a later schema change
  replaces. A reviewer requests it through a mutation and reads it through a query. The merge
  uses it to refuse before any write. The Schema Integrity check of a proposed change keeps its
  calculation; its only change is that it leaves out the schema vertices of the data diff
  (FR-018).
- A second query returns the latest merge application of a branch, by the branch's name, with
  any status. It also returns the applied application of a merged branch after the branch is
  deleted (FR-029).
- A graph migration raises the graph version, so the upgrade sets every open branch to
  `NEED_UPGRADE_REBASE`. The rebase of such a branch stores one or two schema changes that hold the
  branch's schema changes.
- Every rebase updates the names in the branch's stored operations for the kinds and fields that
  the default branch renamed.
- The combined calculation is removed from the merge in stage 6. The rebase and the Schema
  Integrity check of a proposed change keep it.
- Creating a branch is refused while a merge applies schema changes.

**Scope of this pull request (owner, 2026-12-07).** The stored before-merge result moved to a
following pull request: its calculation and workflow, the mutation
`SchemaChangeBeforeMergeResultCalculate`, the query `InfrahubSchemaChangeBeforeMergeResult`, the
package `core/schema_change/before_merge/` and the merge's use of a stored result. This pull
request holds the `SchemaChangeImpact` record and the deletion of a branch's impacts with their
steps and records; no code writes an impact. Before any write, the merge validates each of the
branch's schema changes itself and stores nothing (`UnstoredBeforeMergeCheck` in
`core/merge/before_merge_check.py`). The statements of this plan on the stored result describe the
following pull request. A refused merge lists no failing node in this pull request: its text names
each failed validation and its number of failing nodes, and ends with "Fix the nodes that fail
these validations, and merge again." Storing and reading the failing nodes of a refusal moves to
the following pull request with the before-merge result (owner, 2026-12-08; T095a).

The work is delivered in the order of "Delivery order" below. The tests of the schema save and of
the planner are written before the code that depends on them.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, Pydantic 2, Graphene, Prefect, `aiodataloader`. No new
dependency.

**Storage**: Neo4j. Three new vertex labels (`SchemaChangeStep`, `SchemaChangeValidation`,
`SchemaChangeImpact`), seven new edge types and two removed, outside the branch-aware
graph model. Six new range indexes ([research.md](research.md), R21). One graph migration that
changes no data, `m085_rebase_open_branches_for_schema_changes`, and `GRAPH_VERSION` 85
([research.md](research.md), R18). `GRAPH_VERSION` is 84 on `ifc-3614-migration-operation-link`,
which adds no graph migration; this branch is rebased on it.

**Testing**: pytest 9. Unit tests without a database for the planner, the name lineage and the
runners. Component and functional tests through testcontainers; the refusals of FR-021, FR-034
and FR-036 through the `BranchMerge` mutation are functional tests ([tasks.md](tasks.md), T073 to
T073c). One Integration Docker test: the recovery after a worker stops
([research.md](research.md), R22).

**Target Platform**: Linux server, API servers and task workers

**Project Type**: backend service

**Performance Goals**: the spec sets no limit (SC-007). The plan measures the duration of a merge
with 0, 1, 3 and 10 schema changes against today's merge, and names the slowest part
([research.md](research.md), R23). The cost that the design accepts: each step runs its own
migrations, each on the nodes of its direction only. The planner builds every candidate, and the
step runner builds the candidate of each step "branch on default branch" again on the saved
registry schema. Each candidate build processes the schema and links the causes
of IFC-3614.

**Constraints**:

- Merge recovery reverts every write of the merge window by timestamp. Every write of a step must
  carry the step's timestamp, and each step's migrations must receive the earlier timestamps
  (`dev/knowledge/backend/merge-failure-recovery.md`). The schema save of a step does not receive
  them ([research.md](research.md), R8).
- A flow parameter must not grow with the data. Node sets travel as a time window
  ([research.md](research.md), R7).
- The rebase must give the same schema and data as today. It keeps `MergeSchemaAnalyzer`, which
  the merge no longer uses, and shares the migration flow with the merge. This feature adds two writes of records to it
  ([research.md](research.md), R18 and R26).
- Each migration record is linked to the operations that caused it, matched by the operation's
  `position` in its schema change. A step that leaves out operations builds its candidate from
  fewer operations, so the planner maps each cause to the stored position when it builds the
  candidate, and the step runner does the same with the same function for a candidate it builds
  again ([research.md](research.md), R8).
- A refusal of a schema load reads the responses of the validation workflow through
  `ValidationRefusalRenderer`. A response that holds an error and no violation must refuse the
  load there too ([research.md](research.md), R12).
- `schema/schema.graphql` and the generated front-end GraphQL types must be regenerated, because
  CI checks both.
- The GraphQL contract of the schema change history changes shape. No release contains it, and
  the owner confirmed that stored records need no conversion.

**Scale/Scope**: one new back-end package, `core/schema_change/replay/` with its sub-package
`replay/deciders/`, 68 existing modules changed under `backend/infrahub/`, one graph migration and
one query. The package `core/schema_change/before_merge/`, its workflow, its query and its mutation
moved to a following pull request. No front-end work, no SDK change, no CLI command change, no
new setting.

## Constitution Check

*GATE: passed before Phase 0 research, checked again after Phase 1 design.*

| Principle | Assessment |
| --- | --- |
| **I. Schema-Driven Integrity** | Pass. Each step processes its schema and runs `validate_node_deletions` and `validate_update` before its migrations run. The before-merge result validates the branch's schema changes before any write, and a failure refuses the merge. After the last step, the final check validates the schema changes of both branches on every node, and a failure rolls the whole merge back. The before-merge result can report a wrong "Passes" (FR-015); the final check then enforces the constraint. During migration (owner, 2026-12-06), no step validates a constraint; while the steps run, the merge holds today's write protection and no branch can be created (FR-028), and a failure rolls back every step (FR-003, FR-032), so the database never keeps a state that breaks a constraint. Whether a reader can view the state between two steps while the merge runs is not known ([spec.md](spec.md), "Constitution alignment"). No generated file is edited by hand. |
| **II. Branch-Safe by Default** | Pass. The records are stored outside the branching model. A branch deletion hard-deletes them, which the principle permits. This feature also hard-deletes them at four moments that are not a branch deletion: the next merge of a branch deletes its merge application that is not applied (FR-011); a new calculation replaces the before-merge result (FR-016); the rebase that the upgrade forces replaces the schema changes that the branch loaded between the upgrade and that rebase (FR-022; [research.md](research.md), R18); the merge recovery deletes the copies on the default branch ([research.md](research.md), R10). The principle permits a hard delete for a branch deletion only, and does not say whether it covers records outside the branching model. The owner decided on 2026-12-04 that it covers branch-aware graph data only, as the code already reads it: records stored outside the branching model are already deleted for good: the diffs (`backend/infrahub/core/diff/query/delete_query.py`, `backend/infrahub/core/diff/query/save.py`) and the schema change records of a deleted branch (`backend/infrahub/core/schema_change/repository.py`). The constitution is not changed: these deletions are a deliberate exception to the text of the principle. `dev/knowledge/backend/schema-changes.md` is updated with the four moments. Every graph write of a step is on the default branch or the global branch, at the step's timestamp. The merge behaviour is specified and tested for each acceptance scenario. |
| **III. Type Safety & Explicit Contracts** | Pass. The GraphQL contract and the internal contracts are in [contracts/](contracts/) before implementation. Records are frozen dataclasses, statuses are enumerations, every query returns a typed result. |
| **IV. Test Discipline** | Pass. Each tier is used for what it can prove ([research.md](research.md), R22). The tests of the save and of the planner come first. One end-to-end test covers a refused merge of a proposed change, the existing view whose content changes; this test (T097) is skipped for now (owner, 2026-12-07). |
| **V. Query Performance & Efficiency** | Pass. All Cypher is parameterized. A step's records are created in bulk. Failing nodes are limited to 1,000 for each validation and read in pages. Kinds and labels of failing nodes are read for one page of validations in one query. Six indexes cover the new lookups. The deletion of records runs in batches. |
| **VI. Security & Input Boundaries** | Pass. The query of the latest merge application and the query of the schema change history need an authenticated account; so do the mutation and the query of the before-merge result, which moved to a following pull request. The IDs and the detail text of failing nodes are returned only for kinds that the viewer can view ([research.md](research.md), R16). The refusal text of a merge holds schema names and counts, not node values. |
| **VII. Simplicity & Maintainability** | Pass with six justified items, in "Complexity Tracking". |

**After Phase 1 design**: no new violation. The design adds no dependency and no setting.

**Gates that need approval before implementation** (`AGENTS.md`, "Ask First"): the new records
and their edges, the graph migration, the new indexes, the GraphQL changes, the permission rule of
FR-017, and the branch lifecycle changes (FR-022, FR-026, FR-028). [spec.md](spec.md),
"Governance gates crossed", lists each of them. One approval covers them all, and it comes before
the first task that changes the records ([tasks.md](tasks.md), "Gates").

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3623-replay-migrations-on-merge/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── schema-change-merge.graphql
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
│   │   ├── models.py                     # + SchemaChangeStep, SchemaChangeValidation, SchemaChangeImpact
│   │   ├── enums.py                      # + step, validation, left-out, type enumerations; edge types
│   │   ├── constants.py                  # + failing node limit, page sizes, nodes listed by FR-034
│   │   ├── record_serializer.py          # + the three new records
│   │   ├── repository.py                 # steps in every write; reads of applied schema changes; rebase and upgrade writes
│   │   ├── merge_application_repository.py   # new: MergeApplicationRepository
│   │   ├── impact_repository.py          # new: SchemaChangeImpactRepository (moved to a following pull request)
│   │   ├── protocols.py                  # new: BranchDiffReader, StoredSchemaReader, MergeSchemaPlanSource, MergeApplicationStore
│   │   ├── history_reader.py             # pages of steps, validations, failing nodes; migrations of an operation through the step
│   │   ├── validation_refusal.py         # selects the failed responses with has_failed
│   │   ├── candidate.py                  # from_operations(enforce_update_support, operation_positions)
│   │   ├── application_migration_recorder.py   # reports to a step
│   │   ├── difference_builder.py         # new: SchemaDifferenceOperationBuilder
│   │   ├── rebase_updater.py             # new: RebaseSchemaChangeUpdater
│   │   ├── factory.py
│   │   ├── replay/                       # new package
│   │   │   ├── name_lineage.py           # SchemaNameLineage, SchemaNameLineageBuilder
│   │   │   ├── name_mover.py             # SchemaOperationNameMover
│   │   │   ├── conflict_resolutions.py   # SchemaConflictResolutionReader
│   │   │   ├── planner.py                # SchemaReplayPlanner, SchemaReplayPlan, PlannedStep
│   │   │   ├── side_reader.py            # SchemaReplaySideReader
│   │   │   ├── side_replay.py            # Replay, Decisions, SideOperation, AddedKey
│   │   │   ├── schema_reader.py          # ReplaySchemaReader
│   │   │   ├── target_namer.py           # SchemaReplayTargetNamer
│   │   │   ├── refusals.py               # ReplayRefusalWriter
│   │   │   ├── step_builder.py           # SchemaReplayStepBuilder
│   │   │   ├── deciders/                 # Decider and its eight implementations, in the order of factory.py
│   │   │   ├── validation_runner.py      # StepValidationRunner
│   │   │   ├── renamed_field_detector.py # RenamedFieldChangeDetector
│   │   │   └── step_runner.py            # SchemaReplayStepRunner
│   │   └── before_merge/                 # new package (moved to a following pull request)
│   │       ├── calculator.py             # BeforeMergeResultCalculator
│   │       ├── impact_builder.py         # SchemaChangeImpactBuilder
│   │       ├── freshness.py              # BeforeMergeResultFreshness, BranchChangeCounter
│   │       ├── run_finder.py             # BeforeMergeRunFinder
│   │       └── tasks.py                  # the calculation flow
│   ├── merge/
│   │   ├── schema_gate.py                # new: MergeSchemaGate, MergeSchemaGateResult
│   │   ├── schema_step_applier.py        # new: MergeSchemaStepApplier
│   │   ├── conflict_gate.py              # new: DataConflictGate and its two implementations
│   │   ├── schema_plan_builder.py        # new: MergeSchemaPlanBuilder
│   │   ├── orchestrator.py               # calls apply; rolls back with the step timestamps of the raised error, closes the application; raises MergeFailedError with a reason
│   │   ├── before_merge_check.py         # new: BeforeMergeCheck, UnstoredBeforeMergeCheck
│   │   ├── schema_vertex_metadata.py     # new: SchemaVertexMetadataCopyQuery, SchemaVertexMetadataRepository
│   │   ├── stored_schema_reader.py       # new: DatabaseStoredSchemaReader; its dependency builder is in dependencies/builder/merge/
│   │   ├── graph_merger.py               # gate; data diff constraints only
│   │   ├── constraints.py                # validate() without the schema arguments
│   │   ├── rollback_handler.py           # step timestamps
│   │   ├── failure_recoverer.py          # reads step timestamps, undoes the copies
│   │   ├── failure_identifier.py         # sets the application of a dead merge to failed
│   │   ├── schema_analyzer.py            # loses has_schema_changes
│   │   ├── start_gate.py, write_blocker.py   # the protection says whether the merge applies schema changes
│   │   └── builder.py
│   ├── diff/merger/merger.py             # leaves out schema vertices; rollback at all timestamps
│   ├── migrations/
│   │   ├── schema/models.py              # node_scope, operation_ats, step_id
│   │   ├── schema/tasks.py               # resolves the scope, applies it by branch support, passes operation_ats
│   │   ├── schema/*.py, query/*.py       # migrations read only the schemas they are given
│   │   ├── schema/node_scope.py          # new: MigrationNodeScope, resolver, query
│   │   └── graph/m085_rebase_open_branches_for_schema_changes.py   # new, no data change
│   ├── schema/update_coordinator.py      # step_id, node_scope, operation_ats; takes the migration runner
│   ├── schema/migration_runner.py        # new: SchemaUpdateMigrationRunner
│   ├── diff/merger/exclusion_plan.py     # skips schema vertices
│   ├── validators/                       # detail, error
│   ├── branch/data_deleter.py            # unchanged call; the query behind it changes
│   └── graph/index.py                    # five indexes (SchemaChangeImpact(uuid) moved to a following pull request); GRAPH_VERSION in core/graph/__init__.py
├── graphql/
│   ├── types/schema_change.py            # steps, validations, failing nodes, result
│   ├── queries/schema_change.py          # + InfrahubSchemaChangeMergeApplication; InfrahubSchemaChangeBeforeMergeResult moved to a following pull request
│   ├── mutations/schema_change.py        # new: SchemaChangeBeforeMergeResultCalculate (moved to a following pull request)
│   ├── resolvers/schema_change.py        # + FailingNodeViewFilter and the new resolvers
│   ├── loaders/schema_change.py
│   ├── schema.py                         # registration, authentication list
│   └── middleware.py                     # mutation allowed during a merge (moved to a following pull request)
├── workflows/catalogue.py, constants.py  # the workflow and its tag (moved to a following pull request)
├── api/schema.py, cli/db.py, core/branch/tasks.py   # step_id; validation errors; the rebase calls the updater; merge_branch builds the conflict gate from proposed_change_id and passes it through _do_merge_branch
├── graphql/mutations/branch.py           # BranchCreate refused during a merge with schema changes, before it submits
├── graphql/mutations/tasks.py            # merge_branch_mutation no longer checks conflicts; the merge does, after the plan
├── proposed_change/tasks.py              # the Schema Integrity check leaves out the schema vertices of the data diff (T064b)
├── core/branch/creator.py                # BranchCreator refuses under the lock of the merge's start gate
├── cli/recover.py                        # recoverer with the repository
├── exceptions.py                         # MergeSchemaChangesRefusedError, MergeSchemaStepFailedError, MergeFinalCheckFailedError, RebaseSchemaChangeRecordsError; a reason on MergeFailedError
├── core/schema_change/recorder.py, application_runner.py   # step_id
├── pools/schema_number_pool_upserter.py  # unchanged: the planner refuses a NumberPool attribute added to a kind that the other side renamed, or to a generic that such a kind inherits (NumberPoolDecider)
└── graphql/auth/query_permission_checker/default_branch_checker.py   # the mutation is exempt (moved to a following pull request)

backend/tests/
├── unit/core/schema_change/replay/, before_merge/ (moved to a following pull request)
├── unit/core/merge/
├── component/core/schema_change/, core/merge/, core/diff/merge/, core/migrations/, graphql/
├── functional/schema_change/, functional/merge/, functional/proposed_change/
├── integration_docker/
└── benchmark/intensive/

tests/e2e/                                # one test: refused merge of a proposed change (T097, skipped for now: owner, 2026-12-07)

schema/schema.graphql                     # regenerated
frontend/app/src/shared/api/graphql/generated/   # regenerated
dev/knowledge/backend/schema-changes.md (split), schema-change-candidates.md (new), schema-change-merge.md (new), schema-change-causes.md, merge-schema-checks.md, merge-failure-recovery.md, branch-status.md
docs/                                     # pages on merging a branch with schema changes
changelog/                                # fragments
```

**Structure Decision**: the feature extends `backend/infrahub/core/schema_change/` and
`backend/infrahub/core/merge/`. The planner, the validation runner and the step runner are in
`core/schema_change/replay/`, because the ordered application at rebase will use them and must
not import the merge. The components that know about a merge are in `core/merge/`.

## Delivery order

Each stage ends with its tests passing. The stages are merged together, as one pull request. The
fix of the rebase after a rename, [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697),
follows it in a second pull request, stacked on it, in the same release (FR-035). The tests that
rebase after a rename on the default branch go with that fix ([tasks.md](tasks.md), "Follow-up:
the rebase after a rename").

1. **Step records and their contract.** The step record, the type and the statuses of an
   application, the migration flow reporting to a step, the GraphQL `steps` field, the deletion of
   a branch's records. A load behaves as before and stores one step. (FR-008, FR-009, FR-013)
2. **The graph merge without schema vertices, and the save of one step.** Tests first. (FR-020)
3. **The planner.** Name lineage, name mover, conflict resolutions, both directions, replaced
   constraints, tests first. (FR-006, FR-021, FR-024)
4. **Node scope, earlier timestamps, and what the validators return.** `MigrationNodeScope`,
   `operation_ats` in the migration flow, migrations that read only their given schemas, `detail` and
   `error`. (FR-001, FR-010, FR-012, FR-031)
5. **The rebase additions and the forced rebase.** `RebaseSchemaChangeUpdater`, the difference
   builder, the graph migration. (FR-022, FR-026, FR-027)
6. **The merge.** `MergeSchemaGate`, `MergeSchemaStepApplier`, the step runner, the gate with
   validations that are not stored, the final check, the copies, the rollback, the recovery, no branch creation during
   a merge with schema changes, the query of the latest merge application of a branch, the copy
   of the schema vertices' metadata before the first save, the refusals of a value changed on a
   renamed field and of a reference to a renamed kind, the conflict check moved from the
   `BranchMerge` mutation into the merge, after the plan (`DataConflictGate`), and the check of the
   data diff that leaves out the schema vertices.
   The combined calculation leaves the merge. The Schema Integrity check of a proposed change
   keeps its calculation and leaves out the schema vertices of the data diff (T064b), and one test
   runs it on one merge that this feature newly accepts (a one-time run covers the others). (FR-001 to FR-004, FR-006 to FR-012,
   FR-018, FR-023, FR-025, FR-028, FR-029, FR-032 to FR-034, FR-036; User Story 1)
7. **The before-merge result.** The impact record, the calculator, the workflow, the mutation, the
   query, the permission filter, the use by the merge. (FR-005, FR-014 to FR-017, FR-019, FR-030;
   User Story 2) Moved to a following pull request (owner, 2026-12-07), except the impact record
   and its deletion, which this pull request holds; the permission filter is in this pull request
   for the failing nodes of a merge application.
8. **Documents, the benchmark and the changelog.** (SC-007)

Stage 3 starts after the tests of stage 2 pass. Stage 5 needs stages 1 and 3. Stage 6 needs stages 1 to 5: the merge must not leave the schema
vertices out before every open branch has its records. Stage 7 needs stage 6.

## Risks

| Risk | What the plan does |
| --- | --- |
| A wrong node set changes data without an error (design document, F2). | The set for the branch's schema changes is the one that the second spike ran, read on the global branch too, and every node of the kind for branch-local data (R7). The set for the default branch's schema changes is wider than the spike's, by the owner's decision, and has its own functional test with a node that existed before the branch. The functional tests compare the data of every node, and SC-003 counts the nodes of each migration. |
| The save by name with the schema vertices left out was not run in a spike. | Stage 2 comes before the planner and the merge, with its tests first. |
| A migration of a step that misses an earlier timestamp makes the rollback restore wrong vertex metadata. | One component test rolls back a merge whose two steps' migrations stamp the same data vertex. |
| The schema save keeps today's node write queries, which overwrite `updated_at` without keeping the previous value ([research.md](research.md), R8). | `SchemaVertexMetadataCopyQuery` copies the metadata of every schema vertex once before the first save, and the rollback restores from the copy (FR-033). T058 rolls back two steps that save the same schema vertex, and the benchmark prints the duration of the copy. |
| The planner's rules for names are new: the design document states them for conflicts only. | Unit tests for each rule in both directions, and one functional test for a rename on the default branch with a change on the branch. |
| Stage 1 changes the shape of records and of a contract that merged code uses. | Stage 1 changes no behaviour of a load, and the existing tests of the schema change history are updated in the same stage. |
| A step that leaves out an operation links its migration records to the wrong operation, with no error, because the candidate numbers the operations from 0. | The planner maps each cause to the stored position, and the step runner uses the same function for the candidate it builds again, with unit tests of a step that leaves out its first operation and a component test of the stored links. |
| The candidate builds of a merge with many schema changes take longer than its migrations, because each one processes the schema, builds the derivation records and links the causes. | The benchmark prints the candidate builds as one part ([research.md](research.md), R23). A step "default branch on branch" already uses the planner's candidate. When the builds are the slowest part, a step "branch on default branch" could save the planner's candidate as it is, once a test shows that the save gives the same stored schema (R8). |
| A migration reads the schema that the branch it writes holds in memory, which lacks the branch's names in a step "default branch on branch", and fails or skips the profile and template nodes of a kind ([research.md](research.md), R8). | T036a runs every migration type with a kind that only its given schemas hold, before the step runner uses them. Not covered by the migration: a `NumberPool` attribute added to such a kind. The planner refuses the merge that would reach it ([research.md](research.md), R8, "The number pool path"; T032a). |
| Branch-local data never goes through the graph merge, so a step that uses the window misses the nodes that existed before the branch ([research.md](research.md), R7). | Migrations of branch-local data run on every node of the kind; T036b and the integration test of FR-001 cover a branch-local kind, a branch-local attribute and a branch-agnostic kind. |
| The worker stops between the write of the copies and the `MERGED` status. | The recovery undoes the copies ([research.md](research.md), R10), tested at component tier by T058. |
| A value that the branch changed on a field that the default branch renamed is lost with no error: the graph merge writes it on the attribute that the rename closed (prototype, 2026-12-05; [research.md](research.md), R29). | The merge refuses this case, and the reverse case, before any write (FR-034; T073b), with unit tests of the detection (T073a) and functional scenarios for both refusals. The rebase that the first message asks for works after a rename only with IFC-3697, which the release needs (FR-035). |
| The Schema Integrity check of a proposed change keeps the combined calculation, and a proposed change with a failing check is not merged. Its only change is that it leaves out the schema vertices of the data diff (T064b). A merge that this feature newly accepts can stay refused through a proposed change. | One functional test runs the check for one case. A one-time run of the cases of SC-001 and the cleared refusals of FR-021 and FR-024 records their conclusions in the pull request description and in `dev/knowledge/backend/merge-schema-checks.md` ([research.md](research.md), R17). |

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| A step record between an application and a schema change | FR-008, FR-009, and a skipped step that must stay after its branch is deleted | Edge properties lose the skipped step, and give the before-merge result a second shape ([research.md](research.md), R1) |
| A planner for two directions, with a name lineage | The nodes that came from the branch hold data under the branch's names, so the default branch's schema changes must be applied to the branch's schema | Running the default branch's migrations from its own history finds nothing on those nodes when the branch renamed the element, with no error ([research.md](research.md), R5) |
| A node scope resolved inside the flows | The payload rule forbids a flow parameter that grows with the data | Passing the ID list, as the spike did, stores it with each flow run ([research.md](research.md), R7) |
| Two locks for one calculation at a time (moved to a following pull request) | FR-017: a second request must return the running task, and the merge and a requested calculation must not calculate at the same time | A workflow concurrency limit covers all branches together ([research.md](research.md), R15) |
| `SchemaChangeImpact` has an `impact_type` with one value | FR-030: D1 stores the impact of a staged schema change as a second impact of the same branch | A record type named for the before-merge result: every reader, the branch deletion and the rules on the parent of a step would then list each record type ([research.md](research.md), R28) |
| `PlannedStep.saves_schema`, which this feature could derive from the direction | FR-030: a step of D1 saves the schema with the direction `direct`, which a merge never plans | Deriving it from the direction: D1 would then change the contract of the planner and of the step runner |

## Decisions of the owner on 2026-11-26

The critique of 2026-11-25
([critiques/critique-20261125-2320.md](critiques/critique-20261125-2320.md)) raised these points.
The answers are in [spec.md](spec.md), "Clarifications".

| Point | Decision | Where |
| --- | --- | --- |
| Constraints of a step checked against data in its final shape | The before-merge result skips a constraint that a later schema change replaces; one final check after the last step | [research.md](research.md), R9 |
| Stored operations in names from before a rebase | The rebase updates the names | R26 |
| Schema change of a branch open at the upgrade | Created by the forced rebase, not by a migration | R18 |
| The upgrade marks no branch | One graph migration raises the graph version | R18 |
| Nodes for the default branch's schema changes | Every node that the merge copied from the branch | R7 |
| Branch created during a merge | Refused while a merge applies schema changes | R27 |
| Dropdown or enum list changed on both branches | A conflict; the reviewer selects one list | R24 |

## Decisions of the owner on 2026-12-01

The owner reviewed this plan. The answers are in [spec.md](spec.md), "Clarifications".

| Point | Decision | Where |
| --- | --- | --- |
| Constraints validated at each step of a merge | None. The before-merge result validates each of the branch's schema changes before any write | R9 |
| What the final check of a merge validates | The difference between the default branch's schema at `branched_from` and after the last step, which holds the schema changes of both branches | R9 |
| Linking a failure of the final check to a schema change | Not required. The failure is recorded on the application | R9 |

## Decisions of the owner on 2026-12-03

The owner answered three points on how a schema owner clears a refused merge. The answers are in
[spec.md](spec.md), "Clarifications".

| Point | Decision | Where |
| --- | --- | --- |
| Both branches added the same kind with different definitions | The addition is compared once, with the later operations of the same branch on the kind. A later removal on the branch leaves the addition out. The decision also covered an attribute and a relationship until the decision of 2026-12-07 (below) | R5 |
| Both branches renamed the same kind or relationship | Only the two last names are compared. Equal names leave the branch's renames out. The decision also covered an attribute until the decision of 2026-12-07 (below) | R5 |
| The branch removed an element that the default branch changed | Refused as today. The error names the two ways out | R5 |

## Decisions of the owner on 2026-12-04

The owner reviewed what this feature changes in the checks of a proposed change, and what the two
later issues can change. The answers are in [spec.md](spec.md), "Clarifications".

| Point | Decision | Where |
| --- | --- | --- |
| The Schema Integrity check of a proposed change | Not changed. It keeps today's combined calculation until project M of the design document. On 2026-12-05 the owner added one exception: the filter of T064b (table below) | R17 |
| A merge of a proposed change that the schema changes refuse | `MergeSchemaChangesRefusedError` is a `MergeRefusedError`. The merge returns its message and writes nothing to the Schema Integrity check | R11 |
| What the two later issues can change | They only add. No existing field, edge type, enumeration value or GraphQL field is renamed, removed or given another meaning | R28 |
| What a migration reads, in a step that applies the default branch's schema changes with the branch's names | Only the schemas it is given (FR-031) | R8 |
| Nodes for branch-local and branch-agnostic data | A migration of branch-local data runs on every node of its kind on the default branch; the window also reads the global branch | R7 |
| The order of the merge of a proposed change | Unchanged: its Data Integrity check runs before the merge plans the schema changes | spec, Clarifications |
| The error of a merge that fails after its first write | `MergeFailedError` with a reason, for every failure; no error that the user reads for the final check (FR-032) | R10 |
| A field that the default branch renamed and the branch changed, in the check of the data diff | Not validated before the merge; the final check finds a failure and the merge rolls back. Replaced on 2026-12-05 by FR-034, which refuses such a merge before any write (table below); only a kind that the default branch renamed still relies on the final check | R11, R24, R29 |
| Hard deletes of records outside the branching model | Principle II covers branch-aware graph data only, as the code already reads it; the constitution is not changed | "Constitution Check" |
| A check of the branch's graph version at the merge | Not added; the status `NEED_UPGRADE_REBASE` refuses the merge (FR-027) | R11 |
| The node write queries that the schema save uses | Unchanged; the merge copies the metadata of every schema vertex once before the first save, and the copies are not cleared (FR-033) | R8 |
| The order of the checks before any write | As R11: the plan, the data conflicts, the validations of the before-merge result, the data diff constraints | R11 |
| Where a branch creation is refused during a merge | In the workflow that writes the branch, under a lock that the merge's start gate also takes | R27 |

## Decisions of the owner on 2026-12-05

The owner reviewed the run of a prototype of the merge on a local Infrahub stack
([prototype-findings.md](prototype-findings.md)). The answers are in [spec.md](spec.md),
"Clarifications".

| Point | Decision | Where |
| --- | --- | --- |
| A value that one branch changed on a field that the other branch renamed | Refused before any write, in both directions, with the two messages of FR-034. Detection reads the planner's renames and the changed fields and conflicts of the diff, and runs no query on the nodes | R29 |
| The conflict check of the `BranchMerge` mutation | Moves into the merge: for a direct merge, every conflict, resolved or not, refuses the merge right after the plan, so the errors of FR-021, FR-024, FR-034 and FR-036 come first. The merge of a proposed change keeps its gate (owner, 2026-12-06) | R6, R11 |
| The check of the data diff before the merge | Leaves out the diff nodes of the four schema kinds, as the graph merge does | R11, item 4 |
| The Schema Integrity check of a proposed change | One exception to FR-018: the constraints that it builds from the data diff leave out the diff nodes of the four schema kinds (T064b) | R17 |
| An addition that the target side already has | A kind or element that the target side added after `branched_from`, found through the name lineage, not by name in its current schema | R5 |

## Decision of the owner on 2026-12-07

The owner decided on the defect that T060 found: a node from before the branch held two attributes
of one name after a merge in which both branches added the attribute ([tasks.md](tasks.md),
T060a).

| Point | Decision | Where |
| --- | --- | --- |
| Both branches add an attribute or a relationship of the same name to a kind | Refused before any write, whatever the two definitions. A later removal on the branch, or a later rename of an attribute on the branch to a name that the default branch did not add, still merges | R5 |
| Both branches renamed the same attribute to the same name | Refused before any write, because the functional test with a node from before the branch showed two attributes of that name. A kind renamed to the same name on both branches is not changed. A relationship was not changed on 2026-12-07, and is refused since 2026-12-08 (below) | R5 |

## Decision of the owner on 2026-12-08

The owner stated the rule for relationship names: every relationship needs a unique name on a
given schema ([tasks.md](tasks.md), T060b).

| Point | Decision | Where |
| --- | --- | --- |
| One branch adds an attribute or a relationship under the name that the other branch gave another element of the kind by a rename | Refused before any write, with an error that names both elements. When the branch added the element, a later removal or a later rename of it on the branch still merges | R5 |
| Each branch renamed a different attribute or a different relationship of a kind to the same name | Refused before any write, with an error that names both elements | R5 |
| Both branches renamed the same relationship to the same name | Refused before any write, as for an attribute: the diff reports no conflict for it, and the merge went through | R5 |

## Decisions of the owner on 2026-12-06

The answers are in [spec.md](spec.md), "Clarifications", and in
[prototype-findings.md](prototype-findings.md), "Spec changes from the prototype: status".

| Point | Decision | Where |
| --- | --- | --- |
| Today's rebase fails after the default branch renamed an element | A bug, [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697), fixed after this feature in a pull request stacked on it, in the same release. No release holds this feature without it (FR-035). The tests that rebase after a rename go with the bug. First decided on 2026-12-05 as a fix on `develop` before this feature | R29; [tasks.md](tasks.md), "Follow-up: the rebase after a rename" |
| A relationship or a kind whose `peer`, `inherit_from` or other kind-naming property (`parent`, `children`, `hierarchy`, and any other in the schema definitions) names a kind that the other side renamed | Refused before any write, in both directions (FR-036; agreed on 2026-12-04, written on 2026-12-06). What the user does when the branch renamed the kind is settled in IFC-3697, because finding it needs a rebase after a rename | R5 |
| The `updated_at` and `updated_by` of the schema vertices after a failed schema load outside a merge | Not in this feature: [IFC-3698](https://opsmill.atlassian.net/browse/IFC-3698) | spec, "Changes this specification needs in other documents" |
| Three component tests that call the graph merge alone | Moved to the full merge, and combined into one merge if the full merge makes them noticeably slower (T073d) | [tasks.md](tasks.md), T073d |
| The open choices of the planner | The reason of the earlier operations of a differing addition, the values that the comparison ignores, and the step that holds the refusal of FR-021 | R5, "Choices where the rules above are open" |

## Decisions that the sources do not state

Each one is in [research.md](research.md) with its reason.

The owner reviewed these on 2026-12-04:

- an operation is moved through the renames of the other side, for every operation and not only
  for conflicts (R5);
- the four left-out reasons `added_and_removed_on_*` and `already_renamed_on_*`, which the
  decisions of 2026-12-03 need (R5);
- a name inside a value, and an element inherited from a generic, follow the renames too (R5);
- the copies on the default branch are written once, after the last step (R3);
- a validation record stores a detail text for each stored failing node (R12; FR-010);
- the out-of-date mark is calculated when the result is read (R13);
- the merge also compares the resolutions of the conflicts before it uses a stored result (R14);
- the schema change that the forced rebase creates has the source `upgrade` and no application,
  and replaces a schema change that the branch loaded between the upgrade and its rebase (R18).
  The upgrade happens once, and schema loads must stay allowed on a branch in
  `NEED_UPGRADE_REBASE`, because a conflict that blocks its rebase can need one;
- for an addition whose target the default branch already has: a later rename to a name that the
  default branch does not have adds the element with its last name, as today's merge does, and
  leaves the rename out with `included_in_addition`; a refusal of a kind is stored on the step of
  the last schema change that changes the kind, and a refusal of an attribute or a relationship on
  the step of its addition (R5; the second part since 2026-12-07).

Every decision of this list has been reviewed.

## Open points of the plan

- Which merges the Schema Integrity check, which keeps its calculation, refuses through a proposed change, while the
  `BranchMerge` mutation accepts them, is not known until the one-time run of T064a. T064a ran on
  2026-12-07: no case that it ran ended with a failing Schema Integrity check
  ([t064a-schema-integrity-conclusions.md](t064a-schema-integrity-conclusions.md)).
- Whether the branch's diff lists a node of a branch-agnostic kind created from the branch, so
  that the default branch's schema changes reach it, is not known until T062 runs (R7). T062 found
  that such a node already holds the default branch's new attribute before the merge, because the
  schema load on the default branch reads the global branch; the step "default branch on branch"
  runs its migration on 0 nodes ([tasks.md](tasks.md), T062).
- Whether a Git branch import refused during a merge creates the branch at the next
  synchronization is not known until T059 runs (R27). The test of T059
  (`backend/tests/integration/git/test_sync_branch_during_merge.py`) asserts that the next
  synchronization imports the branch.
- What the user does when the branch renamed a kind and the default branch added a reference to
  it (FR-036) is not known. Finding it needs a rebase after a rename, so IFC-3697 settles it
  ([tasks.md](tasks.md), "Follow-up: the rebase after a rename").

## What later work reuses

The owner decided on 2026-12-04 that two later issues, each with its own design, build on this
feature, and that this feature must serve them without a change of shape (FR-030;
[research.md](research.md), R28). A later issue only adds; it renames, removes or gives another
meaning to nothing that this feature defines.

- Project D1 of the design document, staging: a schema owner stages one schema change on any
  branch, the default branch included, views its impact, then applies or discards it.
- Project M of the design document: the Schema Integrity check of a proposed change is calculated
  from the before-merge result. It keeps `CoreSchemaValidator` and `CoreSchemaCheck` and writes
  them from the stored result. This feature changes no code of the check except the filter of T064b (FR-018).

What this plan does for them:

| Part | What it does | For |
| --- | --- | --- |
| `SchemaChangeImpact` with `impact_type` | One record type for every calculated impact, one for each branch and type; every read of its steps and records starts from its ID | D1 |
| `SchemaReplayPlanner.plan_direction` | The rules for one direction are the contract; `plan` calls it twice. One test calls it with the direction `direct` and the default branch's schema as the target | D1, the ordered application at rebase |
| `PlannedStep.saves_schema` | The step runner chooses its candidate by whether the step saves the schema, not by the direction of a merge | D1 |
| The step's `target_version` (moved to a following pull request), and the descriptions of its statuses and directions | Named for the target branch of the step, not for the default branch | D1 |
| The out-of-date mark (moved to a following pull request) | Compares only the facts that an impact stores | D1 |
| `SchemaChangeImpactBuilder` (moved to a following pull request) | Takes the planned steps, the branch whose data the validations read, the data view, the impact type and the facts. It reads no diff and names no default branch | D1 |
| Reads of a branch's schema changes | Select the status `applied`, so a schema change with the status `staged` changes nothing in a merge or a rebase | D1 |
| `BeforeMergeResultCalculator.calculate` (moved to a following pull request) | The only code that stores a `before_merge` impact | Project M |

Not built here, and added by the later issues:

- for D1: the type `staged`, a calculation status, node counts, left-out reasons that name one
  side, and the apply of a staged schema change;
- for project M: the conversion of a stored impact to the conflicts of the Schema Integrity check,
  the edge and the GraphQL field of a validation that hangs from an impact directly, the call of
  the calculator from the pipeline, and every write to `CoreSchemaValidator` and
  `CoreSchemaCheck`.
