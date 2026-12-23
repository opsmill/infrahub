---

description: "Task list for recording template fingerprints in the database instead of placeholder automations"
---

# Tasks: Record template fingerprints in the database instead of placeholder automations

**Input**: Design documents from `dev/specs/ifc-2167-placeholder-automations/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/recompute-decision.md](./contracts/recompute-decision.md), [contracts/fingerprint-store.md](./contracts/fingerprint-store.md), [quickstart.md](./quickstart.md)

**Tests**: Included. plan.md (Technical Context, Testing) lists unit, component and functional tests, and the constitution (Principle IV) requires them. Write each test task before the implementation task it covers, and check that it fails for the expected reason.

**Organization**: Each numbered phase is one delivery PR. Existing checked items record implementation in the combined worktree. Each phase includes a task to extract its diff. F and G also include a changelog task for their operator-visible changes.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: The user story the task belongs to (US1, US2, US3, US4)
- All paths are relative to the repository root. Sites inside a file are named by their function or class.

## Path conventions

- Backend code: `backend/infrahub/`
- Backend tests: `backend/tests/unit/`, `backend/tests/component/`, `backend/tests/functional/`, `backend/tests/integration_docker/`
- No frontend change, no generated file change, no graph migration. The benchmark recommends a non-unique RANGE index on `TemplateFingerprint(branch)`; confirm the decision in PR A.

---

For delivery, prepare the branch on the base indicated below, run only that phase’s open task IDs, review its diff against its base, and stop there. A full workflow run may continue into subsequent phases on the same branch. Branch creation and PR publication are separate from implementation.

## Phase 1: PR A — Fingerprint storage

**Base:** Release base.

Add the record model, Cypher queries, repository and repository tests. Include the branch index proposal and its benchmark evidence in this review. Include only the storage types from T004; its decision types belong in C.

- [X] T001 Read `dev/knowledge/backend/display-labels-and-hfid.md` (section "Async Backfill After Schema Changes"), `dev/knowledge/backend/computed-attributes.md` (self-targeting triggers), `dev/knowledge/backend/events.md` (section "Branch scoping of automations"), `dev/knowledge/backend/query-pattern.md`, `dev/knowledge/backend/database-schema.md` and `dev/knowledge/backend/testing.md` before writing code
- [X] T002 Create the empty packages `backend/infrahub/core/template_fingerprint/__init__.py`, `backend/tests/unit/core/template_fingerprint/__init__.py`, `backend/tests/component/core/template_fingerprint/__init__.py` and `backend/tests/component/hfid/__init__.py`
- [X] T004 [P] Create `backend/infrahub/core/template_fingerprint/models.py`:
  - `TemplateFamily` (`StrEnum`) with the values `display_label_jinja2` and `human_friendly_id`, equal to the `TriggerType` values of the two families (data-model.md, "TemplateFamily");
  - frozen dataclasses `FingerprintKey(family, branch, kind)`, `RecordedFingerprint(key: FingerprintKey, fingerprint: str)`, `SchemaFingerprints(family, by_branch: dict[str, dict[str, str]])` and `FingerprintPlan(to_recompute: list[str], to_record: list[RecordedFingerprint], to_delete: list[FingerprintKey], skipped_identical: list[str])`;
  - the vertex label as the constant `TEMPLATE_FINGERPRINT_LABEL` in `backend/infrahub/core/template_fingerprint/constants.py`, with no Python class that maps the vertex (research Decision 2).
- [X] T006 [P] Write component tests for the repository in `backend/tests/component/core/template_fingerprint/test_repository.py`, modeled on `backend/tests/component/core/test_preference_repository.py`:
  - `get_by_family` returns only the records of the requested family;
  - `upsert` creates a record, overwrites `fingerprint` on a second call and leaves one vertex per `(family, branch, kind)`;
  - `upsert` and `insert_missing` write nothing for a branch that has no `Branch` vertex (research Decision 10);
  - `insert_missing` creates missing records, never overwrites an existing one, and returns the number created;
  - `delete` removes only the listed keys; `delete_branch` removes every record of one branch and no other;
  - `upsert`, `insert_missing` and `delete` on an empty list send no query.
- [X] T007 Create the Query classes in `backend/infrahub/core/query/template_fingerprint.py`, one per repository method, following `backend/infrahub/core/query/preference.py`. Build the Cypher text in `__init__`, bind every value as a parameter, name the `TemplateFingerprint` label in every query, and return results through a frozen `*QueryResult` dataclass `get_data()`. Query shapes, quoted from `contracts/fingerprint-store.md`:
  - get: `MATCH (f:TemplateFingerprint {family: $family}) RETURN f.branch, f.kind, f.fingerprint`;
  - upsert: `UNWIND $records AS r OPTIONAL MATCH (b:Branch {name: r.branch}) WHERE b.status <> 'DELETING' WITH r, b ORDER BY r.branch, r.kind` + the branch write lock and status check of `contracts/fingerprint-store.md`, then `MERGE (f:TemplateFingerprint {family: r.family, branch: r.branch, kind: r.kind}) ON CREATE SET f.uuid = r.uuid SET f.fingerprint = r.fingerprint`;
  - insert missing: the same `MATCH` on `Branch` and `MERGE`, with `ON CREATE SET f.uuid = r.uuid, f.fingerprint = r.fingerprint` only, returning the number of created vertices;
  - delete: `UNWIND $keys AS k MATCH (f:TemplateFingerprint {family: k.family, branch: k.branch, kind: k.kind}) DETACH DELETE f`;
  - delete branch: `MATCH (f:TemplateFingerprint {branch: $branch}) DETACH DELETE f` (depends on T004)
- [X] T008 Create `TemplateFingerprintRepository(db: InfrahubDatabase)` in `backend/infrahub/core/template_fingerprint/repository.py` with `get_by_family(family) -> list[RecordedFingerprint]`, `upsert(records) -> tuple[str, ...]` (the skipped branches), `insert_missing(records) -> InsertMissingResult` (the number created and the skipped branches), `delete(keys) -> None` and `delete_for_branch(branch) -> None`, each running one Query class from T007 and returning immediately on an empty list. A record read from the database whose `family` is not a `TemplateFamily` value is skipped (data-model.md, "Validation rules"). Make T006 pass (depends on T006, T007)
- [X] T038 Run `EXPLAIN` on the get query of `backend/infrahub/core/query/template_fingerprint.py` on a database with at least 50 kinds and 3 diverging branches, and record the plan in the PR description; propose an index only with maintainer approval (research Decision 3)
- [X] T049 Assemble the fingerprint storage changes and their tests from the combined implementation on the PR A branch. Verify the phase scope above against its base and run the relevant tests.
T042 (withdrawn): this phase only prepares internal behavior; its former changelog task is retired.

## Phase 2: PR B — Branch cleanup

**Base:** A.

Remove records when their branch is deleted and test cleanup, including a resumed deletion. Include the deleter assertions from T030. Its setup and branch-recreation assertions run with F.

- [X] T030 [P] [US4] Write `backend/tests/component/branch/test_template_fingerprint_cleanup.py`:
  - `BranchDataDeleter.delete` removes every record of the branch and none of other branches (User Story 4 scenario 1, SC-004);
  - a setup flow whose worker registry still holds the deleted branch writes no record for it (spec Edge Cases);
  - a new branch with the same name and the same diverging template gets one display label submission from `display_labels_setup_jinja2` (scenario 2).
- [X] T032 [US4] In `backend/infrahub/core/branch/data_deleter.py::BranchDataDeleter.delete_branch_data`, delete the branch's records with its other data, through an injected `TemplateFingerprintRecordDeleter` collaborator, as the deleter does for the schema change records; `TemplateFingerprintRepository.delete_for_branch` implements it. The branch lock of the write queries orders a write with the deletion, and a resumed delete runs every step again. Make T030 pass (depends on T007, T022)
- [ ] T050 Assemble the branch cleanup changes and their tests from the combined implementation on the PR B branch. Verify the phase scope above against its base and run the relevant tests.
T043 (withdrawn): this phase only prepares internal behavior; its former changelog task is retired.

## Phase 3: PR C — Recompute decision

**Base:** B.

Collect schema fingerprints and test the pure decision for each family and branch. Include the schema and decision types from T004 alongside the collector.

- [X] T003 [P] Write unit tests for the decision in `backend/tests/unit/core/template_fingerprint/test_planner.py`: one parametrized case per row of the two tables in `contracts/recompute-decision.md`:
  - deletion of a record whose branch is not in scope;
  - deletion of a record whose kind or template is no longer in the schema of an in-scope branch;
  - nothing recomputed or recorded when `branch_deleted` is true, when `event_branch` is `None`, and when the event branch is not in scope;
  - recorded fingerprint equal to the schema fingerprint: nothing;
  - default branch, missing or different record: recompute and record;
  - other branch, template identical to the default branch: no recompute, record, kind listed in `skipped_identical`;
  - other branch, template different from the default branch or kind missing on the default branch: recompute and record;
  - records of branches other than the event branch are never in `to_record`.
- [X] T005 Create `TemplateFingerprintPlanner(default_branch, event_branch: str | None, branch_deleted: bool)` in `backend/infrahub/core/template_fingerprint/planner.py`, with `plan(schema: SchemaFingerprints, recorded: list[RecordedFingerprint]) -> FingerprintPlan`, following the rules of `contracts/recompute-decision.md`. No database, task manager or registry access. Make T003 pass (depends on T003, T004)
- [X] T009 [P] Write unit tests for the collector in `backend/tests/unit/core/template_fingerprint/test_collector.py`, building the schema branches in the test: for each family, the collector returns the default branch and every altered branch it is given, with `get_hash()` of each entry of `display_labels.get_template_nodes()` or `hfids.get_template_nodes()`, and the same values that `DisplayLabelTriggerDefinition.from_schema_display_labels` and `HFIDTriggerDefinition.from_schema_hfids` put in `template_hash` and `hfid_hash` (research Decision 11)
- [X] T010 Create `TemplateFingerprintCollector(schema_branches)` in `backend/infrahub/core/template_fingerprint/collector.py`, with `collect(family) -> SchemaFingerprints` that reads each given schema branch, as described in `contracts/fingerprint-store.md`, "Collector". The setup flow takes the schema branches of `registry.default_branch` and `registry.get_altered_schema_branches()` from `registry.schema` and builds the collector. No database or task manager access. Make T009 pass (depends on T004, T009)
- [X] T051 Assemble the recompute decision changes and their tests from the combined implementation on the PR C branch. Verify the phase scope above against its base and run the relevant tests.
T044 (withdrawn): this phase only prepares internal behavior; its former changelog task is retired.

## Phase 4: PR D — Legacy placeholder reader

**Base:** C.

Parse legacy display label and HFID placeholders and insert missing records idempotently. Test rejection of peer triggers with similar names. Exercise the parser and insert-missing contract without changing either live setup flow.

- [X] T025 [P] [US3] Write unit tests in `backend/tests/unit/trigger/test_placeholder_fingerprint_recorder.py` for each condition in `contracts/fingerprint-store.md`, "Carry-over":
  - name prefix other than `display_label_jinja2::` or `human_friendly_id::`: skipped;
  - trigger matching a field other than `TRIGGER_PLACEHOLDER_FIELD` (the self-peer `<kind>::by::<kind>` automation): skipped;
  - branch names that contain `/` and `-` are parsed correctly by splitting from the right on `::`;
  - `<kind>` different on each side of `by`: skipped;
  - description without a `| hash:` suffix, or with an empty value: skipped;
  - branch not in scope: skipped;
  - a matching automation becomes one `RecordedFingerprint` with the parsed family, branch, kind and hash.
- [X] T027 [US3] Create `backend/infrahub/trigger/placeholder_fingerprint_recorder.py` with `PlaceholderAutomationParser`, whose `parse(automation, in_scope)` turns one Prefect `Automation` into a `RecordedFingerprint` or `None` following the five conditions, and `PlaceholderFingerprintRecorder(repository, parser)` with `record_missing(automations, schemas) -> int` that parses the automations it receives (`TriggerSetupReport.deleted` for a setup flow), passes the matches to `repository.insert_missing`, logs each skipped automation at debug level and returns the number created. Make T025 pass (depends on T008)
- [X] T052 Assemble the legacy placeholder reader changes and their tests from the combined implementation on the PR D branch. Verify the phase scope above against its base and run the relevant tests. Add `backend/tests/component/trigger/test_placeholder_fingerprint_recorder.py`: running the carry-over twice on a real database creates the missing records once, keeps an existing record and rejects a peer automation.
T045 (withdrawn): this phase only prepares internal behavior; its former changelog task is retired.

## Phase 5: PR E — Upgrade and initialization

**Base:** D.

Copy existing fingerprints before global setup deletes placeholders. Seed missing records on first start. Hold the family lock through commit and cover interrupted and repeated setup. Use the upgrade and retry cases from T026. For global upgrade, read the live automation list and commit missing records under the family lock before deletion. The report-based recovery in T026 belongs to the event worker in F.

- [X] T024 [US2] Add `TemplateFingerprintSeeder(db, schema_branches)` in `backend/infrahub/core/template_fingerprint/seeder.py`: its `seed()` builds `TemplateFingerprintCollector` from the registry and calls `TemplateFingerprintRepository.insert_missing` with the collector output of both families for every branch in scope. On initial setup, during the API server startup, `backend/infrahub/services/adapters/workflow/worker.py::WorkflowWorkerExecution.initialize` runs `setup_task_manager_identifiers` and then the seed in a database session, both under the two family locks. The seed runs outside the flow, with the database of the server startup. Submit no recompute (research Decision 9). Add a test in `backend/tests/component/core/template_fingerprint/test_seeder.py` that the seed records every display label template and HFID of the default branch and of a branch that owns its schema, so that the plan on the unchanged schema recomputes, records and deletes nothing (depends on T008, T010)
- [X] T026 [P] [US3] Write a component test in `backend/tests/component/trigger/test_placeholder_fingerprint_recorder.py` on the Prefect test server and Neo4j:
  - create display label and HFID placeholder automations for the default branch and two branches with `DisplayLabelTriggerDefinition.new` and `HFIDTriggerDefinition.new` and `fields=[TRIGGER_PLACEHOLDER_FIELD]`, delete one by hand;
  - run `trigger_configure_all`: no placeholder automation remains and one record exists per remaining placeholder (User Story 3 scenario 1, SC-003);
  - run the two setup flows on the unchanged schema with a `WorkflowRecorder`: nothing is submitted except the kind whose automation was deleted by hand (scenarios 2 and 4);
  - run `trigger_configure_all` a second time: no record is created or overwritten.
  - The test now lives in `backend/tests/functional/trigger/test_global_upgrade.py` and runs one scenario with T056. `test_record_missing_creates_missing_records_once` asserts the second run against the database.
- [X] T028 [US3] Historical combined implementation (global upgrade order superseded by T056 and T053): in `backend/infrahub/trigger/tasks.py::trigger_configure_all`, keep the report returned by `setup_triggers`, build `TemplateFingerprintRepository(db=db)` and the collector output of both families, and call `PlaceholderFingerprintRecorder.record_missing` with `report.deleted` (depends on T010, T027)
- [X] T056 [US3] Add an interruption/retry component test in `backend/tests/component/trigger/test_placeholder_fingerprint_recorder.py`. Seed live placeholders for both families. Interrupt global upgrade after both copies commit and before deletion. From a separate transaction verify the copied values and confirm the placeholders still exist in Prefect. Retry, verify cleanup and exactly one unchanged record per key, then load the unchanged schema and assert no recompute for those kinds. The test now lives in `backend/tests/functional/trigger/test_global_upgrade.py`.
- [X] T053 Replace the historical global-upgrade ordering in T028: gather the live automations, commit missing records under each family lock, and start cleanup only after both commits succeed. Make T056 pass. Assemble the upgrade and initialization changes and their tests from the combined implementation on the PR E branch. Verify the phase scope above against its base and run the relevant tests.

- [X] T057 In `backend/infrahub/trigger/tasks.py::trigger_configure_all`, load the stored schema of the default branch and of each branch that owns its schema at the start of the flow and again under the two family locks, before the display label and HFID definitions are read, with `backend/infrahub/schema/storage/loader.py::StoredSchemaLoader`. Without it, `infrahub upgrade` builds the automations from the schema its process loaded at its start: a display label or HFID change stored while the upgrade runs is overwritten with the older template, and the automations of every branch that owns its schema are deleted. Add a component test in `backend/tests/component/schema/storage/test_loader.py` for a default branch schema older than the stored one and a branch schema the process never loaded, unit tests in `backend/tests/unit/schema/storage/test_loader.py` for the reload under the local schema lock, a branch whose schema is current, a branch cached while its schema loads and a branch waiting for its upgrade rebase, and assert in `backend/tests/unit/trigger/test_configurator.py` that the reload under the locks comes before the first read.
- [X] T058 Run the steps of `trigger_configure_all` under the family locks in `backend/infrahub/trigger/configurator.py::TriggerConfigurator`, and the startup steps of `WorkflowWorkerExecution.initialize` in `backend/infrahub/services/adapters/workflow/initializer.py::TaskManagerInitializer`, both given `template_fingerprint_locks` and their steps through their constructors, as components behind protocols: the initializer takes `PrefectTaskManagerSetup` and `TemplateFingerprintSeeder`. `backend/infrahub/schema/storage/loader.py::StoredSchemaLoader.load`, given the stored schema reader and `backend/infrahub/schema/storage/branches.py::RegistrySchemaBranches`, returns the schema branch of the default branch and of each branch that owns its schema, by branch name, and the configurator builds the collector from them. Assert in `backend/tests/unit/trigger/test_configurator.py` and `backend/tests/unit/services/adapters/workflow/test_initializer.py`, with the recording lock registry, the locks held and the order at each step.

Until PR F, the gatherers still emit the self placeholders and the setup flows still decide from the setup report, so the PR E tests check these assertions in another form:

- the cleanup by the global upgrade: a placeholder of a branch out of scope is still in the task manager after the interrupted run and deleted after the retry;
- no recompute on the unchanged schema: `TemplateFingerprintPlanner`, given the records and the schema fingerprints, recomputes nothing for the copied kinds, and recomputes only the kind whose placeholder was deleted by hand.

These assertions move to PR F (T054):

- after `trigger_configure_all`, no placeholder automation remains (T026, T056);
- `display_labels_setup_jinja2` and `hfid_setup` on the unchanged schema, with a `WorkflowRecorder`, submit nothing except the kind whose placeholder was deleted by hand (T026, T056), and nothing after the first-start seed (T024).

T046 (withdrawn): this phase only prepares internal behavior; its former changelog task is retired.

## Phase 6: PR F — Display label and HFID activation

**Base:** E.

Switch both families to the new decision and retire their self placeholders. Include worker carry-over from the deletion report before deciding a recompute, peer-trigger coverage and the family documentation. Bring the worker portions of T026, the setup-dependent assertions of T030, and the assertions that Phase 5 moves to this PR. T036 records the historical combined fragment; split its operator-visible content between F and G.

- [X] T017 [P] [US2] Update `backend/tests/component/display_labels/test_gather.py`: `gather_trigger_display_labels_jinja2` returns no definition whose fields are `[TRIGGER_PLACEHOLDER_FIELD]`, and still returns the definitions for templates that read a peer attribute (spec, User Story 1 scenario 4)
- [X] T018 [P] [US2] Write `backend/tests/component/display_labels/test_setup.py` that runs `display_labels_setup_jinja2` on the Prefect test server with a `WorkflowRecorder` and asserts the exact list of submitted `TRIGGER_UPDATE_DISPLAY_LABELS` workflows and the records left in the database:
  - template changed on the default branch: one submission for that kind, record updated (User Story 2 scenario 1);
  - no template changed: no submission (scenario 4);
  - branch template identical to the default branch: no submission, record written for the branch (scenario 5);
  - branch template different: one submission on that branch, none on the default branch (scenario 6);
  - two runs in a row for the same change: the second run submits nothing (FR-007);
  - submission raises: no record written, and the next run submits again (FR-006, spec Edge Cases);
  - kind or template removed: its record deleted, no submission (spec Edge Cases);
  - no automation of the family has a trigger matching `_trigger_placeholder` after the run, and the peer-driven automation exists (User Story 1 scenarios 1, 3 and 4).
  - The planner unit tests cover the decision cases. `backend/tests/unit/trigger/test_template_family_reconciler.py` covers what the reconciler adds, and `backend/tests/functional/trigger/test_global_upgrade.py` runs both setup flows against the database and the task manager.
- [X] T019 [P] [US2] Write `backend/tests/component/hfid/test_setup.py` with the same cases for `hfid_setup` and `TRIGGER_UPDATE_HFID`, plus HFID added to a kind that had none: one submission (User Story 2 scenario 2), and one schema update that changes the display label template of one kind and the HFID of another: exactly one submission per family (scenario 7, run both setup flows). The planner unit tests cover these cases, and `test_setup_flows_record_the_placeholders_they_delete` submits one recompute per family.
- [X] T020 [P] [US2] In `backend/infrahub/display_labels/models.py::DisplayLabelTriggerDefinition.from_schema_display_labels`, stop creating the definitions for `get_template_nodes()` (the ones with `fields=[TRIGGER_PLACEHOLDER_FIELD]` and `target_kind == node_kind`). Keep the definitions built from `get_related_trigger_nodes()`, and keep `TRIGGER_PLACEHOLDER_FIELD` in `backend/infrahub/trigger/constants.py` because the carry-over matches on it (plan.md structure). Make T017 pass
- [X] T021 [P] [US2] In `backend/infrahub/hfid/models.py::HFIDTriggerDefinition.from_schema_hfids`, make the same change as T020
- [X] T022 [US2] Rewrite the body of `backend/infrahub/display_labels/tasks.py::display_labels_setup_jinja2` after `wait_for_schema_to_converge`, following "Order of execution in the setup flow" in `contracts/recompute-decision.md`, without step 2 (added in T029):
  - build `TemplateFingerprintRepository(db=db)` at the top of the flow;
  - take the lock with `trigger_configuration_lock(trigger_type=TriggerType.DISPLAY_LABEL_JINJA2)` of `backend/infrahub/trigger/setup.py` (`configure-action-rules-display_label_jinja2`, namespace `trigger-rules`) and hold it until the records are written;
  - inside the lock, gather and call `setup_triggers` (not `setup_triggers_specific`) for the peer automations and keep the report;
  - read the records with `get_by_family`, build `TemplateFingerprintCollector` from the registry and collect the schema fingerprints with `collect(family)`, and build `TemplateFingerprintPlanner` with `branch_deleted=(event_name == BranchDeletedEvent.event_name)`;
  - pass the plan to `TemplateFingerprintRefresher.apply` (`backend/infrahub/core/template_fingerprint/refresher.py`, built at the top of the flow with the repository, the workflow adapter and `TRIGGER_UPDATE_DISPLAY_LABELS`): it deletes `to_delete`, submits one `TRIGGER_UPDATE_DISPLAY_LABELS` per kind in `to_recompute` with the parameters `branch_name` and `kind`, then calls `upsert(to_record)` once; a submission that raises skips the write;
  - stop submitting from `report.modified_triggers_with_type(...)`, and log the kinds in `skipped_identical` at debug level.
  Make T018 pass (depends on T005, T008, T010, T020)
- [X] T023 [US2] Make the same change as T022 in `backend/infrahub/hfid/tasks.py::hfid_setup`, with `TriggerType.HUMAN_FRIENDLY_ID`, `TemplateFamily` `human_friendly_id` and `TRIGGER_UPDATE_HFID`. Make T019 pass (depends on T005, T008, T010, T021)
- [X] T029 [US3] Add step 2 of `contracts/recompute-decision.md` to `backend/infrahub/display_labels/tasks.py::display_labels_setup_jinja2` and `backend/infrahub/hfid/tasks.py::hfid_setup`: inside the lock, after `setup_triggers` and before `get_by_family`, call `PlaceholderFingerprintRecorder.record_missing` with `report.deleted`. Make T026 pass (depends on T022, T023, T027, T028)
- [X] T031 [P] [US4] Add to `backend/tests/component/display_labels/test_setup.py` a case where a branch stops owning its schema (its schema becomes equal to the default branch schema): the next setup run deletes the branch's records and submits nothing for it (User Story 4 scenario 3) The planner unit test `record-of-branch-out-of-scope-is-deleted` covers the case.
- [X] T033 [P] Update `dev/knowledge/backend/display-labels-and-hfid.md`, section "Async Backfill After Schema Changes": the setup flows compare the schema fingerprints with `TemplateFingerprint` records under the per-family lock, record after submission, carry over placeholders, and the branch deleter removes the records
- [X] T035 [P] Update `dev/knowledge/backend/events.md`, section "Branch scoping of automations": remove the three placeholder families from the list of automations created per diverging branch
- [X] T036 Create the changelog fragment `changelog/+ifc-2167.changed.md` with `towncrier create` through the `creating-changelog-entries` skill: the task manager no longer holds one automation per kind and per diverging branch for display labels, HFIDs and Jinja2 computed attributes; the upgrade removes the existing ones without recomputing values. Lint it with Vale
- [X] T037 Check that `TRIGGER_PLACEHOLDER_FIELD` is used only in `backend/infrahub/trigger/constants.py`, `backend/infrahub/trigger/placeholder_fingerprint_recorder.py` and tests (`grep -rn TRIGGER_PLACEHOLDER_FIELD backend/infrahub backend/tests`)
- [X] T040 Run `uv run invoke format`, `uv run invoke lint`, `uv run invoke backend.mypy`, `uv run ty check` and `uv run invoke docs.validate`, and fix every finding without adding a suppression
- [X] T041 Run the live scenarios 1 to 4 of `dev/specs/ifc-2167-placeholder-automations/quickstart.md` on a local stack built from this branch, and measure SC-005 as described in its "Performance check" section (durations of `display-labels-setup-jinja2` and `hfid-setup` on the previous release and on this branch); record the results in the PR description
- [X] T054 Assemble the display label and hfid activation changes and their tests from the combined implementation on the PR F branch. Verify the phase scope above against its base and run the relevant tests.
- [X] T047 [Sync: Gap Report] Include a Towncrier fragment explaining that the task manager no longer lists placeholder automations for display labels and HFIDs in PR F: `changelog/+ifc-2167-activation.changed.md`.

## Phase 7: PR G — Jinja2 computed attributes

**Base:** Release base.

Build candidates from the event branch schema, retain changed-element scoping and peer triggers, and document the independent change. Start from the release base independently of A–F. Include the Jinja2 portions of T035–T040 with its tests and documentation.

- [X] T011 [P] [US1] Update `backend/tests/component/computed_attribute/test_gather.py`: `gather_trigger_computed_attribute_jinja2` returns no trigger definition for a `targets_self` trigger node, and still returns the definitions for trigger nodes that read a peer, including for a computed attribute that reads both its own node and a peer (spec, Edge Cases)
- [X] T012 [P] [US1] Replace the placeholder-field assertions in `backend/tests/functional/computed_attributes/test_local_computation.py` (the test that expects `TestingTShirt` triggers to use `TRIGGER_PLACEHOLDER_FIELD`, and the one that checks the constant is absent from peer fields) with assertions that no self-targeting trigger definition is gathered and that peer trigger definitions keep their real fields
- [X] T013 [P] [US1] Update `backend/tests/component/computed_attribute/test_scoped_recompute_jinja2.py` and add cases with a `WorkflowRecorder` from `backend/tests/adapters/workflow.py`:
  - with `changed_elements`, only the computed attributes selected by `RecomputeScoper` are submitted;
  - without `changed_elements`, every self-targeting computed attribute of the event branch is submitted;
  - on a branch whose template equals the default branch template, nothing is submitted for that attribute (spec, User Story 2 scenario 5);
  - on a branch whose template differs, the attribute is submitted on that branch only (User Story 2 scenario 6);
  - on a branch that does not own its schema, nothing is submitted;
  - on `BranchDeletedEvent`, nothing is submitted.
- [X] T014 [US1] In `backend/infrahub/computed_attribute/gather.py::gather_trigger_computed_attribute_jinja2`, skip trigger nodes with `targets_self` instead of copying them with `TRIGGER_PLACEHOLDER_FIELD`, and remove the now unused import of `TRIGGER_PLACEHOLDER_FIELD`. Make T011 and T012 pass
- [X] T015 [US1] In `backend/infrahub/computed_attribute/tasks.py::computed_attribute_setup_jinja2`, stop reading self-targeting triggers from the setup report:
  - build the candidates from the `targets_self` entries of `registry.schema.get_schema_branch(name=branch_name).computed_attributes.get_jinja2_trigger_nodes()`, and only when `branch_name` is the default branch or is returned by `registry.get_altered_schema_branches()`; otherwise the candidate list is empty;
  - keep the `changed_elements` scoping through `RecomputeScoper` and the fallback to every candidate when `changed_elements` is `None`;
  - compare the branch template hash with `computed_attribute.attribute.computed_attribute.get_hash()` of the same kind and attribute in the default branch schema, instead of the `template_hash` of the default branch automation;
  - keep `setup_triggers_specific` for the peer automations, and submit the same workflow with the same parameters as today.
  Make T013 pass (depends on T014)
- [X] T016 [US1] Add a component test in `backend/tests/component/computed_attribute/test_placeholder_removal.py` that runs the computed attribute setup flow on the Prefect test server and checks that no automation of the `computed_attr_jinja2` family has a trigger matching `_trigger_placeholder`, and that a placeholder automation created by the previous release (built with `ComputedAttrJinja2TriggerDefinition.from_computed_attribute` and a trigger node whose attributes are `[TRIGGER_PLACEHOLDER_FIELD]`) is deleted (spec, User Story 1 scenario 2, User Story 3 scenario 1) (depends on T015)
- [X] T034 [P] Update `dev/knowledge/backend/computed-attributes.md` (self-targeting triggers): no automation is created for self-targeting Jinja2 trigger nodes; candidates and the default-branch hash come from the schema
- [X] T039 Run the regression suite `uv run pytest backend/tests/integration_docker/test_computed_attributes.py`
- [ ] T055 Assemble the jinja2 computed attributes changes and their tests from the combined implementation on the PR G branch. Verify the phase scope above against its base and run the relevant tests.
- [ ] T048 [Sync: Gap Report] Include a Towncrier fragment explaining that the task manager no longer lists placeholder automations for Jinja2 computed attributes that read their own node in PR G: `changelog/+ifc-2167-jinja2.changed.md`.
