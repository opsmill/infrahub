---

description: "Tasks to replace the Schema Integrity check of a proposed change with the pre-merge schema checks"
---

# Tasks: Replace the Schema Integrity check of a proposed change with the pre-merge schema checks

**Input**: design documents in `dev/specs/ifc-3714-pre-merge-checks/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/graphql.md](contracts/graphql.md), [quickstart.md](quickstart.md)

**Tests**: requested. Each requirement of the spec names how it is verified, and research R14 lists
the tests. Write each test before the code it covers and watch it fail first.

**Organization**: one phase for each user story. The three stories are released together; their
order sets the order of the work.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel with the other [P] tasks of the same group (different files, no
  dependency on an open task)
- **[Story]**: the user story of the task (US1, US2, US3)

## Rules for every task

### Before you change code

- Read the docs that `AGENTS.md` names for the area: `dev/knowledge/backend/schema-change-merge.md`,
  `merge-schema-checks.md`, `schema-change-staging.md`, `query-pattern.md`,
  `dev/guidelines/checks-pipeline.md`.
- Follow `dev/guidelines/backend/python.md`, `component-design.md`, `testing.md`,
  `calls-per-item.md`, `prefect-payloads.md`, `exceptions.md` and `dev/guidelines/constants.md`.
- Docstrings and comments follow `dev/guidelines/code-doc-style.md`: no requirement ID (FR-, R, SC-),
  no ticket ID and no spec term in code, comments or test names.
- Do not edit generated files by hand. Regenerate them (see `AGENTS.md`, "Generated Files").

### Component design

- Each new component takes its collaborators as required constructor parameters and exposes one
  entry method that takes only the entities it works on. Settings, the lock registry
  (`lock.registry`), the clock and out-of-domain clients are resolved in the factory in
  `backend/infrahub/core/schema_change/factory.py` or `backend/infrahub/core/merge/builder.py` and
  passed as plain values or interfaces.
- The new components in `before_merge/` depend on protocols in
  `backend/infrahub/core/schema_change/before_merge/protocols.py` (or the existing
  `MergeSchemaPlanSource` and `BeforeMergeCheck`), never on concrete classes of `core/merge`. Only the
  factories import both packages.
- A Prefect flow resolves its getters at its top, builds one component through a factory and calls
  it. Its payload holds identifiers only, and it returns nothing.
- Persistence goes through a repository and `Query` classes whose `get_data()` returns a typed
  `*QueryResult` that the repository maps.

### Tests

- Put a test in the smallest tier that can detect the failure (`dev/guides/backend/choosing-tests.md`):
  decisions over supplied values in unit tests with doubles; queries, locks and persistence in
  component tests; a functional test only for the one outcome that needs the whole pipeline.
- Unit-test doubles are recording or failing implementations of the protocols, kept in
  `backend/tests/unit/core/schema_change/before_merge/helpers.py` (or the existing
  `backend/tests/unit/core/merge/helpers.py` for the merge), never `unittest.mock`. A unit test that
  needs a lock uses `InfrahubLockRegistry(local_only=True)`. Time comes from an injected clock that
  the test advances; no test sleeps.
- Group component tests that share a schema or data into a class with `scope="class"` fixtures on
  the `_scope_class` variants. Methods may build on each other in definition order.
- Create records through the repositories and builders of this feature, never with Cypher written
  for the test. Reuse `backend/tests/component/core/merge/helpers.py`,
  `backend/tests/component/core/schema_change/helpers.py` and the schemas of
  `backend/tests/helpers/schema/`.
- Extend the existing test module of a component before starting a new one. Run only the tests that
  a task touches, one Docker-backed suite at a time. Do not run the whole component suite; CI runs it.
- Do not test that code no longer calls something or that a removed kind has no node. Do not assert
  on elapsed time: a measurement goes in `backend/tests/benchmark/` and the pull request.

## Path conventions

- Backend code: `backend/infrahub/`
- New package: `backend/infrahub/core/schema_change/before_merge/`
- Tests: `backend/tests/{unit,component,functional}/`
- Front end: `frontend/app/src/`

---

## Phase 1: Setup (shared infrastructure)

**Purpose**: put the static GraphQL contract on this branch, so that every later task writes against
the type names and field names that the front-end team uses (research R1).

- [X] T001 Merge the branch `ifc-3714-before-merge-static-result` at `5c81003379` into `ifc-3714-pre-merge-checks`. Two files conflict: `frontend/app/src/shared/api/graphql/generated/graphql-cache.d.ts` and `frontend/app/src/shared/api/graphql/generated/graphql-env.d.ts`. Resolve them by regenerating, not by editing: `uv run invoke schema.generate-graphqlschema`, then `cd frontend/app && pnpm codegen && pnpm codegen:graphql`. Check afterwards that `schema/schema.graphql` holds the query `InfrahubSchemaChangeBeforeMergeResult`, the mutation `SchemaChangeBeforeMergeResultCalculate`, `refusals` and `merge_application` on `InfrahubSchemaChangeImpact`, and `target_version` on `InfrahubSchemaChangeStep`.
- [X] T002 Confirm the merged branch is green before any change: run `uv run invoke lint`, `cd frontend && pnpm biome:fix`, and the tests that the static branch added (find them with `git diff --name-only bd2ff5462e 5c81003379 -- backend/tests`). Fix any failure before Phase 2.

---

## Phase 2: Foundational (blocking prerequisites)

**Purpose**: the records of the pre-merge result, their statements, their in-memory types and the
builder that turns one into the other. Every user story reads or writes them (data-model.md,
research R4, R8).

**⚠️ CRITICAL**: no user story work starts before this phase is complete.

### Enumerations and constants

- [X] T003 [P] Add `SCHEMA_IMPACT_HAS_VALIDATION = "SCHEMA_IMPACT_HAS_VALIDATION"` to `SchemaChangeEdgeType` in `backend/infrahub/core/schema_change/enums.py`. It links a data-diff validation to its impact; such a validation has no step and no cause edge.
- [X] T004 [P] Add the named constants of research R5 and R9 to `backend/infrahub/core/schema_change/constants.py`:
  - `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE = "schema-change-before-merge-result"`;
  - `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS = 60`;
  - the stage texts `SCHEMA_CHANGE_IMPACT_STAGE_WAITING` ("Waiting for a worker to start the calculation"), `SCHEMA_CHANGE_IMPACT_STAGE_DIFF_UPDATE` ("Updating the diff of the branch"), `SCHEMA_CHANGE_IMPACT_STAGE_READ` ("Reading the branch and its schema"), `SCHEMA_CHANGE_IMPACT_STAGE_OPERATION_CHECK` ("Checking the operations"), `SCHEMA_CHANGE_IMPACT_STAGE_PLANNING` ("Planning the schema change"), `SCHEMA_CHANGE_IMPACT_STAGE_VALIDATION` ("Running the validations"), `SCHEMA_CHANGE_IMPACT_STAGE_MIGRATION_COUNT` ("Counting the migrations"), `SCHEMA_CHANGE_IMPACT_STAGE_STORE` ("Storing the impact");
  - `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR`: states that the calculation stopped before it ended;
  - `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR`: states that no worker started the calculation within the time of the setting `main.merge_failure_grace_period_seconds`. The text differs from the stopped error;
  - `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_SUBMIT_ERROR`: states that the calculation could not be started, as `StagedImpactCalculationSubmitter` states for a staged impact;
  - one `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_*_ERROR` text for each stage the pre-merge calculation runs (diff update, read, validation, migration count, store), each naming its stage and holding no text of an exception.

### Stored records

- [X] T005 [P] Write unit tests in `backend/tests/unit/core/schema_change/test_models.py` for the new rules of `SchemaChangeImpact` and `SchemaChangeStep`, quoted from data-model.md, parameterized with the dataclass case pattern:
  - "only a `running` impact holds `stage`": building a `done` or `failed` impact with a `stage` raises;
  - "a `done` impact of type `before_merge` holds `branched_from`, `schema_hash` and `default_branch_schema_hash`": building one without any of the three raises;
  - "`invalid_operations` and `schema_error` stay empty for this type";
  - `target_version` (integer or absent) is "set for a `branch_on_default` step that applies an operation and is not `conflict` or `not_checked`": any other step with a `target_version` raises.
- [X] T006 Add to `backend/infrahub/core/schema_change/models.py`, so that T005 passes:
  - `SchemaChangeImpact.stage: str | None`, `default_branch_schema_hash: str | None`, `staged_schema_change_id: str | None`;
  - `SchemaChangeStep.target_version: int | None`;
  - the rules of T005 in `SchemaChangeImpact.__post_init__` and the `__post_init__` of the step.
- [X] T007 Store and read the four new properties in `backend/infrahub/core/schema_change/record_serializer.py`. A record stored before this feature has none of them and reads as `None`. Add no unit case: the repository tests of T011 read them back from storage.

### In-memory types and the record builder

- [X] T008 [P] Create `backend/infrahub/core/schema_change/before_merge/__init__.py` and `backend/infrahub/core/schema_change/before_merge/models.py` with frozen dataclasses (data-model.md, "In-memory types"):
  - `BeforeMergeFacts`: `calculated_at`, `branched_from`, `schema_hash`, `default_branch_schema_hash`, `staged_schema_change_id`, `resolutions_hash`, `branch_version`, `default_branch_version`;
  - `BeforeMergeReading`: the `MergeSchemaPlan`, the refusals that belong to no step (count texts with no node ID, and the texts the merge raises), the data-diff constraints with their conflicted fields, the node IDs of the two migration scopes (research R7, R10), and the facts;
  - `BeforeMergeStepValidation`: a `PlannedStep`, its status (`SchemaChangeStepStatus`), its validation outcomes and its `target_version`;
  - `BeforeMergeValidation`: the step validations in order, the data-diff validation outcomes, and what the merge raises from (the validation outcomes by schema change, the constraint result);
  - `BeforeMergeMigrationCounts`: the planned migrations of each step, by step position, each with its counts or its reason for no count;
  - `BeforeMergeResult`: the reading, the validation and the counts, with a property `is_refused` that is true when `refusals` is not empty, a step is `CONFLICT`, or a data-diff validation did not pass;
  - `RequestedCalculation`: `started: bool`, `task_id: str | None`.
- [X] T009 [P] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_record_builder.py` for `BeforeMergeRecordBuilder.build(result, user_id)`: one `SchemaChangeStep` for each step, `default_on_branch` first, with `position` counted from 0 across both directions; each step's migrations with their `kind_counts` or `kind_counts_unknown_reason`; each step's validations; the data-diff validations with no step; at most `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` failing node IDs and the total for each validation; the facts on the impact.
- [X] T010 Write `BeforeMergeRecordBuilder` in `backend/infrahub/core/schema_change/before_merge/record_builder.py`: it turns a `BeforeMergeResult` into the records that the repository stores (`BeforeMergeRecords`: the impact, its steps with their migration and validation records, and its data validations). T009 passes.

### Repository and statements

- [X] T011 Write component tests in `backend/tests/component/core/schema_change/before_merge/test_repository.py` (create the `__init__.py` files), in one class that shares a branch and its schema and builds records with `BeforeMergeRecordBuilder`; the methods may run in order:
  - `start` deletes the `before_merge` impact of the branch with its steps, their migration and validation records and its data validations, and creates a `running` one with the waiting stage; it returns the new ID;
  - after five `start` calls the branch holds one pre-merge result (SC-003);
  - `set_task`, `set_stage`, `complete` and `fail` write only to a `running` impact of that ID, and return False after a later `start` or `store_done` replaced it;
  - `complete` and `fail` remove `stage`;
  - `store_done` replaces the earlier impact with a `done` one and its records;
  - read back from storage: each step linked to the impact and to the schema change it read, `position` from 0, each data validation linked by `SCHEMA_IMPACT_HAS_VALIDATION` with no cause edge, the four new properties;
  - `get` returns the impact of the branch or `None`, and never the staged impact of the branch.
- [X] T012 Write the `Query` classes in `backend/infrahub/core/schema_change/queries/before_merge.py`, one for each operation of T011, parameterized, each with a typed `*QueryResult`, with the write lock of the impact vertex taken before the write as the staged statements in `queries/impact.py` take it. Each statement that writes to a running impact matches only `status = "running"` and returns whether it wrote. `start` and `store_done` each run in one statement.
- [X] T013 Write `BeforeMergeResultRepository` in `backend/infrahub/core/schema_change/before_merge/repository.py` with `start(branch, at, user_id)`, `set_task(impact_id, task_id)`, `set_stage(impact_id, stage)`, `complete(impact_id, records)`, `fail(impact_id, error)`, `store_done(branch, records)` and `get(branch)`, on the `Query` classes of T012 and `SchemaChangeRecordSerializer`. Declare the write methods that the merge and the runner use as protocols in `backend/infrahub/core/schema_change/before_merge/protocols.py`. Add `build_before_merge_result_repository(db)` to `backend/infrahub/core/schema_change/factory.py`. T011 passes.
- [X] T014 Delete the data validations of a pre-merge result with its branch: extend `SchemaChangeDeleteByBranchQuery` in `backend/infrahub/core/schema_change/queries/branch_deletion.py` to the validations linked by `SCHEMA_IMPACT_HAS_VALIDATION`. Add the case to `backend/tests/component/core/schema_change/test_delete_by_branch.py`.

**Checkpoint**: the records can be built, written, replaced, read and deleted with their branch.

---

## Phase 3: User Story 1 - Know whether a proposed change can merge, and why not (Priority: P1) 🎯 MVP

### Goal

The pipeline stores a pre-merge result. Reviewers read the steps, validations and refusals through
GraphQL. A merge checks current data and replaces the result only when validation blocks the merge
and it can save a complete result. The upgrade deletes Schema Integrity records and keeps both
deprecated kinds available.

**Independent test**: on a branch that makes `serial` mandatory on `DcimDevice`, with a device created
on main after `branched_from` and no serial, run the pipeline, read
`InfrahubSchemaChangeBeforeMergeResult`, then merge, and compare the two outcomes (T065).

The calculation is three components, each with one entry method: `BeforeMergeReader` reads
everything that comes from the diff, under the diff lock; `BeforeMergeStepValidator` runs the
validations; `BeforeMergeMigrationCounter` counts the migrations. The merge gate calls the three in a
row. `BeforeMergeCalculationRunner`, which the flow builds, calls them and writes a stage before each.

### Data-diff constraints in two parts (research R2)

- [X] T015 [US1] Move the code that builds a `ValidationOutcome` from a validator response out of `StepValidationRunner` into a module-level function in `backend/infrahub/core/schema_change/replay/validation_runner.py`; `StepValidationRunner` calls it. The existing tests under `backend/tests/unit/core/schema_change/replay/` keep passing unchanged.
- [X] T016 [US1] Write the tests first in `backend/tests/unit/core/merge/test_constraint_validator.py`, then split `MergeConstraintValidator` in `backend/infrahub/core/merge/constraints.py` into `read_constraints(plan)` (the diff reads: changed nodes and fields, conflicted fields) and `validate(constraints, conflicted_fields)`. Its result gains `validations`: one `ValidationOutcome` for each constraint, built by the function of T015. Add a case where two nodes created on each branch violate a uniqueness constraint and `validations` holds one failed outcome with both node IDs. Keep `GraphMerger` working by calling both parts in a row until T035. The component merge tests of a unique value (`backend/tests/component/core/merge/test_merge_of_a_unique_value_*.py`) keep the real database coverage.

### Refusals that name a number of nodes and no node ID (FR-022, research R2, R3)

- [X] T017 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/replay/` for `RenamedFieldChangeDetector` and `RenamedKindNodeChangeDetector`: each refusal record gains a count text built from `nodes_total` that holds no ID from `node_ids`; `message` does not change. Also test whether each detector accepts a plan that holds a refused step; if one does not, record it in research R3 (`dev/specs/ifc-3714-pre-merge-checks/research.md`), and T025 runs that detector only for a plan with no refused step.
- [X] T018 [US1] Add the count text to the refusal records in `backend/infrahub/core/schema_change/replay/renamed_field_detector.py` and `backend/infrahub/core/schema_change/replay/renamed_kind_node_detector.py`. T017 passes.

### Scopes, counts and the split of the impact builder (FR-020, FR-013, research R7)

- [X] T019 [US1] Move the code that builds the two migration scopes out of `MergeSchemaStepApplier._run_steps` in `backend/infrahub/core/merge/schema_step_applier.py` into a method of `MigrationNodeScopeResolver` in `backend/infrahub/core/migrations/schema/node_scope.py`, which owns the scope data. The method takes the branch, the default branch and a timestamp, and returns the scope of the branch's diff (for `default_on_branch` steps) and the nodes created on the default branch or the global branch after `branched_from` and before the timestamp (for `branch_on_default` steps). Inject the resolver into `MergeSchemaStepApplier` through `backend/infrahub/core/merge/builder.py`. `backend/tests/component/core/merge/test_merge_migration_scope.py` keeps passing and covers the method.
- [X] T020 [US1] Give `MigrationImpactCounter.count` in `backend/infrahub/core/schema_change/staging/migration_counter.py` the node IDs of each migration, or none to count every node, and pass them to `MigrationInput.node_ids`. Add a case with node IDs to `backend/tests/component/core/schema_change/staging/test_migration_counter.py`.
- [X] T021 [US1] Split `SchemaChangeImpactBuilder` in `backend/infrahub/core/schema_change/staging/impact_builder.py` into two components, each with one entry method:
  - `PlannedStepValidator.validate(steps, branch, is_isolated)`: runs the validations of each step through its `StepValidator` and returns, for each step, its status (`passes` or `would_fail`) and its outcomes; raises `ImpactValidationError` as the builder does;
  - `PlannedStepMigrationCounter.count(steps, branch, at, scopes)`: runs `MigrationCountDependencyDetector` and the counter for each step and returns its `PlannedMigration` tuple; `scopes` holds the node IDs of each step's migrations, or none to count every node.
  `StagedImpactCalculator` calls `validate` then `count` and assembles `BuiltImpact` as before; update its wiring in `backend/infrahub/core/schema_change/factory.py`. Split the cases of `backend/tests/unit/core/schema_change/staging/test_impact_builder.py` between the two, and keep `backend/tests/unit/core/schema_change/staging/test_calculator.py` passing.

### Hash of the selected branches of schema conflicts (research R8)

- [X] T022 [P] [US1] Write component tests in `backend/tests/component/core/schema_change/before_merge/test_selection_hash.py`, in one class on one branch with conflicts: `SchemaConflictSelectionReader` keeps every conflict that `SchemaConflictResolutionReader` (`backend/infrahub/core/schema_change/replay/conflict_resolutions.py`) keeps for the same branch; the hash changes when the selected branch of one of those conflicts changes; it does not change for a conflict on a node that is not a schema vertex.
- [X] T023 [US1] Write `SchemaConflictSelectionReader` in `backend/infrahub/core/schema_change/before_merge/selection_hash.py`, with `db` in its constructor and `read_hash(branch, branch_schema, default_branch_schema)` as its entry method: one `Query` class reads the conflicts of the diff and their selected sides; the reader keeps a conflict when its node ID is an element ID of either schema (`SchemaBranch.get_schema_element_ids`) and hashes the node ID, the field and the selected side of each kept conflict in a stable order. It loads no schema from the database and reads no registry. T022 passes.

### The three components of the calculation (research R2, R3, R6, R7, R8)

- [X] T024 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_reader.py` for `BeforeMergeReader.read(source_branch, destination_branch)`, with doubles of its protocols:
  - a staged schema change on the branch adds one refusal with the text `SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR` and puts its ID in the facts;
  - the refusals of the detectors appear as their count texts, with no node ID (FR-022), next to the texts the merge raises;
  - the constraints are read only when the plan has a final schema;
  - the two scopes are resolved at the time of the reading, and the facts hold the two schema hashes, `branched_from`, the versions and the selection hash.
- [X] T025 [US1] Write `BeforeMergeReader` in `backend/infrahub/core/schema_change/before_merge/reader.py`. Its constructor takes the plan source (`MergeSchemaPlanSource`), the two detectors, the staged schema change reader (`StagedSchemaChangeReader`), a constraint reader protocol (implemented by `MergeConstraintValidator.read_constraints`), the scope resolver of T019, the selection reader of T023 and a clock. Everything that reads the diff happens here. Add `build_before_merge_reader(db, ...)` to `backend/infrahub/core/schema_change/factory.py`. T024 passes.
- [X] T026 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_step_validator.py` for `BeforeMergeStepValidator.validate(reading)`:
  - a plan whose first `branch_on_default` step has a failing node and whose second is refused: the steps are `WOULD_FAIL`, `CONFLICT`, then `NOT_CHECKED` for every later step; the step before the refused one is validated (FR-021);
  - the `error` of a `CONFLICT` step is the refusal of the plan and holds no node ID;
  - a `default_on_branch` step runs no validation and is `PASSES`, or `SKIPPED` when it applies no operation;
  - no data-diff validation runs when the plan has no final schema;
  - `target_version` is the version of the default branch at the reading plus the rank of the step among the `branch_on_default` steps that apply an operation, and is absent for every other step;
  - a validation that raises fails the call with `ImpactValidationError`.
- [X] T027 [US1] Write `BeforeMergeStepValidator` in `backend/infrahub/core/schema_change/before_merge/step_validator.py`. Its constructor takes `BeforeMergeCheck` (`backend/infrahub/core/merge/before_merge_check.py`), which runs the step validations on the merge view (`is_isolated=False`), and a constraint validation protocol (implemented by `MergeConstraintValidator.validate`). Add a builder to `backend/infrahub/core/schema_change/factory.py`. T026 passes.
- [X] T028 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_migration_counter.py` for `BeforeMergeMigrationCounter.count(reading, validation)`: the migrations of each step that is not `CONFLICT` or `NOT_CHECKED` are counted, in both directions; each migration gets the node IDs of its scope through `MigrationScopeSelector.scope_for`, or none when the merge runs it on every node; a migration that selects nodes by a kind or a name that an earlier step of the same direction writes has no count and a reason.
- [X] T029 [US1] Write `BeforeMergeMigrationCounter` in `backend/infrahub/core/schema_change/before_merge/migration_counter.py` on `PlannedStepMigrationCounter` of T021, with the dependency detection across the earlier steps of the same direction, `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY` counts at a time. Add a value to `SchemaChangeMigrationCountUnknownReason` in `backend/infrahub/core/schema_change/enums.py` only if none of the existing values names the cross-step case. Add a builder to `backend/infrahub/core/schema_change/factory.py`. T028 passes.

### Counts that match the merge, and their cost (FR-020, research R7)

- [X] T030 [US1] Add the count comparison to `merge_with_the_components_of_a_merge` in `backend/tests/component/core/merge/helpers.py`, behind a keyword argument that each module turns on: just before the merge, read, validate and count with the three components; after the merge, compare each count with `read_merge_migration_counts` for the same step. A migration with no count must have a reason. Turn it on in the merge modules with migrations, starting with `test_merge_migration_scope.py`, `test_multi_migration.py` and `test_source_branch_migration.py`. Record the time of those modules before and after, for the pull request.
- [X] T031 [US1] Fix the cases that T030 reports, in `MigrationNodeScopeResolver` (`backend/infrahub/core/migrations/schema/node_scope.py`) or in `BeforeMergeMigrationCounter`. Research R7 expects a `default_on_branch` step that counts a node the branch changed but did not create (main adds `asset_tag`; the branch creates 5 devices and changes 2 older ones; the merge migrates 5): restrict the scope to the nodes that the branch created, or read the merge view, whichever T030 confirms. Add each case as a method of the class in `backend/tests/component/core/merge/test_merge_migration_scope.py`.
- [X] T032 [US1] Measure the time that the counts add to a merge before its first write with `backend/tests/benchmark/intensive/merge_part_timer.py`, on the largest merge of the benchmark cases, as a ratio of the time the merge takes before its first write. Give the ratio to the owner and ask whether the merge counts its migrations under the global graph lock. Do not wait: continue with T033. Record the answer in FR-020 of `dev/specs/ifc-3714-pre-merge-checks/spec.md` and in research R7, and grep `dev/specs/ifc-3714-pre-merge-checks/` for "not decided" to update every file that repeats it. T037 reads the answer.

### The merge calculates, stores and raises from the result (FR-009, FR-021, research R2, R4)

- [X] T033 [US1] Write unit tests in `backend/tests/unit/core/merge/test_schema_gate.py`, with doubles of the three components and a recording and a failing result store in `backend/tests/unit/core/merge/helpers.py`:
  - the gate stores the result, through the record builder, before it raises, and also when it accepts;
  - it raises in today's order and with today's texts: a refused step, then a change on a renamed field or kind, then a conflict on data, then a failed validation;
  - a reading with a failing first step and a refused second step: the merge raises the text of the refused step, and the stored records hold `WOULD_FAIL`, `CONFLICT`;
  - a store that raises is logged; the refusal is raised unchanged, and an accepted merge goes on.
- [X] T034 [US1] Change `MergeSchemaGate` in `backend/infrahub/core/merge/schema_gate.py`: its constructor replaces `plan_builder`, `renamed_field_detector`, `renamed_kind_detector` and `before_merge_check` with the reader, the step validator, the migration counter, the record builder and the result store; `check` calls the three components in a row under the diff lock that the merge holds, stores the records with `store_done`, then raises in the order of T033. The gate creates no running record, writes no stage and takes no lock of a calculation. T033 passes.
- [X] T035 [US1] In `backend/infrahub/core/merge/graph_merger.py`, raise `MergeConstraintsViolatedError` from the constraint result that the gate returns, after the gate created the merge application, and remove the separate call to `MergeConstraintValidator`. Update `backend/tests/unit/core/merge/test_graph_merger.py`. Wire the gate in `backend/infrahub/core/merge/builder.py` through the factories of `backend/infrahub/core/schema_change/factory.py`.
- [X] T036 [US1] Add the SC-001 check to `merge_with_the_components_of_a_merge` in `backend/tests/component/core/merge/helpers.py`, behind the keyword argument of T030: before the merge, run the calculation that the checks run (T043); after the merge, read the stored result with `BeforeMergeResultRepository.get` and check that it is the one the merge stored, and that the checks and the merge gave the same outcome (refused before any write, or accepted). The helper skips the comparison, with a named reason, for a merge where a validation depends on an earlier schema change of the same branch and for a merge refused for a conflict on data. Turn it on in the merge modules of schema changes in `backend/tests/component/core/merge/`, and record their time before and after.
- [X] T037 [US1] Apply the owner's answer to T032. If the merge counts, nothing changes. If it does not: add a value to `SchemaChangeMigrationCountUnknownReason` that states the merge did not count, give the gate a no-op counter that returns every migration with that reason (wired in `backend/infrahub/core/merge/builder.py`), keep the real counter in the runner only, and update T033 and the comparison of T030.

### The state reader, the lock and the calculation runner (FR-006, FR-007, FR-008, FR-019, research R5, R9, R10, R11)

- [X] T038 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_state_reader.py` for `BeforeMergeCalculationStateReader.read(record)`, with an injected clock and `InfrahubLockRegistry(local_only=True)`: a `running` record with the waiting stage reads as running until `grace_period_seconds` has passed since `calculated_at`, then as not started; a `running` record with another stage reads as running while the lock of its branch is held, else as stopped; a `done` or `failed` record reads its own status and the lock is not read.
- [X] T039 [US1] Write `BeforeMergeCalculationStateReader` in `backend/infrahub/core/schema_change/before_merge/state_reader.py`. Its constructor takes `lock_registry`, `grace_period_seconds` and `clock`; `read(record)` returns a state (running, stopped, not started, or the stored status) and the resolver maps it to an error text. It asks the lock through `lock_registry.get(name=<branch>, namespace=SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE, ...)` and `InfrahubLock.locked()`, as `DiffCoordinator` reads a running diff update. Add a builder to `backend/infrahub/core/schema_change/factory.py` that passes `lock.registry` and `config.SETTINGS.main.merge_failure_grace_period_seconds`. T038 passes.
- [X] T040 [US1] Write a component test in `backend/tests/component/core/schema_change/before_merge/test_calculation_lock.py` with two lock registries on one Redis: registry A takes the lock of a calculation, and the state reader built on registry B reads the record as running; A releases it, and B reads it as stopped. Nothing waits for a time to live: renewal and expiry are covered by the tests of `backend/infrahub/lock.py`.
- [X] T041 [US1] Update the description of the setting `merge_failure_grace_period_seconds` in `backend/infrahub/config.py` to name its use for a pre-merge calculation that waits for a worker. Regenerate the configuration reference with `uv run invoke docs.generate`, and the compose env block with `uv run invoke release.gen-config-env --update-docker-file` if `docs.validate` reports it stale.
- [X] T042 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_runner.py` for `BeforeMergeCalculationRunner.run(branch_name, impact_id)`, with doubles of the repository, the diff coordinator, the diff locker, the three components and the record builder, an injected clock and `InfrahubLockRegistry(local_only=True)`:
  - the calls happen in this order: take the calculation lock; stage "Updating the diff"; update the diff; stage "Reading"; acquire the diff lock; read; release the diff lock; stage "Running the validations"; validate; stage "Counting the migrations"; count; stage "Storing"; complete;
  - a `set_stage` that returns False stops the run with no later write (the record was replaced);
  - a record that is no longer `running` stops the run with no write;
  - a record with the waiting stage after the grace time is set to `failed` with the not-started error, and nothing is read or stored;
  - a component that raises sets the record to `failed` with the error text of its stage, and the diff lock is released when `read` raises;
  - the calculation lock is held until the run ends.
- [X] T043 [US1] Write `BeforeMergeCalculationRunner` in `backend/infrahub/core/schema_change/before_merge/runner.py`, built as `StagedImpactCalculator` is: its constructor takes the repository, the lock registry, `lock_ttl_seconds`, the diff coordinator, the diff locker, the three components, the record builder, `grace_period_seconds` and the clock. It logs the exception of a failed stage in the task log. Add `build_before_merge_calculation_runner(...)` to `backend/infrahub/core/schema_change/factory.py`. T042 passes.
- [X] T044 [US1] Write the flow `calculate_before_merge_result` in `backend/infrahub/core/schema_change/before_merge/tasks.py` and its workflow definition `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE` in `backend/infrahub/workflows/catalogue.py` (add it to the list of workflows in that module). The flow resolves its getters at its top, builds the runner with the factory of T043, calls `run` and returns nothing; its payload is the branch name and the impact ID. Add one component test in `backend/tests/component/core/schema_change/before_merge/test_tasks.py`: a run on a branch with a failing validation stores a `done` result with that validation, read back through the repository.
- [X] T045 [P] [US1] Write unit tests in `backend/tests/unit/core/schema_change/before_merge/test_requester.py` for `BeforeMergeResultRequester.request(branch_name, user_id)`, with doubles of the branch reader, the merge task finder, the state reader, the repository and the workflow (`WorkflowRecorder` and a failing one):
  - the default branch and a branch that does not exist are refused with `ValidationError` (FR-007), and nothing is written;
  - a branch with status `MERGING` returns `started=False` and the ID of the running `branch-merge` task, or no task;
  - a running calculation returns `started=False` with its stored task;
  - otherwise the requester starts a record, submits the workflow of T044 with the branch tag and the impact ID, stores the task ID and returns `started=True`;
  - a submission that raises sets the record to `failed` with `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_SUBMIT_ERROR`.
- [X] T046 [US1] Write `BeforeMergeResultRequester` in `backend/infrahub/core/schema_change/before_merge/requester.py` with the four checks of research R11, in that order. The running `branch-merge` task is found through a `BranchMergeTaskFinder` protocol in `before_merge/protocols.py`, implemented in a separate module on the task manager client. Add a builder to `backend/infrahub/core/schema_change/factory.py` that takes the workflow and the task manager client as parameters. T045 passes.

### GraphQL on stored records (FR-001, FR-003, FR-018, FR-020, FR-022, research R12)

- [X] T047 [P] [US1] Write component tests in `backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py`, in one class with the schema, the accounts, a branch, its devices and its records built at class scope through `BeforeMergeRecordBuilder` and the repository:
  - an anonymous session is refused; the default branch and a branch with no result return null (acceptance scenario 3 of User Story 3);
  - a `done` result returns its steps in order, each validation with `result` and `failing_nodes`, `refusals` and `data_validations`;
  - an account with no `view` permission on `DcimDevice` reads `total: 1`, `hidden_count: 1` and no node (acceptance scenario 1, then scenario 3 of User Story 1);
  - a failing node created on the default branch after `branched_from` is returned to an account with the view permission on both branches;
  - a refusal for a value changed on a renamed field on 2 nodes names 2 nodes and holds neither ID, for an account with and without the `view` permission (FR-022);
  - a `running` record returns `status: RUNNING`, its `stage`, and no step or validation of an earlier result;
  - one `running` record whose state reads as stopped (a stored `calculated_at` older than the grace time, with the waiting stage) returns `FAILED` with the not-started error and no `stage`; the stored record is not changed by the read.
- [X] T048 [P] [US1] Write component tests in `backend/tests/component/graphql/mutations/test_schema_change_before_merge_result_calculate.py`, in one class with a `WorkflowRecorder`: an anonymous session is refused; the default branch is refused with its exact error; a first request returns `ok`, `started: true` and a task, and the recorder holds one submission; a second returns `started: false` and the same task; during a merge of the branch the mutation is accepted and returns `started: false`.
- [X] T049 [US1] Add to `backend/infrahub/graphql/types/schema_change.py`, keeping the names of the static contract ([contracts/graphql.md](contracts/graphql.md)):
  - `data_validations(limit: Int, offset: Int): InfrahubSchemaChangeValidations!` on `InfrahubSchemaChangeImpact`, with the default and maximum page size of `final_validations`, and the description of the contract;
  - the description of the query: a result that is not refused does not cover the conflicts on data, which the Data check of the proposed change lists (FR-018); no validator of a proposed change holds the outcome of the schema checks, and a client that waits for the checks reads this query until `status` is not `RUNNING` (FR-003);
  - the sentence in the description of `refusals`: a refusal names a number of nodes and no node ID;
  - the description of `kind_counts` of a planned migration: the number of nodes the merge would migrate, counted at `calculated_at` on the nodes that the merge runs the migration on; a node created or changed after the calculation is not counted;
  - remove "This build returns example results" from the descriptions of the query and the mutation.
- [X] T050 [US1] Serve `data_validations`: add a `Query` class that pages the validations linked to an impact by `SCHEMA_IMPACT_HAS_VALIDATION` to `backend/infrahub/core/schema_change/history_reader.py`, built as `SchemaChangeApplicationValidationPageQuery` is, a data loader in `backend/infrahub/graphql/loaders/schema_change.py`, and a resolver in `backend/infrahub/graphql/resolvers/schema_change.py` that returns an empty page for a staged impact.
- [X] T051 [US1] In `backend/infrahub/graphql/resolvers/schema_change.py`: read the failing nodes of a pre-merge validation, data validations included, with `FailingNodeScope(branch=<branch>, permission_branches=(<default>, <branch>), fallback_branches=(<default>,))` (`backend/infrahub/core/schema_change/failing_node_filter.py`); resolve `target_version` of a step of a pre-merge result from the stored property.
- [X] T052 [US1] Replace the example resolver of the query in `backend/infrahub/graphql/queries/schema_change.py`: build the repository and the state reader through their factories, read `BeforeMergeResultRepository.get` for the branch of the request, return null for the default branch and for no record, map a state that is not running to `FAILED` with the matching error and no `stage`, and build the node with `build_schema_change_impact_node`. Steps use `SchemaChangeImpactStepsDataLoader`. Until T068, `merge_application` resolves to null. T047 passes.
- [X] T053 [US1] Replace the example resolver of the mutation in `backend/infrahub/graphql/mutations/schema_change.py` by a call to `BeforeMergeResultRequester.request`, built through its factory, with the account of the request. Add `"SchemaChangeBeforeMergeResultCalculate"` to `ALLOWED_MUTATIONS_DURING_MERGE` in `backend/infrahub/graphql/middleware.py`. T048 passes.
- [X] T054 [US1] Delete `backend/infrahub/graphql/static_before_merge/` and every import of it. Regenerate `schema/schema.graphql` (`uv run invoke schema.generate-graphqlschema`) and the front-end types (`cd frontend/app && pnpm codegen && pnpm codegen:graphql`).

### The pipeline requests the calculation; the Schema Integrity check is removed (FR-006, FR-015, FR-017, research R11, R13)

- [X] T055 [US1] Write the tests first, in `backend/tests/component/message_bus/operations/requests/test_proposed_change.py` and `backend/tests/component/graphql/mutations/test_proposed_change.py`, with a `WorkflowRecorder`: a pipeline with `CheckType.ALL` or `CheckType.SCHEMA` on a branch with no data change submits one calculation for the branch, by the account that ran the checks; a pipeline on a branch synchronized with Git that has a merge conflict in a repository submits none; a proposed change with a data conflict that has no selected branch is refused before the branch merge (FR-017); a merge refused for violated constraints returns the message of the error. Replace the Schema Integrity cases of these files with these cases.
- [X] T056 [US1] In `backend/infrahub/proposed_change/tasks.py`:
  - build `BeforeMergeResultRequester` at the top of `run_proposed_change_pipeline`, through its factory, and call it for `CheckType.ALL` and `CheckType.SCHEMA`, with no test on `has_data_changes`, after the return for a Git merge conflict;
  - remove `run_proposed_change_schema_integrity_check`, `_record_schema_integrity_failure`, `_clear_schema_integrity_failure`, `_get_proposed_change_schema_integrity_constraints` and their submission;
  - in `merge_proposed_change`, on `MergeConstraintsViolatedError` return `Failed` with the message of the error and record nothing; keep the check of `keep_branch` before the branch merge.
  Remove `RequestProposedChangeSchemaIntegrity` from `backend/infrahub/proposed_change/models.py` and `REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY` from `backend/infrahub/workflows/catalogue.py`. T055 passes.
- [X] T057 [US1] Remove `MergeSchemaAnalyzer.get_candidate_schema_for_check` (`backend/infrahub/core/merge/schema_analyzer.py`) and `ObjectConflictValidatorRecorder.clear_failure` (`backend/infrahub/core/integrity/object_conflict/conflict_recorder.py`) if `grep -rn` finds no other caller after T056. Remove their tests with them.

### Retire Schema Integrity and keep both deprecated kinds (FR-016, SC-004, research R13)

The review follow-up of 2026-12-19 (not in this repository) supersedes the original removal work recorded in
T058–T063, T078, T080 and T084. Migration 087 deletes the records. Keep both kinds in the schema,
both SDK protocols at the original pin and the `CoreSchemaValidator` telemetry key with zero starts
from the pipeline. Use [the upgrade scenario](quickstart.md#manual-scenario-4-the-upgrade-sc-004)
to verify the current behavior.

- [X] T058 [US1] Verify once the fact that research R13 did not verify, with a test that you run and do not commit: upgrade a database that holds both kinds and nodes of them, with the two kinds removed from the core schema, and read the stored schema afterwards. Record the result in research R13 (`dev/specs/ifc-3714-pre-merge-checks/research.md`). If the core schema update does not remove the two kinds, read `dev/knowledge/backend/schema-definitions.md` and `dev/guides/backend/creating-migrations.md` for the supported way, and change T059 to match.
- [X] T059 [US1] Find the migration number: take the highest number in `origin/develop:backend/infrahub/core/migrations/graph/` (develop holds `m086_add_schema_migrate_attr.py`) and in this branch, and use the next one (087) (`dev/guides/backend/creating-migrations.md`). Write `backend/tests/component/core/migrations/graph/test_087_delete_schema_validators.py` first: nodes of both kinds and of another validator and check kind, created through the node manager before the migration; after it, the nodes of the two kinds are gone with their attribute and relationship vertices, the other nodes are untouched, and `verify_graph` passes. Then write `backend/infrahub/core/migrations/graph/m087_delete_schema_validators.py`, which deletes those vertices in batches on the global branch, verify its automatic registration by `backend/infrahub/core/migrations/graph/__init__.py`, and set `GRAPH_VERSION = 87` in `backend/infrahub/core/graph/__init__.py`. Mark both removed kinds `HashableModelState.ABSENT` in `backend/infrahub/core/schema/definitions/deprecated.py` so the upgrade also removes them from the stored schema.
- [X] T060 [US1] Remove `core_schema_validator` and `core_schema_check` from `backend/infrahub/core/schema/definitions/core/propose_change_validator.py` and from the list that registers the core schema nodes, and `SCHEMACHECK` and `SCHEMAVALIDATOR` from `backend/infrahub/core/constants/infrahubkind.py`. Regenerate with `uv run invoke backend.generate` (writes `backend/infrahub/core/protocols.py`), `uv run invoke schema.generate-graphqlschema`, and the front-end types. Check whether `backend/tests/protocols.py` is generated; regenerate it or edit it.
- [X] T061 [P] [US1] Front end: remove the fragment on `CoreSchemaCheck` from `frontend/app/src/entities/diff/api/get-check-details-from-api.ts`, the entries of the two kinds from `frontend/app/src/entities/diff/domain/model/check.ts`, `frontend/app/src/entities/diff/ui/checks/check.tsx` and `frontend/app/src/entities/navigation/domain/model/menu.ts`, and delete `frontend/app/src/entities/diff/ui/checks/schema-integrity-conflicts.tsx`. Add no view. Run `cd frontend && pnpm biome:fix`, the front-end type check and `cd frontend/app && pnpm test` on the touched folders.
- [X] T062 [P] [US1] Remove the wait for the text "Schema Integrity" in `tests/e2e/proposed-changes/test_proposed_changes_checks.py`, and the two kinds from `utilities/proposed_change_faker.py`.
- [X] T063 [US1] Update the backend tests that name the two kinds or the check, replacing each kind by another validator or check kind where the test covers a behaviour that remains: `backend/tests/unit/telemetry/test_task_manager.py`, `backend/tests/component/telemetry/test_tasks.py`, `backend/tests/integration_docker/test_telemetry_usage_counts.py` (the `validators_started` key of `CoreSchemaValidator` is gone), `backend/tests/unit/core/node/test_delete_validator.py`, `backend/tests/component/core/test_node_manager_delete.py`, `backend/tests/component/graphql/ordering/test_validator_checks_order.py`, `backend/tests/component/core/integrity/test_conflict_recorder.py`, `backend/tests/component/proposed_change/test_merge_refused_by_schema_changes.py`. Delete `backend/tests/integration/proposed_change/test_schema_integrity_relationship_constraints.py`, `backend/tests/functional/proposed_change/test_schema_integrity_with_ordered_merge.py` and `backend/tests/functional/proposed_change/test_schema_integrity_cleared_value.py`; for each of their cases, name the retained test that covers the behaviour, or list it for T064. Run `grep -rn "SchemaIntegrity\|schema_integrity\|CoreSchemaValidator\|CoreSchemaCheck\|SCHEMAVALIDATOR\|SCHEMACHECK" backend tests utilities frontend/app/src` and leave only generated release notes.

### Acceptance scenarios of User Story 1

- [X] T064 [US1] Write component tests in `backend/tests/component/core/merge/test_before_merge_result.py`, with the helpers of `backend/tests/component/core/merge/helpers.py`. Group scenarios that share a schema into one class with class-scoped data; each scenario calculates with the runner of T043, reads the stored result through the repository, then merges with `merge_with_the_components_of_a_merge`:
  - acceptance scenario 1: `serial` mandatory, a device on main with no serial: the result lists the validation of `serial` as failed with a total of 1 and the device ID; the merge is refused before any write with the same validation;
  - acceptance scenario 2: no schema change, `edge-01` created on both branches with `name` unique: the result is `DONE`, has no step and one failed data validation; the merge is refused;
  - acceptance scenario 4: a passing result, then a device with a duplicate name created on the branch: the merge calculates again, is refused before any write, and the stored result is the merge's;
  - acceptance scenario 5: a staged schema change on the branch: the result lists the refusal that names it;
  - FR-018: main and the branch both change the `description` of one device: the result is not refused and holds no refusal;
  - FR-020: the branch adds `asset_tag` with a default value while main holds older devices and 3 created after `branched_from`: the migration of the step reads 3 `DcimDevice`; main adds an attribute after `branched_from` and the branch creates 5 devices: a `DEFAULT_ON_BRANCH` step whose migration reads 5;
  - FR-005: a conflict on a schema vertex created after the last diff update is in the result;
  - one case for each behaviour that T063 listed.
  Keep the data small: a few nodes prove each scope.
- [X] T065 [US1] Write one functional test in `backend/tests/functional/schema_change/test_before_merge_result.py` for the independent test of User Story 1, through the API: the pipeline of a proposed change on a branch that makes `serial` mandatory stores the result, the query returns the failed validation, and the merge of the proposed change is refused with the same validation.

#### Checkpoint

In T065 the checks and the merge identify the same failed validation. Queries for
`CoreSchemaValidator` and `CoreSchemaCheck` succeed and return zero records both after the pipeline
and after the refused merge.

---

## Phase 4: User Story 2 - Find out why a merge rolled back (Priority: P2)

**Goal**: the reviewer reads, through `merge_application` of the pre-merge result, what the last
merge of the branch found, its `final_validations` included (FR-014).

**Independent test**: after a merge that fails at its final check and rolls back, the query returns
the passing pre-merge result and the failing final validations of its `merge_application`.

- [X] T066 [P] [US2] Add to `backend/tests/component/core/merge/test_merge_final_check.py`: after the merge fails at its final check and rolls back, the stored pre-merge result is still the passing one that the merge stored.
- [X] T067 [P] [US2] Add to the class of `backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py`, with a merge application stored at class scope through `MergeApplicationRepository`: `merge_application` returns the latest merge application of the branch for a pre-merge result, with `status`, `error` and `final_validations` (`result`, `error`, `failing_nodes`), and null for a staged impact; `target_version` of an applied `BRANCH_ON_DEFAULT` step of a merge application is the version of the copy that the step is linked to.
- [X] T068 [US2] Resolve `merge_application` in `backend/infrahub/graphql/resolvers/schema_change.py` with `MergeApplicationRepository.get_latest_merge_application(source_branch=<branch of the impact>)`, only for the type `BEFORE_MERGE`; resolve `target_version` of an applied `BRANCH_ON_DEFAULT` step from the copy it is linked to, and null otherwise. The merge does not copy the final validations into the pre-merge result. T066 and T067 pass.

**Checkpoint**: User Stories 1 and 2 both work.

---

## Phase 5: User Story 3 - Know when the result is out of date (Priority: P3)

**Goal**: `out_of_date` reads true after each event of FR-011, and a running impact, pre-merge or
staged, exposes `stage` (FR-013). Nothing calculates a result automatically (FR-010, FR-012).
Acceptance scenario 3 (null before any check) is covered by T047.

**Independent test**: calculate a result, cause each event of FR-011 in turn and read
`out_of_date`; read `stage` while a calculation runs.

### Out of date (FR-011, research R8)

- [X] T069 [P] [US3] Write unit tests in `backend/tests/unit/core/schema_change/test_models.py` for `SchemaChangeImpact.is_before_merge_out_of_date(...)`, parameterized: true when the schema hash of the branch, the schema hash of the default branch, `branched_from`, the staged schema change ID or the selection hash differs from the stored value; false when all match; null for an impact that is not `DONE`.
- [X] T070 [US3] Add `is_before_merge_out_of_date` to `SchemaChangeImpact` in `backend/infrahub/core/schema_change/models.py`. T069 passes.
- [X] T071 [P] [US3] Write component tests in `backend/tests/component/core/schema_change/before_merge/test_out_of_date_reader.py`, in one class whose methods run in order on one branch and one stored result: a data change leaves `out_of_date` false; then a change of the selected branch of a conflict on a schema vertex, a staging, a discard, a schema change on the branch, a schema change on the default branch and a rebase each make it true. Store a fresh result through the repository before each event. After the rebase, the branch holds no running record (FR-012).
- [X] T072 [US3] Write `BeforeMergeOutOfDateReader` in `backend/infrahub/core/schema_change/before_merge/out_of_date_reader.py`, with one entry method `read(impact)`: it reads the two branches, with their schema hashes and `branched_from`, through the reader of `build_stored_branch_reader`, the staged schema change ID of the branch, and the current selection hash through `SchemaConflictSelectionReader`, then calls `is_before_merge_out_of_date`. It gets the schemas of the two branches through a schema source protocol that the factory implements on the registry, and loads no schema from the database. Add a builder to `backend/infrahub/core/schema_change/factory.py`. T071 passes.
- [X] T073 [US3] Resolve `out_of_date` of a pre-merge result in `backend/infrahub/graphql/resolvers/schema_change.py` by calling the reader of T072. Change the description of `out_of_date` in `backend/infrahub/graphql/types/schema_change.py` to list the four events of the contract and state that a data change does not set it. Add one case to the class of `backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py`: after a schema change on the branch, the query returns `out_of_date: true`.

### Stage (FR-013, research R9)

- [X] T074 [P] [US3] Write component tests in `backend/tests/component/core/schema_change/test_impact_repository.py` for the staged impact: the statement that creates a running staged impact sets the waiting stage; a new `set_impact_stage` writes a stage only to a running impact and returns whether it wrote; completing or failing the impact removes the stage.
- [X] T075 [US3] In `backend/infrahub/core/schema_change/queries/impact.py`, set the waiting stage in the statement that creates a running staged impact, remove `stage` in the statements that complete and fail an impact, and add a `Query` class that sets the stage of a running impact. Add `set_impact_stage` to `StagedImpactStore` in `backend/infrahub/core/schema_change/protocols.py` and to `SchemaChangeImpactRepository` in `backend/infrahub/core/schema_change/impact_repository.py`. T074 passes.
- [X] T076 [US3] Make `StagedImpactCalculator` in `backend/infrahub/core/schema_change/staging/calculator.py` write its six stages through `set_impact_stage` as each starts: reading the branch and its schema, checking the operations, planning the schema change, running the validations (before `PlannedStepValidator.validate`), counting the migrations (before `PlannedStepMigrationCounter.count`), storing the impact. A write that matches nothing does not stop the calculation. Add the cases to `backend/tests/unit/core/schema_change/staging/test_calculator.py`, with a recording impact store that keeps the stages in order.
- [X] T077 [US3] Add `stage: String` to `InfrahubSchemaChangeImpact` in `backend/infrahub/graphql/types/schema_change.py` with the description of the contract, resolved from the record and null when the impact is not running. Add a case to `backend/tests/component/graphql/queries/test_schema_change_staged.py` for a running staged impact; the pre-merge case is in T047. Regenerate `schema/schema.graphql` and the front-end types.

**Checkpoint**: the three user stories work together.

---

## Phase 6: Polish and cross-cutting concerns

**Purpose**: docs, changelog, generated files and the last checks before a push.

- [X] T078 [P] Update the knowledge docs under `dev/knowledge/backend/`, following *Writing Style → For Internal Docs* in `dev/guidelines/documentation.md`: `schema-change-merge.md` (a section on the pre-merge result: one record per branch, the three components and the runner, who writes it, the lock, the stages, how a replaced calculation stops, the diff lock limit), `merge-schema-checks.md` (remove the limits of the Schema Integrity check and its last section), `schema-change-staging.md` (`stage`, and the validation and count parts of the impact), `schema-change-recording.md` (the scoped counts), `telemetry.md` (the `CoreSchemaValidator` key is gone), and `branch-status.md`, `schema-load.md` and `schema-definitions.md` where they name the check or the kinds.
- [X] T079 [P] Update the user docs: `docs/docs/proposed-changes/overview.mdx` (the schema checks are read with the query `InfrahubSchemaChangeBeforeMergeResult` on the source branch, until `status` is not `RUNNING`; a result that passes does not cover the conflicts on data; the upgrade deletes the Schema Integrity validators of every proposed change, merged and closed ones included), `docs/docs/branches/merge.mdx`, `docs/docs/branches/resolve-conflicts.mdx`, `docs/docs/branches/parallel-branches.mdx` and `docs/docs/learn/tutorials/review-and-merge-a-change.mdx`. Leave the release notes unchanged. Run `uv run invoke docs.lint`.
- [X] T080 [P] Add two changelog fragments in `changelog/` with the `creating-changelog-entries` skill: a `removed` fragment (the Schema Integrity check and the kinds `CoreSchemaValidator` and `CoreSchemaCheck`; a query that names either kind fails after the upgrade; the upgrade deletes the Schema Integrity validators of every proposed change, merged and closed ones included), and an `added` fragment (the pre-merge result stored by the checks and by the merge, the query `InfrahubSchemaChangeBeforeMergeResult`, the mutation `SchemaChangeBeforeMergeResultCalculate`, `data_validations` and `stage`). Grep the diff for each claim before writing it.
- [X] T081 Regenerate every generated file (`schema/schema.graphql`, `backend/infrahub/core/protocols.py`, `frontend/app/src/shared/api/graphql/generated/`, `docs/docs/reference/`) and check that nothing is stale: `uv run invoke backend.generate`, `uv run invoke schema.generate-graphqlschema`, `cd frontend/app && pnpm codegen && pnpm codegen:graphql`, `uv run invoke docs.generate`, `uv run invoke docs.validate`.
- [X] T082 Run `uv run invoke format`, `uv run invoke lint` and `cd frontend && pnpm biome:fix`, and fix what they report in `backend/`, `frontend/app/src/` and `tests/e2e/`.
- [X] T083 Run the automated validation of `dev/specs/ifc-3714-pre-merge-checks/quickstart.md`, one suite at a time, including the merge modules with the comparison of T030 and T036 turned on. Record any merge where the result and the merge disagree outside the excluded cases, and the module times of T030 and T036, for the pull request.
- [X] T084 Prepare the regeneration of `python_sdk/infrahub_sdk/protocols.py` without the two kinds as a separate pull request on the SDK repository, on the branch that matches this Infrahub branch (see `AGENTS.md`, "Submodules"). Ask the user before pushing it. This repository does not depend on it.

---

## Dependencies and execution order

### Phase dependencies

- **Setup (Phase 1)**: no dependency.
- **Foundational (Phase 2)**: after Setup. Blocks every user story.
- **User Story 1 (Phase 3)**: after Foundational.
- **User Story 2 (Phase 4)**: after Foundational; T066 needs the gate of T034; T068 needs the query resolver of T052.
- **User Story 3 (Phase 5)**: after Foundational; T072 needs `SchemaConflictSelectionReader` (T023) and the facts the reader stores (T025); T073 needs the query resolver (T052); T076 needs the split of T021.
- **Polish (Phase 6)**: after the three stories.

### Order inside Phase 2

- T003, T004, T005 and T008 in parallel; T006 after T005; T007 after T006.
- T009 → T010, after T006 and T008.
- T011 → T012 → T013, after T007 and T010; T014 after T012.

### Order inside User Story 1

- T015 → T016.
- T017 → T018.
- T019 → T020 → T021.
- T022 → T023.
- T024 → T025, after T016, T018, T019 and T023.
- T026 → T027, after T016.
- T028 → T029, after T021.
- T030, after T025, T027 and T029 → T031; T032 after T029.
- T033 → T034 → T035, after T025, T027, T029 and T013; T036 after T035 and T043; T037 after T032 and T034.
- T038 → T039 → T040; T041 any time after T039.
- T042 → T043, after T013, T025, T027, T029 and T039 → T044.
- T045 → T046, after T039 and T044.
- T047 and T048 → T049 → T050 → T051 → T052 → T053 → T054, after T046.
- T055 → T056 → T057, after T046.
- T058 → T059 → T060 → T061, T062, T063.
- T064 after T043, T035 and T063; T065 after T054 and T056.

### Parallel opportunities

- Phase 2: T003, T004, T005 and T008; then T009 beside T006 and T007.
- Phase 3: four strands start together once Phase 2 is done: constraints (T015–T016), refusals (T017–T018), scopes and counts (T019–T021), selection hash (T022–T023). The three component test tasks T024, T026 and T028 run in parallel once their strands are done. The state reader strand (T038–T041) runs beside the gate strand (T033–T037). T047 and T048 in parallel; T061 and T062 in parallel; the kind removal (T058–T063) runs beside the GraphQL work (T047–T054).
- Phase 4: T066 and T067 in parallel.
- Phase 5: the out-of-date strand (T069–T073) beside the stage strand (T074–T077).
- Phase 6: T078, T079 and T080 in parallel.

## Parallel example: User Story 1

```text
# Once Phase 2 is done, four strands start together:
Task: "T015 Move the ValidationOutcome builder out of StepValidationRunner in replay/validation_runner.py"
Task: "T017 Unit tests for the count text of the two detectors in tests/unit/core/schema_change/replay/"
Task: "T019 Move the scope builder into MigrationNodeScopeResolver in migrations/schema/node_scope.py"
Task: "T022 Component tests for SchemaConflictSelectionReader in tests/component/core/schema_change/before_merge/"

# Once the strands are done, the unit tests of the three components start together:
Task: "T024 Unit tests for BeforeMergeReader in tests/unit/core/schema_change/before_merge/test_reader.py"
Task: "T026 Unit tests for BeforeMergeStepValidator in tests/unit/core/schema_change/before_merge/test_step_validator.py"
Task: "T028 Unit tests for BeforeMergeMigrationCounter in tests/unit/core/schema_change/before_merge/test_migration_counter.py"
```

## Parallel example: User Story 3

```text
Task: "T069 Unit tests for is_before_merge_out_of_date in tests/unit/core/schema_change/test_models.py"
Task: "T074 Component tests for the stage of a staged impact in tests/component/core/schema_change/test_impact_repository.py"
```

## Implementation strategy

### First increment: User Story 1

1. Phase 1, then Phase 2.
2. Phase 3 in the order above. The owner's answer on the counts in the merge (T032) is needed only
   by T037.
3. Stop and validate with T065 and quickstart.md, manual scenarios 1, 2 and 4.

User Story 1 alone is not released: the three stories ship together, with IFC-3745.

### Then

1. User Story 2: `merge_application` on stored records.
2. User Story 3: `out_of_date` and `stage`.
3. Phase 6, then the push checks of `AGENTS.md`.

## Notes

- [P] tasks touch different files and depend on no open task.
- Commit after each task or group of tasks, with the Jira ID in the commit message only.
- Do not commit this folder (`dev/specs/ifc-3714-pre-merge-checks/`).
