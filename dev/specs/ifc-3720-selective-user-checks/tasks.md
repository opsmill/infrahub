---

description: "Task list for selective user checks in proposed changes"
---

# Tasks: Run user checks only for the check definitions and members a proposed change affects

**Input**: design documents from `dev/specs/ifc-3720-selective-user-checks/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [quickstart.md](./quickstart.md),
[contracts/internal-interfaces.md](./contracts/internal-interfaces.md),
[contracts/check-definition-run.graphql](./contracts/check-definition-run.graphql)

**Jira**: [IFC-3720](https://opsmill.atlassian.net/browse/IFC-3720)

**Tests**: the constitution (IV. Test Discipline) requires tests at the level that
`dev/guidelines/backend/testing.md` assigns, written before or alongside the code they cover. Each
test task states its level. In each phase, write the test tasks first and confirm that they fail for
the reason the phase fixes. A test that runs a user check (through `run_user_check` and the
repository's Python code) is a functional test; a component test asserts the submitted workflows
with `backend/tests/adapters/workflow.py::WorkflowRecorder` or a component's database reads and
writes.

**Organization**: the phases follow the delivery in [plan.md](./plan.md), section "Pull requests":
the SDK pull request (Phase 2), the backend pull request in the plan's nine-step order of work
(Phases 3 to 12), and the frontend tasks for later (Phase 13). Each phase that serves one user story
labels its tasks with that story. Phases that several stories depend on carry no story label.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel with the other [P] tasks of the same phase (different files, no
  dependency on an unfinished task).
- **[Story]**: the user story from [spec.md](./spec.md) that the task serves (US1 to US4).
- Paths are relative to the repository root. Backend source is under `backend/infrahub/`, backend
  tests under `backend/tests/`. Symbols are written as `module::symbol`.

## User stories

| Story | Title | Priority | Backend phases | Frontend phase |
|---|---|---|---|---|
| US1 | A proposed change runs only the affected checks and members | P1 | Phase 9 | none |
| US2 | A baseline on the default branch | P2 | Phases 7 and 8 | none |
| US3 | Run a check definition from the UI or the API | P3 | Phase 6 (GraphQL mutation) | Phase 13 (Run action) |
| US4 | Retries run only their own type | P4 | Phase 3 | Phase 13 (`checkTypesRunBy`, only if PR #11868 merged) |

## Owner decisions taken after the plan (2026-12-14)

A review of these tasks against the code, and a review of the spec pull request, raised the points
below. The owner decided them on 2026-12-14, and spec.md, plan.md, research.md, data-model.md,
quickstart.md and the contracts state them too.

1. **Regenerated SDK files.** `uv run invoke backend.generate` also writes
   `python_sdk/infrahub_sdk/protocols.py` and `python_sdk/infrahub_sdk/schema/generated/`, and the
   `validate-generated` CI job checks both. The SDK pull request carries them, regenerated each time
   the backend schema changes while both pull requests are open. Handled during implementation
   (T008, T036, T093, T106). The plan's estimate of about 100 lines for the SDK pull request no
   longer holds.
2. **Merge-conflict early return.** On a repository with merge
   conflicts, only a `USER` retry skips the internal checks. Every other `check_type` (`ALL`,
   `REPOSITORY`, `ARTIFACT`, `GENERATOR`, `DATA`, `SCHEMA`, `TEST`) keeps submitting them as today.
3. **Check definitions without a query (an exception to FR-004, stated in the spec).** A check run
   reads the query from the Python class, not from `CoreCheckDefinition.query`, and only a
   definition created through the API or the UI can lack the relationship. In a proposed change it
   is always selected with the definition reason `RegenerationReason.NO_QUERY` and runs every member
   with the member reason `EVERY_MEMBER` and the detail "the check definition has no query". After a
   merge and after an import it runs nothing,
   and the task log records one line for it. `CheckSelector` needs no `select` override and
   `HeldDefinitionResolver` needs no change for it.
4. **Schema check in the import.** Removed by the owner decision of 2026-12-17 below.
5. **Members chosen by `target_members`.** `MemberRunReason` gains `REQUESTED` for a member that runs
   because a caller named it (a user run of selected members, a narrowed merge request, a held
   release).
6. **Definition-level reason codes.** `RegenerationReason` gains codes for the reasons that
   `RegenerationTrigger.code` must carry: `DEFINITION_MISSING_FINGERPRINT`,
   `MEMBERS_WITHOUT_CHECK_INSTANCE`, `MEMBERS_WITHOUT_SUBSCRIPTION`, `MEMBERS_ADDED_TO_TARGET_GROUP`
   and `NO_QUERY` (`BRANCH_NOT_REBASED` was removed on 2026-12-17).
7. **E2E test data.** `tests/e2e/proposed-changes/test_proposed_changes_checks.py` gets test data
   that makes a user check run, whether or not PR #11868 has merged.
8. **Smaller points:**
   - `CoreCheckInstance` gets no entry in `backend/infrahub/menu/menu.py`, which matches the spec's
     clarification that check instances are available as nodes only (recommended in the review; not
     explicitly confirmed).
   - The `python_sdk` pointer follows plan.md: the pushed head of the SDK branch while both pull
     requests are open, then the SDK merge commit. One changelog fragment per user-visible change.
9. **Members added to the target group (FR-003).** A member that the branch adds to the target group
   counts as impacted in every run of the proposed change, so a later full run does not delete its
   failed result once the first run has created its check instance. For each target group whose
   `members` field the diff summary lists, the added members are the members on the source branch
   that are not members on the destination branch.
10. **Cleanup covers every result (FR-006).** A full run deletes every result of a selected
    definition that does not belong to a member it runs, including members that left the target
    group and results from before the upgrade that match no member. Before the member runs start,
    the definition flow matches results without `check_instance_id` to members by display label, so
    two members with the same label cannot overwrite each other's result.
11. **The run mutation (research R12).** `id` accepts the ID or the name of the check definition,
    resolved with `get_one_by_id_or_default_filter`; the permission check runs before the definition
    is loaded; the run uses the default workflow priority.
12. **Duplicate check instances after a rebase (research R8).** The check instance store detects more
    than one instance for a member, always keeps the most recently updated one (lowest ID on a tie),
    and deletes the others in a run over every member.

---

## Owner decision taken after the implementation (2026-12-17)

No code handles a branch that is not rebased after the upgrade, and no code links a result stored
before the upgrade to a check instance:

- the branch schema check (`checks/branch_schema.py`), its calls in the pipeline flow, the run
  workflow, the mutation and the import, the `BRANCH_NOT_REBASED` reasons and the query that leaves
  the new attributes out are removed; the user checks and the imports of a branch that is not
  rebased fail until it is rebased (research R19);
- a result without `check_instance_id` is deleted when its check definition runs, and the lookup of
  a stored result uses `check_instance_id` only (research R11, FR-010, FR-025).

This supersedes the parts of T018, T028, T030, T038, T045, T048, T055, T057, T058, T078, T080,
T083, T085, T086 and T098 that cover those paths; their tests are removed or changed with the code.
Quickstart scenario 9 was removed, and scenario 10 is now scenario 9.

## Phase 1: Setup (shared)

**Purpose**: start from a current `develop` and a working test environment.

- [X] T001 Merge the latest `origin/develop` into `feat-selective-user-checks-ifc-3720` (merge, not
  rebase), then confirm that `python_sdk` points at `origin/infrahub-develop` of
  `opsmill/infrahub-sdk-python` as `develop` does (`80d5153d` at the time of planning), and that
  `proposed_change/tasks.py::_wait_for_check_run` and `proposed_change/artifact_retry.py::ArtifactRunPlanner`
  from #11724 are present. Report any difference from plan.md, "Key implementation notes", to the
  owner instead of changing the plan.
- [X] T002 Run `uv sync --all-groups` and reinstall the editable packages so `infrahub_sdk` imports
  from the submodule; run `uv run invoke backend.test-unit` once to record which tests fail before
  any change (with the local environment overrides for Prefect and Neo4j), so later failures can be
  attributed.
- [X] T003 [P] Check whether PR #11868 ("retry failed checks from the CI Pipeline tab") has merged
  into `develop`: look for `frontend/app/src/entities/diff/domain/rules/check.ts::checkTypesRunBy`
  and for the rule "Send `check_type: USER` or `check_type: REPOSITORY`, never both" in
  `dev/guidelines/checks-pipeline.md`. On 2026-12-14 it had not merged. T090 and T112 check again
  when they run, because it can merge during the work.

---

## Phase 2: SDK pull request (opsmill/infrahub-sdk-python, base `infrahub-develop`)

**Purpose**: the check's query registers its check instance as a subscriber of the query group
(FR-012, research R10). Work in the `python_sdk/` submodule on a new branch created from
`origin/infrahub-develop`, never from the SDK's own `develop`. Per owner decision 1, this pull request
also carries the regenerated SDK protocols and schema files.

**Independent test**: a check with `check_instance` set sends `update_group=true` and
`subscribers=[<check instance ID>]` with its query; a check without it sends the same request as
before.

- [X] T004 In `python_sdk/`, create a branch from `origin/infrahub-develop` (for example
  `ifc-3720-check-instance-subscriber`).
- [X] T005 Unit tests (SDK unit level) in `python_sdk/tests/unit/sdk/checks/test_checks.py`:
  - with `check_instance` set to an ID, `InfrahubCheck.collect_data` sends the query with
    `update_group=true` and `subscribers=[<ID>]`;
  - with `check_instance` left at `None`, the request is unchanged: `update_group=false` (which
    `query_gql_query` always sends) and no `subscribers` parameter, which is the `infrahubctl check`
    path;
  - a subclass that overrides `__init__` with its own fixed parameters still works when the caller
    sets `check_instance` after construction.

  Use the SDK's existing HTTP test fixtures for the request assertions, not `unittest.mock`.
- [X] T006 Implement in `python_sdk/infrahub_sdk/checks.py::InfrahubCheck`: a class attribute
  `check_instance: str | None = None`, and in `InfrahubCheck::collect_data` pass
  `update_group=True` and `subscribers=[self.check_instance]` to `query_gql_query` only when it is
  set, following `python_sdk/infrahub_sdk/generator.py::InfrahubGenerator::collect_data`. Do not add
  a constructor argument (plan, Complexity Tracking).
- [X] T007 [P] Add an `added` changelog fragment in `python_sdk/changelog/` (towncrier, use the
  `creating-changelog-entries` skill) that says a check run by Infrahub now registers the nodes its
  query reads, so Infrahub can tell which members a change affects, and that a check overriding
  `collect_data` must pass `update_group` and `subscribers` itself.
- [ ] T008 Run the SDK lint and unit tests from `python_sdk/` (the commands in
  `python_sdk/AGENTS.md`), push the SDK branch, and open the SDK pull request against
  `infrahub-develop` as a draft. Record the pushed head commit SHA for T031. When T036 or T093
  regenerate `python_sdk/infrahub_sdk/protocols.py` and `python_sdk/infrahub_sdk/schema/generated/`,
  commit those files on this SDK branch, push, and move the backend pointer to the new head
  (owner decision 1).

**Checkpoint**: the SDK branch is pushed; the backend pull request can point at its head commit.

---

## Phase 3: Backend step 1, retry split (US4, FR-023, research R13, owner decision 2)

**Goal**: a retry of User checks runs only user checks, and a retry of Repository checks runs only
repository checks.

**Independent test**: retry each group in a proposed change and list the workflows that start
(quickstart scenario 7).

- [X] T009 [US4] Component test in new module
  `backend/tests/component/proposed_change/test_repository_checks_retry_split.py`, using
  `WorkflowRecorder`, not mocks:
  - `check_type=REPOSITORY` submits `GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER` for each repository and
    no user check workflow;
  - `check_type=USER` submits the user check workflow and no internal checks;
  - `check_type=ALL` (through `proposed_change/tasks.py::run_generators`) submits both;
  - with a repository that has merge conflicts, `check_type=USER` submits nothing and the task log
    says that user checks cannot run while a repository has merge conflicts; `REPOSITORY`, `ALL` and
    one other type (for example `ARTIFACT`) still submit internal checks, as today.

  Assert the exact list of submitted workflows.
- [X] T010 [US4] Add the required fields `run_internal_checks: bool` and `run_user_checks: bool` to
  `proposed_change/models.py::RequestProposedChangeRepositoryChecks`, and set them at every caller:
  `(True, False)` for `REPOSITORY` and `(False, True)` for `USER` in
  `proposed_change/tasks.py::run_proposed_change_pipeline`, `(True, True)` in
  `proposed_change/tasks.py::run_generators`.
- [X] T011 [US4] In `proposed_change/tasks.py::repository_checks`, guard the submission of
  `GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER` with `run_internal_checks` and the submission of
  `GIT_REPOSITORY_USER_CHECKS_TRIGGER` with `run_user_checks`. (T088 replaces the user check
  submission with one submission of `REQUEST_PROPOSED_CHANGE_USER_CHECKS` after the loop.)
- [X] T012 [US4] In `proposed_change/tasks.py::run_proposed_change_pipeline`, change the early return
  on merge conflicts: for `check_type=USER`, submit nothing and log the reason; for every other
  `check_type`, keep submitting internal checks as today (owner decision 2).
- [X] T013 [P] [US4] Extend
  `backend/tests/integration/message_bus/operations/request/test_proposed_change.py::test_run_generators_validate_requested_jobs`
  to assert that `run_generators` sends `run_internal_checks=True` and `run_user_checks=True`.
- [X] T014 [P] [US4] Add a `changed` changelog fragment in `changelog/` (use the
  `creating-changelog-entries` skill): retrying the User checks of a proposed change no longer runs
  the repository checks, and retrying the Repository checks no longer runs the user checks.

**Checkpoint**: US4 is complete in the backend and testable alone.

---

## Phase 4: Backend step 2, shared selection components with no change in behavior (research R3)

**Purpose**: one copy of the definition and member selection, used by artifacts now and by user
checks in Phase 9 (SC-003), plus the reason types that Phases 5 to 9 use. Blocks Phases 5, 8 and 9.

**Independent test**: the existing artifact and generator selection tests pass unchanged.

- [X] T015 [P] Unit tests in `backend/tests/unit/core/regeneration/test_members.py` for
  `core/regeneration/members.py::member_run_reason(*, subscriber_id, subscribed, every_member,
  impacted_ids) -> MemberRunReason`: no subscriber gives `NO_CHECK_INSTANCE`, a
  subscriber with `subscribed=False` gives `NO_SUBSCRIPTION`, `every_member` gives `EVERY_MEMBER`, a
  subscriber in `impacted_ids` gives `IMPACTED`, otherwise `NOT_IMPACTED` (dataclass test case
  pattern). Move the cases that cover today's functions to the new function, keeping every scenario:
  `test_generator_predicates.py::test_run_generator_never_under_runs` and
  `backend/tests/unit/core/merge/selective_regen/definition_selector/test_artifact_selector.py::test_should_render_artifact_contract`;
  update the test double in `definition_selector/test_base.py` that calls `run_generator`.
- [X] T016 [P] Unit tests in new module `backend/tests/unit/core/regeneration/test_definition_selection.py`
  for `core/regeneration/definition_selection.py::DefinitionChangeSelector::select`: query changed,
  definition changed, transform changed, modified kinds read by the query (including a Profile
  change expanded by `SchemaProfileExpander`), and nothing changed. Assert the exact
  `DefinitionSelect` flags and `RegenerationTrigger` reasons. Take the expected values from the
  current behavior of `proposed_change/tasks.py::refresh_artifacts`, written as literals.
- [X] T017 [P] Unit tests in new module `backend/tests/unit/core/regeneration/test_member_selection.py`
  for `core/regeneration/member_selection.py::MemberSelector::select`, with a recording double for
  `FieldLevelImpactResolver` where the resolver needs the database: every member, impacted members
  only, a widening that makes every member run, members without a subscriber, members whose
  subscriber is not in `subscribed_ids`, a member in `added_member_ids` that has a subscribed check
  instance and is not otherwise impacted (it gets `IMPACTED`, owner decision 9), and `MemberSelection::counts_by_reason` and
  `MemberSelection::selected_ids` on each. A case that needs real query results goes in a component
  test instead (testing.md, "Test Organization").
- [X] T018 Add to `core/regeneration/models.py`:
  - `MemberRunReason` (enum: `NO_CHECK_INSTANCE`, `NO_SUBSCRIPTION`, `IMPACTED`, `EVERY_MEMBER`,
    `NOT_IMPACTED`, `BRANCH_NOT_REBASED`, `REQUESTED`) (owner decision 5);
  - in `RegenerationReason`: `DEFINITION_MISSING_FINGERPRINT` ("has no fingerprint, every member of
    this definition runs"), `MEMBERS_WITHOUT_CHECK_INSTANCE`, `MEMBERS_WITHOUT_SUBSCRIPTION`,
    `MEMBERS_ADDED_TO_TARGET_GROUP`, `NO_QUERY` and `BRANCH_NOT_REBASED` (owner decision 6);
  - the frozen dataclasses `DefinitionSelection` (`flags: DefinitionSelect`,
    `reasons: list[RegenerationTrigger]`, properties `selected` and `every_member`), `MemberDecision`
    (`member_id: str`, `runs: bool`, `reason: MemberRunReason`, `detail: str`) and `MemberSelection`
    (`decisions: list[MemberDecision]`, `widening: Widening | None`,
    `impacted_subscriber_ids: frozenset[str]`, methods `selected_ids()`, `counts_by_reason()`), as
    listed in data-model.md, "Selection results".

  Place the dataclasses in the module that owns them if `models.py` is the wrong owner under
  `dev/guidelines/backend/component-design.md`.
- [X] T019 Implement `core/regeneration/members.py::member_run_reason` and replace
  `should_render_artifact` and `run_generator` with it at every caller:
  `core/merge/selective_regen/definition_selector/artifact_selector.py::ArtifactSelector::_should_render`,
  `generator_selector.py::GeneratorSelector::_should_render`,
  `proposed_change/tasks.py::_select_artifact_targets` and
  `proposed_change/tasks.py::request_generator_definition_check`. Artifact and generator callers
  pass `subscribed=True`, so their behavior does not change; a caller that needs a boolean compares
  the reason with `NOT_IMPACTED`.
- [X] T020 Implement `core/regeneration/definition_selection.py::DefinitionChangeSelector` with the
  constructor and `select` signature in contracts/internal-interfaces.md, "Selection components",
  built from `core/regeneration/predicates.py::query_changed`, `definition_changed`,
  `transform_changed` and the modified-kind check that `refresh_artifacts` does today. It takes only
  definitions with a query; callers keep definitions without one out of it (owner decision 3).
- [X] T021 Implement `core/regeneration/member_selection.py::MemberSelector` with the signature in
  contracts/internal-interfaces.md (including `added_member_ids`, which artifact callers pass as an
  empty set), built from `get_diff_summary_cache` results passed in,
  `core/regeneration/impact.py::FieldLevelImpactResolver::resolve` and `member_run_reason`.
- [X] T022 Move `proposed_change/tasks.py::refresh_artifacts` onto `DefinitionChangeSelector`, and
  `proposed_change/tasks.py::_select_artifact_targets` onto `DefinitionChangeSelector` and
  `MemberSelector`. Leave `run_generators` and the body of `request_generator_definition_check` on
  their own code, apart from `member_run_reason` (research R3).
- [X] T023 Run the existing artifact and generator tests and confirm they pass with no change to their
  assertions: `backend/tests/component/proposed_change/test_artifact_regen_selection.py`,
  `test_artifact_regen_edge_cases.py`, `test_artifact_regen_logging.py`,
  `test_validate_artifacts_generation.py`, `test_scoped_artifact_retry.py`,
  `test_failed_artifact_retry.py`, `test_generator_regen_selection.py`,
  `test_request_generator_definition_check.py`, and
  `backend/tests/unit/core/merge/selective_regen/definition_selector/`.
- [ ] T024 [P] Open a follow-up ticket to move `proposed_change/tasks.py::run_generators` and
  `request_generator_definition_check` onto the two components (research R3). No code change in this
  pull request.

**Checkpoint**: the selection exists once for artifacts; no user-visible change, so no changelog
fragment.

---

## Phase 5: Backend step 3, check instances (research R1, R8, R11, R19; FR-010 to FR-014)

**Purpose**: the stored last result per check definition and member, the flows that write it, and
the schema check for branches that are not rebased. Needs T018 and the pushed SDK branch (T008).
Blocks Phases 6 to 9.

**Independent test**: run `REQUEST_CHECK_DEFINITION_RUN` for a targeted and a global check
definition on a branch and read the check instances and their query group subscriptions.

### Tests for Phase 5

- [X] T025 [P] Component test in new module
  `backend/tests/component/core/diff/merge/test_check_instance_merge.py`: a check instance created
  and updated on a branch and on the default branch for the same member is not copied by the merge
  and gives no conflict; a branch and the default branch that store different `fingerprint` values on
  the same `CoreCheckDefinition` give no conflict, while different `dependencies` values still give
  one (research R1). Follow `backend/tests/component/core/diff/merge/test_branch_local_scope.py`.
- [X] T026 [P] Component test in new module
  `backend/tests/component/checks/test_check_instance_store.py` (create
  `backend/tests/component/checks/__init__.py`) for the check instance component of T039, against the
  database, on a user branch and on the default branch:
  - it creates one instance per member, with `name` set to
    `"<definition name>: <member display label>"`, and one instance with no `object` peer and `name`
    set to the definition name for a global check;
  - a second call creates no second instance for a member;
  - it loads `subscriber_of_groups`, so an instance without a subscription is reported as such;
  - the deletion for a run over every member removes the instances of members that left the target
    group, and the instances that no longer match the definition (an `object` peer on a global
    check, no peer on a targeted check) (research R9);
  - a write on the user branch leaves the default branch instances unchanged;
  - after the branch and the default branch each create an instance for the same member and the
    branch is rebased, the store reports one kept instance for the member (the most recently updated,
    lowest ID on a tie), a narrowed run deletes nothing, and a run over every member deletes the
    other instance (owner decision 12).

  Assert removals on the branch that held the data, before and after (testing.md, "Assert exact
  expectations").
- [X] T027 [P] Component test in new module
  `backend/tests/component/checks/test_check_instance_lock.py`: two concurrent creations for the same
  definition on the same branch, each with its own database session, create one instance per member
  (research R8).
- [X] T028 [P] Component test in new module
  `backend/tests/component/git/test_user_check_result_lookup.py` for the result lookup in
  `git/graphql_queries.py`, against the database: it finds a result by `check_instance_id`; when
  none matches, it finds a result by display label only among results with no `check_instance_id`
  (D7); two members with the same display label get two results, and a renamed member keeps one
  result (SC-005).
- [X] T029 [P] Functional test in new module `backend/tests/functional/checks/test_check_definition_run.py`
  (create `backend/tests/functional/checks/__init__.py`), async tasks inline, for
  `checks/tasks.py::request_check_definition_run` and `git/tasks.py::run_user_check`:
  - a run over every member writes `conclusion`, `severity`, `message` and `last_run_at` on each
    instance, on the run's branch only;
  - a run with `target_members` runs only those members with reason `REQUESTED`, ignores IDs that are
    not members, and deletes no check instance (FR-014);
  - with no validator, `run_user_check` writes the check instance and no `CoreStandardCheck`;
  - with a validator, it updates `message`, `conclusion`, `severity` and `created_at` on the result
    and sets `check_instance_id`;
  - the task of each member logs its `run_reason` (FR-024) and is tagged with the check instance and,
    when there is one, the proposed change;
  - the check's query registers the check instance as a subscriber of its `CoreGraphQLQueryGroup` on
    the run's branch;
  - when the check instance was deleted during the run, the flow logs that and returns the
    conclusion.

  Follow the repository fixtures of
  `backend/tests/integration/proposed_change/test_proposed_change_conflict.py`.
- [X] T030 [P] Component test in new module `backend/tests/component/checks/test_branch_not_rebased.py`
  for the server-side schema check (research R19): a branch whose schema was loaded before the core
  schema update reports no `CoreCheckInstance`, using the steps in testing.md, "Test Schemas", to give
  the branch a divergent schema; a rebased branch reports it; a branch that this process has not
  loaded is loaded first and not reported as missing.

### Implementation for Phase 5

- [X] T031 Point `python_sdk` at the pushed head commit of the SDK branch from T008 (an explicit
  submodule commit). Never point it at an unpushed commit. Reinstall the editable SDK.
- [X] T032 Add `CHECKINSTANCE = "CoreCheckInstance"` to `core/constants/infrahubkind.py`.
- [X] T033 Add `core_check_instance` to `core/schema/definitions/core/check.py` as data-model.md
  specifies, and register it in the imports and in `core_models_mixed["nodes"]` of
  `core/schema/definitions/core/__init__.py`: branch support `LOCAL`; inherits from `CoreTaskTarget`;
  `include_in_menu` `False` (and no entry in `menu/menu.py`, owner decision 8); display label
  `name__value`; `generate_profile` `False`. Attributes: `name` Text, not optional; `conclusion` Text
  with enum `ValidatorConclusion`, "no, default `unknown`"; `severity` Text with enum `Severity`,
  "no, default `info`"; `message` TextArea, optional; `last_run_at` DateTime, optional.
  Relationships: `definition` to `CoreCheckDefinition`, cardinality one, not optional, identifier
  `check_instance__check_definition`; `object` to `CoreNode`, cardinality one, optional ("empty for a
  global check"), identifier `check_instance__node`. Follow `core_generator_instance`.
- [X] T034 On `CoreCheckDefinition` in `core/schema/definitions/core/check.py`, add the optional
  attributes `fingerprint` (Text), `dependencies` (List) and `dependencies_complete` (Boolean), with
  the same definitions as on `CoreGeneratorDefinition`, and the relationship `instances` to
  `CoreCheckInstance`, `kind=RelKind.GENERIC`, cardinality many, optional, identifier
  `check_instance__check_definition`, delete behavior `CASCADE`, as on
  `CoreGeneratorDefinition.instances`.
- [X] T035 On `CoreStandardCheck` in `core/schema/definitions/core/propose_change_validator.py`, add
  the optional Text attribute `check_instance_id`. Add `(InfrahubKind.CHECKDEFINITION, "fingerprint")`
  to `core/diff/conflicts_enricher.py::_IMPORT_COMPUTED_ATTRIBUTES`; leave `dependencies` and
  `dependencies_complete` out (research R1, plan finding 12).
- [X] T036 Run `uv run invoke backend.generate` so `core/schema/generated/`, `core/protocols.py`,
  `backend/tests/protocols.py`, `python_sdk/infrahub_sdk/protocols.py` and
  `python_sdk/infrahub_sdk/schema/generated/` have the new node and attributes for the code below.
  Commit the SDK files on the SDK branch (T008). Never edit generated files by hand. Phase 10
  regenerates every generated file again at the end.
- [X] T037 [P] Create the package `backend/infrahub/checks/`, following the package layout of
  `backend/infrahub/generators/` and the package init rules in
  `dev/knowledge/backend/package-init-files.md`, with `models.py`:
  - `CheckDefinitionRunSource` (enum: `IMPORT`, `MERGE`, `USER`); it goes in `models.py` because the
    module layout rule keeps classes out of `constants.py`;
  - `RequestCheckDefinitionRun` (`branch: str`, `check_definition_id: str`, `repository_id: str`,
    `target_members: list[str]`, `source: CheckDefinitionRunSource`; property
    `evaluates_every_member`, true when `target_members` is empty);
  - `CheckDefinitionModel` implementing the `core/regeneration/models.py::RegenerationDefinition`
    protocol with the fields in data-model.md (`query_id`, `query_name`, `query_payload` required;
    `group_id` optional; `source_noun = "check"`, `instance_noun = "check instances"`);
  - `QuerylessCheckDefinition` (`definition_id`, `definition_name`, `repository_id`, optional
    `group_id`), used only by the proposed change flows (owner decision 3);
  - a `Literal` discriminator field on `CheckDefinitionModel` and `QuerylessCheckDefinition`, because
    the second has a subset of the first's fields and Prefect decodes the union from JSON;
  - `CheckDefinitionRunSummary` (counts by reason).
- [X] T038 Add the server-side schema check for branches that are not rebased (contracts/internal-interfaces.md,
  "Schema check"): `await registry.get_branch(db=db, branch=name)` first, then
  `registry.schema.get_schema_branch(name=name).has(name=InfrahubKind.CHECKINSTANCE)`. Put it in
  `checks/` so `request_proposed_change_user_checks`, `request_check_definition_run` and the mutation
  call the same function. `validate_user_check_definition` reads the selection reason
  `BRANCH_NOT_REBASED` of its request instead. The import uses its own check (T057, owner decision
  4).
- [X] T039 Add one component in `checks/` (for example `checks/instances.py::CheckInstanceStore`) that
  owns the check instances of a definition on a branch, so the flows only call it
  (`dev/guidelines/backend/component-design.md`): load them with `subscriber_of_groups` in one
  `client.filters(kind=CoreCheckInstance, definition__ids=[...])`; under
  `lock.registry.get(name=f"{branch}:{definition_id}", namespace="check-instance")` reload them and
  create the missing ones in one batch; when a member has more than one instance (possible after a
  rebase), keep the most recently updated one, with the lowest ID breaking a tie (owner decision 12);
  for a run over every member, delete in one batch the instances of members that left the group, the
  instances that do not match a targeted or global definition, and the duplicates that were not kept.
  Log one line per deleted instance. `request_check_definition_run` and
  `validate_user_check_definition` both use it; only `request_check_definition_run` runs over every
  member, so a proposed change never deletes a check instance.
- [X] T040 Add a component in `checks/` (for example `checks/members.py`) that loads the member IDs of
  target groups by reading the group's `members` relationship only, and then loads only the members
  that run, with the attribute values that `definition.parameters` reads, in one request, so
  `UserCheckData.variables` is built with `member.extract(params=definition.parameters.value)` as
  today. `git/utils.py::fetch_check_definition_targets` may serve the second read when every member
  runs.
- [X] T041 Change `git/models.py::UserCheckData`: remove `validator_id`, `validator_execution_id`,
  `check_execution_id`, `proposed_change` and `branch_diff`; add
  `validation: UserCheckValidation | None` (a model with `proposed_change_id` and `validator_id`, set
  only in a proposed change), `check_instance_id: str | None` and `run_reason: MemberRunReason`.
  `CheckRepositoryImportStatus` and `CheckRepositoryMergeConflicts` keep their required
  `validator_id`, `validator_execution_id` and `check_execution_id`.
- [X] T042 Add a `check_instance_id` parameter to `git/integrator.py::InfrahubRepository::execute_python_check`,
  which sets `check.check_instance` after it builds the check and before `run()` (research R10).
- [X] T043 Change `git/tasks.py::run_user_check` as contracts/internal-interfaces.md, "`run_user_check`
  behavior after the change", lists: write the check instance with
  `client.get(..., branch=model.branch_name)` and `save()`, because the instance is `LOCAL`; keep
  `CoreStandardCheck` on the default-branch client; without `validation`, skip `StoredUserCheckQuery`;
  pass `add_tags(nodes=[...])` a list without `None` entries, because `add_tags` does not filter
  them; log `run_reason`; keep `WorkflowType.USER`.
- [X] T044 Change the result lookup in `git/graphql_queries.py` to two queries in one request: by
  `validator__ids` and `check_instance_id__value`, and when nothing is found, by `validator__ids`,
  `name__value` and `check_instance_id__isnull: true` (research R11).
- [X] T045 Implement `checks/tasks.py::request_check_definition_run(model: RequestCheckDefinitionRun)`
  with the steps in research R8, using T039 and T040: load the member IDs and the check instances;
  create the missing instances, and when `evaluates_every_member`, delete the obsolete ones; run each
  member through `GIT_REPOSITORY_USER_CHECK_RUN` with reason `REQUESTED` for named members and
  `EVERY_MEMBER` otherwise; return a `CheckDefinitionRunSummary`; log the counts by reason (FR-024).
  Handle a global check with one `UserCheckData` and no variables (research R9). On a branch that is
  not rebased (T038), raise an error that asks for a rebase.
- [X] T046 Implement `checks/tasks.py::run_check_definitions(branch, source, include_repository_ids=None,
  exclude_repository_ids=None)`, which submits `REQUEST_CHECK_DEFINITION_RUN` once per check
  definition of the branch that has a query, filtered with
  `core/regeneration/definitions.py::selects_repository`, and logs one line per definition without a
  query that it skips (owner decision 3).
- [X] T047 Register `REQUEST_CHECK_DEFINITION_RUN` (`request-check-definition-run`) and
  `TRIGGER_CHECK_DEFINITION_RUN` (`trigger-check-definition-run`) as `WorkflowType.CORE` in
  `workflows/catalogue.py`, with the parameters in contracts/internal-interfaces.md, "Workflows".
  Give them the same `tags` as `REQUEST_GENERATOR_DEFINITION_RUN` and
  `TRIGGER_GENERATOR_DEFINITION_RUN` (for example `WorkflowTag.DATABASE_CHANGE`), and insert them in
  `WORKFLOWS` in alphabetical order of the constant names, which
  `backend/tests/unit/workflows/test_catalogue.py::test_workflows_sorted` requires.

**Checkpoint**: check instances are written on any branch through `REQUEST_CHECK_DEFINITION_RUN`.

---

## Phase 6: Backend step 4, run mutation `CoreCheckDefinitionRun` (US3, FR-020 to FR-022, research R12)

**Goal**: a user or an external CI pipeline runs a check definition on a branch through GraphQL.

**Independent test**: quickstart scenario 4 and the mutation part of scenario 5b.

- [X] T048 [P] [US3] Component test in new module
  `backend/tests/component/graphql/test_mutation_check_definition_run.py`, with `WorkflowRecorder`
  (not `unittest.mock`):
  - with create and update permission on `CoreCheckInstance` (`ALLOW_OTHER`) on branch `feat-x`, the
    mutation submits `REQUEST_CHECK_DEFINITION_RUN` with the two member IDs in `target_members` and
    `source=USER`;
  - the definition name passed as `id` submits the same request as its ID;
  - without the permission, the mutation returns the exact permission error, also for an unknown
    definition ID (the permission check runs first), no workflow is submitted and no check instance
    is created or changed;
  - on the default branch, with `edit_default_branch` granted, the permission is checked with
    `ALLOW_DEFAULT`;
  - an unknown definition ID returns the exact not-found error;
  - on a branch that is not rebased, the mutation returns the exact error that asks for a rebase;
  - `nodes` is ignored for a global check.
- [X] T049 [P] [US3] Functional test in new module
  `backend/tests/functional/checks/test_mutation_check_definition_run.py`, following
  `backend/tests/functional/generator/test_mutation_generator.py`: with `wait_until_completion: true`,
  the call returns after both members ran and their check instances on `feat-x` hold the results;
  `wait_until_completion: false` returns a `task` at once; with an open proposed change on `feat-x`,
  its `CoreUserValidator` nodes and results do not change (FR-022).
- [X] T050 [US3] Implement `graphql/mutations/check_definition.py::CheckDefinitionRequestRun` with
  the input and output in contracts/check-definition-run.graphql, following
  `GeneratorDefinitionRequestRun` for the mutation shape and `api/artifact.py::generate_artifact` for
  the order of checks (owner decision 11). In `mutate`: first call
  `graphql_context.active_permissions.raise_for_permissions` with
  `ObjectPermission(namespace="Core", name="CheckInstance")` for `CREATE` and `UPDATE`
  (`ALLOW_DEFAULT` on the default or global branch, otherwise `ALLOW_OTHER`); then run the schema
  check (T038); then resolve the definition on the request's branch with
  `get_one_by_id_or_default_filter`, so `id` accepts the ID or the name, and load its repository and
  target group peers to build the request; then submit or execute `REQUEST_CHECK_DEFINITION_RUN` with
  `source=USER` and the default workflow priority (not `WorkflowPriority.HIGH`), depending on
  `wait_until_completion` (default true). Do not repeat the branch status check, which the GraphQL
  middleware already applies.
- [X] T051 [US3] Register the mutation as `CoreCheckDefinitionRun` in `graphql/schema.py`, next to
  `CoreGeneratorDefinitionRun` in `InfrahubBaseMutation`.
- [X] T052 [P] [US3] Add an `added` changelog fragment in `changelog/`: a check definition can be run
  on a branch through the GraphQL mutation `CoreCheckDefinitionRun`, for every member or for selected
  members, and each member's last result is stored as a check instance node (`CoreCheckInstance`).

**Checkpoint**: US3 is usable through the GraphQL API. The Run action follows in Phase 13.

---

## Phase 7: Backend step 5, baseline from the repository import (US2, FR-016, FR-017, FR-019, research R7, R8, R18)

**Goal**: an import on the default branch stores the fingerprint and dependency files of each check
definition and runs every member when a definition is created, changed or gets its first
fingerprint.

**Independent test**: quickstart scenario 1.

- [X] T053 [P] [US2] Unit tests in new module
  `backend/tests/unit/git/fingerprint/test_composer_check_definition.py`, following
  `test_composer_generator_definition.py`: a change to each hashed input (query fingerprint,
  dependency blob SHA, `dependencies_complete`, `watch`, `parameters`, `file_path`, `class_name`,
  `target_group_id`, `timeout`) changes the fingerprint; `name` is only the registry key, as for
  generators; the commit ID is folded in when there is no `watch` block, when the closure is
  incomplete and when the query fingerprint is not resolved, and not otherwise; a non-canonical path
  is rejected in `__post_init__`. Pin literal expected hashes where the existing generator tests do.
  In `backend/tests/unit/git/fingerprint/test_composition_completeness.py`, move `check_definitions`
  from `SECTIONS_NOT_AN_INPUT` to `SECTIONS_WITH_A_DEFINITION_KIND`.
- [X] T054 [P] [US2] Unit tests for the closure: `git/closure_builder/python_closure.py::PythonClosure::supports`
  accepts a check definition config, and the closure of a check includes its Python file and its
  `watch` files. Put them next to the existing closure builder unit tests.
- [X] T055 [P] [US2] Import test in new module
  `backend/tests/integration/git/test_fingerprint_check_definition.py`, following
  `backend/tests/integration/git/fingerprint_base.py` and `test_fingerprint_generator_definition.py`
  (the existing import fingerprint tests live there):
  - an import on the default branch stores `fingerprint`, `dependencies` and `dependencies_complete`
    on each check definition;
  - it submits `REQUEST_CHECK_DEFINITION_RUN` with `source=IMPORT` and no `target_members` for a
    created definition, for each changed input (query, file path, class name, parameters, timeout,
    targets, dependencies, fingerprint) and for a definition with no fingerprint before the import
    (FR-017), and logs the reason for each;
  - a second import with no change submits nothing;
  - an import on another branch stores the attributes and submits nothing (D5);
  - an import on a branch that is not rebased neither reads nor writes the three attributes and
    succeeds (research R19).
- [X] T056 [US2] Add `CheckDefinitionFingerprintInput` (frozen, `kw_only`, fields as in
  contracts/internal-interfaces.md, "Fingerprint"),
  `git/fingerprint/composer.py::FingerprintComposer::compose_check_definition` and
  `CHECK_DEFINITION` in `git/fingerprint/registry.py::FingerprintKind`, following
  `GeneratorDefinitionFingerprintInput` and `compose_generator_definition`, with `timeout` added and
  `convert_query_response` left out.
- [X] T057 [US2] Add the check config to the closure builder and the import plan:
  `InfrahubCheckDefinitionConfig` in `git/closure_builder/protocols.py::TransformConfig` and in
  `PythonClosure::supports`; a pair type like `GeneratorDefinitionWithClosure` that carries the
  check's `CheckDefinitionInformation`, its `watch` block and its closure, used by
  `ObjectImportPlan.check_definitions`. Build the closure in
  `git/integrator.py::InfrahubRepository::_build_python_check_definitions`. Add the import's schema
  check for branches that are not rebased: read the imported branch's schema through the SDK client
  and look for `CoreCheckInstance` (owner decision 4).
- [X] T058 [US2] Compose the fingerprint in
  `git/integrator.py::InfrahubRepository::_apply_python_check_definitions`, before `check.query` is
  replaced by the query node ID, as `_apply_generator_definitions` composes before it resolves
  references: add a `fingerprint_composer` parameter, passed from `apply_import_plan` (which builds it
  with `_build_fingerprint_composer`) and from `import_python_check_definitions`. Store the three
  attributes in `create_python_check_definition` and `update_python_check_definition`, and compare
  them in `compare_python_check_definition`. Skip all three on a branch that is not rebased.
- [X] T059 [US2] Make `_apply_python_check_definitions` return a `CheckDefinitionImportResult` with,
  for each created or changed definition, its ID and reasons (`CREATED`, `DEFINITION_CHANGED`,
  `DEPENDENCIES_CHANGED`, `FINGERPRINT_CHANGED`, `FIRST_FINGERPRINT`). `compare_python_check_definition`
  returns a `bool`, so compute the reasons in the loop over definitions present in both, where
  `FIRST_FINGERPRINT` is `existing_check.fingerprint.value is None`.
- [X] T060 [US2] In `git/integrator.py::InfrahubRepository::apply_import_plan`, after
  `_import_failure_boundary` and next to `announce_commit_update`, when the branch is
  `registry.default_branch`, submit `REQUEST_CHECK_DEFINITION_RUN` with `source=IMPORT` and no
  `target_members` through `get_workflow()` for each entry of the `CheckDefinitionImportResult` that
  has a query, and log one line per definition with its reason (FR-024); log one line per definition
  without a query, which starts nothing (owner decision 3). Decide and document what happens on the
  `self.reinitialized` early return. Submit nothing on other branches.

**Checkpoint**: the first import on the default branch after the upgrade builds the baseline
(quickstart scenario 1).

---

## Phase 8: Backend step 6, post-merge selection (US2, FR-004, FR-015, FR-018, research R4 to R6)

**Goal**: after a merge, checks run on the default branch for the affected members, including the
generator cascade and held runs.

**Independent test**: quickstart scenario 6.

### Tests for Phase 8

- [X] T061 [P] [US2] Unit tests in `backend/tests/unit/git/writeback/test_models.py`: a stored format
  1 `HeldRegeneration` value reads as format 2 with no held check definitions; a new value writes
  format 2; `check_definitions` takes part in `is_empty`, `with_hold`, `lease_window`,
  `without_window`, `ReleaseLease::over`, `ReleaseLease::window` and `_cleaned_expired_leases`.
  Update `test_widen_marker_stores_the_name_of_its_reason`, which expects `"format": 1`, and in
  `backend/tests/unit/git/writeback/test_store.py` change the `format_of_a_later_release` case from
  format 2 to format 3.
- [X] T062 [P] [US2] Unit tests in new module
  `backend/tests/unit/core/merge/selective_regen/definition_selector/test_check_selector.py`,
  following `test_generator_selector.py`: a check definition with no fingerprint is selected with
  every member and reason `DEFINITION_MISSING_FINGERPRINT`; an artifact definition or generator with
  no fingerprint does not force the check definitions of its repository; a global check definition
  is selected by the gate or a forced trigger and gives a request with no members; an unsubscribed
  member of a selected definition runs; a merge that does not select a definition with no check
  instances runs nothing for it (FR-018); `consolidate` joins `target_members` with an empty list
  meaning every member; `full_regeneration_parameters` pass `source=MERGE`.
- [X] T063 [P] [US2] Unit tests in `backend/tests/unit/core/merge/selective_regen/test_orchestrator.py`
  and `test_fallbacks.py`: `_plan` passes only the definitions of participants with
  `follows_repository_fallback` to `repositories_forcing_full_regeneration`; for artifact
  definitions and generators the result is the same as before. In `test_gate.py`: `evaluate` with
  `group_id=None` skips the group membership test. In `definition_selector/test_base.py`: the global
  branch runs before `_map_subscribers_by_member`. Set `follows_repository_fallback` on the test
  selectors that subclass `DefinitionSelectorBase`:
  `backend/tests/helpers/selective_regen.py::ForcingTemplateSelector`, the stub in
  `test_orchestrator.py` and the stub in `definition_selector/test_base.py`.
- [X] T064 [P] [US2] Unit tests in `backend/tests/unit/core/merge/test_regeneration_dispatcher.py`,
  `test_regeneration_release.py` and `test_regeneration_barrier.py`: `dispatch_requests` submits
  `check_runs`; `_owned` and `_join_requests` handle `RequestCheckDefinitionRun`;
  `submit_full_regeneration` submits `TRIGGER_CHECK_DEFINITION_RUN`; held check definitions are
  released, narrowed by `target_members`, counted in `unresolved`, and not sent one by one in
  `terminals` mode; `_candidates_by_identifier` includes `held.check_definitions`; the terminal full
  regeneration from `planner.terminal_full_regenerations` (source-failure fallback and `terminals`
  mode) includes `TRIGGER_CHECK_DEFINITION_RUN`.
- [X] T065 [P] [US2] Update the tests that expect exactly the two `TRIGGER_*` workflows to also expect
  `TRIGGER_CHECK_DEFINITION_RUN`: `backend/tests/component/message_bus/operations/event/test_branch.py`,
  `backend/tests/component/core/merge/test_held_regeneration.py` and
  `backend/tests/integration/git/test_git_live_remote.py`.
- [X] T066 [P] [US2] Component test in `backend/tests/component/proposed_change/test_merge_selective_regen.py`
  (or a new sibling module for checks), with `WorkflowRecorder`: a merge that changes one member's
  data dispatches `RequestCheckDefinitionRun` with that member in `target_members`; with
  `selective_execution_after_merge` off, `TRIGGER_CHECK_DEFINITION_RUN` is submitted; a check
  definition without a query gets no request and one log line (owner decision 3). Pin the setting in
  a save/restore fixture. Extend
  `backend/tests/integration/proposed_change/test_merge_selective_regen.py::TestGeneratorOutputSelection`
  with a check that reads nodes a generator writes, so the cascade selects it.

### Implementation for Phase 8

- [X] T067 [US2] Update the docstring of `core/regeneration/models.py::RegenerationDefinition` and the
  text of `RegenerationReason.MISSING_FINGERPRINT` to name the definition kinds they cover. Update
  the docstrings that name only artifact and generator definitions:
  `core/merge/regeneration_dispatcher.py::submit_full_regeneration` and the dispatcher class,
  `core/merge/selective_regen/models.py`,
  `core/merge/selective_regen/orchestrator.py::build_merge_selective_regeneration` and
  `core/merge/selective_regen/participant.py::CascadeParticipant::load`.
- [X] T068 [US2] In `core/merge/selective_regen/models.py`, add `CheckDefinitionModel` to
  `DefinitionModel` and `RequestCheckDefinitionRun` to `RegenerationRequest`, and change
  `LoadedDefinition.group_id` to `str | None`. In
  `core/merge/selective_regen/gate.py::DefinitionGate::evaluate`, accept `group_id: str | None`.
- [X] T069 [US2] In `core/merge/selective_regen/definition_selector/base.py::DefinitionSelectorBase`:
  add `follows_repository_fallback: ClassVar[bool]` (set to `True` on `ArtifactSelector` and
  `GeneratorSelector`); apply `forced_repositories` only when it is set; add the branch for a
  definition with `group_id is None` before `_map_subscribers_by_member`; add a hook for extra
  per-definition triggers next to `candidate_triggers`; add the `subscribed` input to
  `_should_render`. `_map_subscribers_by_member` loads the selector's `subscriber_relationships`,
  which only `CheckSelector` extends with `subscriber_of_groups`, and returns, for each member, its subscriber ID and whether it is subscribed (research R10), instead of the
  `dict[str, str]` of `core/regeneration/members.py::map_subscriber_ids_by_member`; the artifact and
  generator selectors pass `subscribed=True` to `member_run_reason`, so their behavior does not
  change.
- [X] T070 [US2] Add a public read-only `follows_repository_fallback` property to
  `core/merge/selective_regen/participant.py::CascadeParticipant`, and in
  `core/merge/selective_regen/orchestrator.py::MergeSelectiveRegeneration::_plan` pass only those
  participants' definitions to `repositories_forcing_full_regeneration`.
- [X] T071 [US2] Create `core/merge/selective_regen/definition_selector/check_selector.py::CheckSelector`
  with the class attributes in contracts/internal-interfaces.md, "Post-merge selection";
  `load_definitions` returns only definitions with a query and logs one line for each definition
  without one (owner decision 3); the `DEFINITION_MISSING_FINGERPRINT` trigger through the new hook;
  `consolidate`; `full_regeneration_parameters`. Add `CascadeTerminal(CheckSelector(...))` in
  `orchestrator.py::build_merge_selective_regeneration`, and build `CheckSelector` in
  `core/merge/builder.py::build_held_regeneration_releaser`.
- [X] T072 [US2] In `core/merge/regeneration_dispatcher.py`: `submit_full_regeneration` also submits
  `TRIGGER_CHECK_DEFINITION_RUN`; `PostMergeRegenerationDispatcher::dispatch_requests` gains
  `check_runs`; `_owned` and `_join_requests` gain the check case in their exhaustive `match`.
- [X] T073 [US2] In `git/writeback/models.py`: add `check_definitions: tuple[HeldItem, ...] = ()` to
  `HeldRegeneration` and `ReleaseLease`; change `HeldRegeneration.format` to `Literal[1, 2] = 2` with
  a `model_validator(mode="before")` that reads format 1 as format 2 (the other `format` fields in
  the module belong to other models and do not change); include the new field in `is_empty`,
  `with_hold`, `lease_window`, `without_window`, `ReleaseLease::over`, `ReleaseLease::window` and
  `_cleaned_expired_leases`; update the docstrings of `HeldItem` and `HeldWiden` (`terminals` covers
  artifact and check definitions). Update the log text in `git/writeback/abandoner.py`.
- [X] T074 [US2] In `core/merge/regeneration_barrier.py::_candidates_by_identifier`, add
  `held.check_definitions`. In `core/merge/regeneration_release.py`: add `check_requests` to
  `HeldDefinitionSource`, `check_selector` to `HeldDefinitionResolver`, and handle held check
  definitions in `HeldRegenerationReleaser::release` and `_release_repository` (narrowing field
  `target_members`), skipping them one by one in `terminals` mode; change the log line to name
  artifact and check definitions.
- [X] T075 [US2] Update the description of `selective_execution_after_merge` in
  `backend/infrahub/config.py` to name check definitions, then run `uv run invoke docs.generate` to
  regenerate the configuration reference.
- [X] T076 [P] [US2] Add a `changed` changelog fragment in `changelog/`: merges into the default
  branch and repository imports on the default branch now run the affected user checks there and
  store their results as check instances; `selective_execution_after_merge` also applies to checks.

**Checkpoint**: US2 is complete: imports and merges keep the default branch baseline current.

---

## Phase 9: Backend step 7, proposed change selection (US1, FR-001 to FR-010, FR-024, research R9, R14, R15)

**Goal**: a proposed change runs, shows and waits for only the affected check definitions and
members, and the task log states why.

**Independent test**: quickstart scenarios 2, 3, 8 and 9.

### Tests for Phase 9

- [X] T077 [P] [US1] Functional test in new module
  `backend/tests/functional/checks/test_selective_user_checks.py`, async tasks inline:
  - with check instances on the default branch, a branch that changes one member that is the root
    node of the query runs that member only, and the definition task log reads "1 member ran:
    impacted by the change. N did not run: not impacted" (SC-001, SC-004);
  - a definition whose inputs and read data the branch does not change gets no validator, and the
    pipeline task log lists it with the reason (SC-002);
  - for the same branch, query and target group, the members that run equal the members an artifact
    definition would regenerate (SC-003);
  - a member without a check instance and a member without a subscription run, with those reasons;
  - a definition with no fingerprint and a definition without a query run every member;
  - a change to the Python file, a `watch` file, the query or the definition runs every member
    (FR-001), and a definition without `watch` runs every member when the branch imports a commit
    (FR-005);
  - the run writes check instances and subscriptions on the source branch and leaves the default
    branch unchanged (FR-013);
  - a global check runs when it is selected and when it has no check instance on the source branch,
    and loses its validator when it is not selected (research R9);
  - a member that the branch adds to the target group runs in the first run and again in a second
    full run with no other change, with reason `IMPACTED` and the detail "joined the target group on
    this branch", so its failed result stays and the merge stays blocked (owner decision 9,
    quickstart scenario 3b).
- [X] T078 [P] [US1] Functional test in new module
  `backend/tests/functional/checks/test_user_check_cleanup.py` for
  `proposed_change/tasks.py::validate_user_check_definition` (FR-006, FR-007, FR-009, User Story 1
  scenario 3):
  - run A fails a member, the branch reverts it, run B does not select it: the result is deleted, the
    validator is deleted when no result remains, and the merge check accepts the proposed change;
  - a definition selected with at least one member run keeps its validator;
  - a definition selected with no member run loses its validator;
  - a deletion request for a definition or repository deleted on the branch deletes the validator,
    and a validator already removed by the cascade is not an error;
  - results without `check_instance_id` are deleted by display label when their member is not
    selected;
  - the result of a member that left the target group on the branch is deleted, and so is a result
    from before the upgrade whose display label matches no current member (owner decision 10);
  - two members that run with the same display label and one result from before the upgrade: the
    result is matched before the member runs start, and after the run each member has exactly one
    result (owner decision 10, SC-005);
  - each deleted result and validator has a task log line with its reason;
  - a failed check instance on the default branch adds no result to the proposed change.
- [X] T079 [P] [US1] Component test in new module
  `backend/tests/component/proposed_change/test_user_check_validation_lock.py`, following
  `test_artifact_retry_concurrency.py`: two runs of the same definition in the same proposed change
  do not overlap (FR-008), and a cancelled run does not release the lock while member checks still
  write.
- [X] T080 [P] [US1] Component test in `backend/tests/component/checks/test_branch_not_rebased.py`
  (from T030), with `WorkflowRecorder`: on a branch that is not rebased,
  `REQUEST_PROPOSED_CHANGE_USER_CHECKS` submits `REQUEST_USER_CHECK_DEFINITION_CHECK` for every
  definition with every member selected and reason `BRANCH_NOT_REBASED`, and logs that the branch must
  be rebased; the definition flow submits member runs with `check_instance_id=None`, creates no check
  instance and deletes no result (quickstart scenario 9).
- [X] T081 [P] [US1] Functional test in `backend/tests/functional/checks/test_selective_user_checks.py`
  (or a sibling module): on a rebased branch, results without `check_instance_id` from before the
  upgrade are updated once by the next full run, get `check_instance_id`, and no duplicate result is
  created (SC-006, FR-025).

### Implementation for Phase 9

- [X] T082 [US1] Add `RequestProposedChangeUserChecks`, `RequestUserCheckDefinitionCheck`
  (`check_definition: CheckDefinitionModel | QuerylessCheckDefinition`,
  `selection_reasons: list[RegenerationTrigger]`, plus the proposed change fields) and
  `RequestUserCheckValidatorDeletion` (`check_definition_id: str`, `validator_id: str`,
  `proposed_change: str`, `source_branch: str`) to `proposed_change/models.py`. Give the two request models a `Literal`
  discriminator, because the flow takes their union.
- [X] T083 [US1] Add `GATHER_CHECK_DEFINITIONS` and a parse function for check definitions in
  `core/regeneration/definitions.py`, next to `GATHER_ARTIFACT_DEFINITIONS` and
  `parse_artifact_definitions`, plus a variant that leaves out the three new attributes for branches
  that are not rebased. The parse function returns `CheckDefinitionModel` for a definition with a
  query and `QuerylessCheckDefinition` otherwise.
- [X] T084 [US1] Move `_wait_for_check_run` and the task-and-drain wrapper `_run_artifact_checks` from
  `proposed_change/tasks.py` to `core/validators/checks_runner.py`, next to
  `run_checks_and_update_validator`, with the public names `wait_for_check_run` and
  `run_checks_until_drained` and their timeouts as named constants
  (`dev/guidelines/constants.md`). Update the artifact callers and move the tests in
  `backend/tests/unit/proposed_change/test_tasks.py` that import `_wait_for_check_run` (research R2).
- [X] T085 [US1] Implement `proposed_change/tasks.py::request_proposed_change_user_checks` with the
  seven steps in research R14, using T039, T040 and T083: schema check first, with the path for a
  branch that is not rebased (every definition, every member, reason `BRANCH_NOT_REBASED`); one query
  for every check definition; one read of the member IDs of every target group; one read of the check
  instances of every definition, with `subscriber_of_groups`; `DefinitionChangeSelector` for each
  definition with a query, plus the triggers `DEFINITION_MISSING_FINGERPRINT`,
  `MEMBERS_WITHOUT_CHECK_INSTANCE`, `MEMBERS_WITHOUT_SUBSCRIPTION`, `MEMBERS_ADDED_TO_TARGET_GROUP`
  when the branch adds members to the target group (owner decision 9), and `NO_QUERY` for a
  definition without a query (owner decision 3); list the `CoreUserValidator` nodes; submit
  `REQUEST_USER_CHECK_DEFINITION_CHECK` for each selected definition and a
  `RequestUserCheckValidatorDeletion` for each unselected definition that has a validator; log each
  definition that does not run, with its reason. Keep the selection loop in a component, not in the
  flow body (`dev/guidelines/backend/component-design.md`).
- [X] T086 [US1] Implement `proposed_change/tasks.py::validate_user_check_definition` with the nine
  steps in research R14, under
  `lock.registry.get(name=f"{proposed_change_id}:{check_definition_id}", namespace="user-check-validation")`,
  taking the `check-instance` lock (inside T039) after it, never the other way round:
  - a deletion request deletes the validator and its results, logs it, and returns;
  - a branch that is not rebased, which the request marks with the selection reason
    `BRANCH_NOT_REBASED`, skips `DefinitionChangeSelector` and `MemberSelector`, runs every member
    with the member reason `BRANCH_NOT_REBASED`, skips the check instance reads and writes, deletes no
    result and passes `check_instance_id=None`;
  - a definition without a query or without a fingerprint skips `DefinitionChangeSelector` and
    `MemberSelector` and runs every member with the member reason `EVERY_MEMBER` and the detail "the
    check definition has no query" or "the check definition has no fingerprint"; a member without a
    check instance or without a subscription gets `NO_CHECK_INSTANCE` or `NO_SUBSCRIPTION`;
  - a global check skips `MemberSelector`; its one instance gets the member reason
    `NO_CHECK_INSTANCE`, `EVERY_MEMBER`, `IMPACTED` or `NOT_IMPACTED`, and does not run with
    `NOT_IMPACTED`;
  - otherwise it calls `DefinitionChangeSelector` for "every member", then `MemberSelector` with
    `added_member_ids` set to the members that the branch adds to the target group (owner decision
    9);
  - when no member runs, it deletes the validator and its results and logs it;
  - it finds the validator with `client.filters(kind=CoreUserValidator, proposed_change__ids=...,
    check_definition__ids=...)` and passes it to `start_validator`;
  - it creates the missing check instances of the members that run through T039;
  - before any member runs, it matches each result without `check_instance_id` to the member that
    runs with the same display label, when exactly one does, and sets its `check_instance_id`;
  - it then deletes, in one batch, every result of the validator that does not belong to a member
    that runs: results of unselected members, of members that left the target group, and results
    without `check_instance_id` that matched no member (owner decision 10), with one log line each;
  - it loads the selected members through T040 and runs them through `GIT_REPOSITORY_USER_CHECK_RUN`
    and `run_checks_until_drained`, passing each `MemberDecision.reason` as
    `UserCheckData.run_reason`;
  - it logs the members that ran and did not run, counted by the detail of each decision.

  Keep the steps in components, as in T085.
- [X] T087 [US1] Register `REQUEST_PROPOSED_CHANGE_USER_CHECKS` (`proposed-changed-user-checks`) and
  `REQUEST_USER_CHECK_DEFINITION_CHECK` (`user-check-definition-validation`) as
  `WorkflowType.INTERNAL` in `workflows/catalogue.py`, in alphabetical order in `WORKFLOWS`. Remove
  `GIT_REPOSITORY_USER_CHECKS_TRIGGER` and `GIT_REPOSITORY_USER_CHECKS_DEFINITIONS_TRIGGER` from the
  definitions and from `WORKFLOWS`.
- [X] T088 [US1] In `proposed_change/tasks.py::repository_checks`, replace the per-repository
  submission of `GIT_REPOSITORY_USER_CHECKS_TRIGGER` with one submission of
  `REQUEST_PROPOSED_CHANGE_USER_CHECKS` after the loop, when `run_user_checks` is set. Extend the
  T009 test to assert it.
- [X] T089 [US1] Remove `git/tasks.py::trigger_user_checks`,
  `git/tasks.py::trigger_repository_user_checks_definitions`, `git/models.py::TriggerRepositoryUserChecks`
  and `git/models.py::UserCheckDefinitionData`, and their imports in `git/tasks.py` and
  `proposed_change/tasks.py`. No backend test, event, trigger or docs file references them; the
  frontend labels stay until T111. Keep `git/utils.py::fetch_check_definition_targets` if T040 uses
  it, otherwise remove it.
- [X] T090 [P] [US1] If PR #11868 has merged by now and added the rule "Send `check_type: USER` or
  `check_type: REPOSITORY`, never both" to `dev/guidelines/checks-pipeline.md`, remove the rule
  (research R13).
- [X] T091 [US1] Rewrite the assertions of
  `backend/tests/integration/proposed_change/test_proposed_change_conflict.py::test_rerun_user_checks_runs_the_added_member_and_deletes_the_result_of_a_member_not_selected`
  for the new behavior: the branch adds a member to the group, so on the rerun that member runs again
  (owner decision 9), and the result of a member that is not selected is deleted (FR-006). Update the pinned
  counts in `backend/tests/integration_docker/test_telemetry_usage_counts.py`
  (`git-repository-run-user-check` and `CoreUserValidator`) for default-branch runs and selection,
  and confirm that `backend/tests/component/telemetry/test_task_manager.py` still counts
  `git-repository-run-user-check`.
- [X] T092 [P] [US1] Add an `added` or `changed` changelog fragment in `changelog/` (pick the type
  with the `creating-changelog-entries` skill): a proposed change now runs a user check only for the
  check definitions and members the branch affects, deletes the results and validators of what it
  did not select, matches each result to its member instead of its display label, and the task log
  states why each check ran or did not run.

**Checkpoint**: US1 is complete in the backend.

---

## Phase 10: Backend step 8, regenerated files

**Purpose**: every generated file that CI validates is committed in the right pull request. Runs
after Phases 5 to 9.

- [X] T093 Run `uv run invoke backend.generate`, `uv run invoke schema.generate-graphqlschema` and
  `uv run invoke schema.generate-jsonschema`, then
  `cd frontend/app && pnpm codegen && pnpm codegen:graphql` (and `pnpm codegen:openapi` if
  `schema/openapi.json` changed). Commit in the backend pull request `core/schema/generated/`,
  `core/protocols.py`, `backend/tests/protocols.py`, `schema/schema.graphql` and the files in
  `frontend/app/src/shared/api/graphql/generated/`. Commit
  `python_sdk/infrahub_sdk/protocols.py` and `python_sdk/infrahub_sdk/schema/generated/` on the SDK
  branch and move the pointer to its new head (T008). Do not edit generated files by hand.
- [X] T094 Run `uv run invoke docs.generate` and `uv run invoke docs.validate` so the schema,
  configuration and events reference docs are current.

---

## Phase 11: Backend step 9, documentation, release notes and dev/knowledge

**Purpose**: the three documentation items under plan.md, "Release notes and docs", plus the
`dev/knowledge/` updates. Every change in `docs/docs/` goes through the OpsMill docs writing skill
(`opsmill-docs-writing-infrahub-docs`); lint alone is not enough.

- [X] T095 [P] With the OpsMill docs writing skill, update `docs/docs/checks/overview.mdx` to explain
  when a check runs:
  - in a proposed change, only the check definitions and members the branch affects run, and the
    task log states why;
  - a member without a stored result (check instance) on the branch always runs, so a check
    definition runs in a proposed change until a run on the branch has created a check instance for
    each of its members (plan finding 4);
  - how to declare `watch` for a check in `.infrahub.yml`, and that a check definition without
    `watch` runs every member whenever the branch imports a commit;
  - that merges and imports on the default branch start check runs;
  - that a check that overrides `collect_data` must pass `update_group` and `subscribers` itself, or
    its members run every time (plan finding 13);
  - that data read through the SDK client inside the check or from an external system does not
    select the check (D11).

  Update `docs/docs/git-integration/infrahub-yml.mdx` if it documents check definition keys.
- [X] T096 [P] With the OpsMill docs writing skill, document `CoreCheckDefinitionRun` on a new page in
  `docs/docs/checks/` (named by the skill; not `overview.mdx`, which T095 edits): inputs (`id` takes
  the ID or the name of the check definition), `wait_until_completion`, reading results from `CoreCheckInstance` (example from
  contracts/check-definition-run.graphql), and the permissions it needs: create and update on
  `CoreCheckInstance` for the branch, plus `edit_default_branch` for a run on the default branch, so
  an external CI pipeline's API token needs both to run checks on the default branch (plan finding 6).
- [X] T097 Write the release notes items from plan.md, "Release notes and docs", as a `changed`
  changelog fragment in `changelog/` and in a "Release notes" section of the backend pull request
  description:
  - the first import on the default branch after the upgrade runs every check once;
  - until a repository is imported on the default branch after the upgrade, every merge runs every
    member of its check definitions;
  - add `watch` blocks to check definitions and reimport each repository;
  - the order of steps after the upgrade, in one paragraph: upgrade, let the first import of each
    repository finish on the default branch, then rebase the open branches; a branch that is not
    rebased, or rebased before that first import, keeps running every check for every member;
  - the count of the `git-repository-run-user-check` workflow now includes default-branch and UI runs.

  No release notes page for the next release exists on this branch (the latest is
  `docs/docs/release-notes/infrahub/release-1_12_5.mdx`); ask the owner before creating one.
- [X] T098 [P] Create a `dev/knowledge/backend/` file for user checks (for example
  `dev/knowledge/backend/user-checks.md`) that covers check instances, the selection in a proposed
  change, the cleanup rules, the locks and their order, default-branch runs, definitions without a
  query and branches that are not rebased. Follow `dev/guidelines/documentation.md`, "Writing Style,
  For Internal Docs" and the "Don't" list. Add it to the "Knowledge" list in `backend/AGENTS.md`.
- [X] T099 [P] Update `dev/knowledge/backend/selective-merge-regeneration.md` for the third kind:
  `CheckSelector`, `follows_repository_fallback` and the narrowed missing-fingerprint fallback,
  global definitions without a target group, definitions without a query, held regeneration format 2.
  Update `dev/knowledge/backend/git-push-queue.md` where it describes the held regeneration format.
- [X] T100 Grep the diff for every claim in the changelog fragments, the docs pages, the
  `dev/knowledge/` files and the pull request description (identifiers, defaults, conditions), as
  AGENTS.md "Always Do" requires. If a later fix changed a value that this spec set states, update
  every file in `dev/specs/ifc-3720-selective-user-checks/` that repeats it.

---

## Phase 12: Backend pull request verification and merge order

**Purpose**: keep the existing suites green, then land both pull requests in the order plan.md sets.

- [X] T101 Run the backend tests that this feature adds or changes:
  `backend/tests/unit/core/regeneration/`, `backend/tests/unit/core/merge/`,
  `backend/tests/unit/git/writeback/`, `backend/tests/unit/git/fingerprint/`,
  `backend/tests/component/checks/`, `backend/tests/component/proposed_change/`,
  `backend/tests/component/core/diff/merge/`, `backend/tests/component/git/`,
  `backend/tests/component/graphql/test_mutation_check_definition_run.py`,
  `backend/tests/component/message_bus/operations/event/test_branch.py`,
  `backend/tests/component/core/merge/test_held_regeneration.py`, `backend/tests/functional/checks/`,
  the changed integration tests, plus `uv run invoke backend.test-unit`. Run component tests with
  `INFRAHUB_USE_TEST_CONTAINERS=true`.
- [X] T102 Add test data to `tests/e2e/proposed-changes/test_proposed_changes_checks.py` that makes a
  user check run in its proposed change, so the "User" entry it expects is present whether or not PR
  #11868 has merged (owner decision 7). Then run the E2E proposed change suite and keep it green:
  `uv run pytest -c tests/e2e/pytest.ini tests/e2e/proposed-changes -s --pdb`, including
  `TestProposedChangesChecks`.
- [ ] T103 Run quickstart scenarios 1 to 4 and 5b to 9 by hand on a development stack
  (`uv run invoke dev.build`, `uv run invoke dev.start`) and record the results in the pull request
  description.
- [ ] T104 Run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.lint`, then
  `uv run invoke docs.validate`. Ask the user to run `/pre-ci`.
- [ ] T105 Review the branch locally before the first push (the `code-review` skill or the rules in
  `REVIEW.md`), fix what it finds, then push and open the backend pull request against `develop` as a
  draft. The description follows `dev/guidelines/pull-requests.md`, states the comparison with other
  validator types from spec.md, "Behavior compared with other validator types"
  (`dev/guidelines/checks-pipeline.md`), records the owner decisions above, and links the SDK pull
  request. After it opens, pass its URL to the `reviewing-pull-requests` skill.
- [ ] T106 After the SDK pull request merges into `infrahub-develop`, move `python_sdk` to that merge
  commit on `origin/infrahub-develop` in an explicit submodule commit, re-run the SDK-related backend
  tests (T029, T077) and `uv run invoke docs.validate`, and only then merge the backend pull request
  into `develop`.

**Checkpoint**: the backend pull request is ready. Users run a check definition through the GraphQL
mutation only, and the task list shows the raw names of the new workflows until Phase 13 lands.

---

## Phase 13: Frontend tasks for later (separate work, after the backend pull request merges)

**Purpose**: the Run action, the workflow labels and the `checkTypesRunBy` change. The backend pull
request does not depend on this phase. These tasks use the GraphQL mutation and the generated types
from the backend pull request, so they start after it merges. Follow `frontend/app/AGENTS.md`.

### Run action (US3, FR-020, research R16)

- [ ] T107 [P] [US3] Vitest tests in `frontend/app/src/entities/checks/`, following
  `frontend/app/src/entities/generators/ui/node-generators-menu-section.test.tsx`: the use case
  `domain/use-cases/run-check-definition.ts` sends `wait_until_completion: false` with the selected
  node IDs or none; the button `ui/check-definition-run-button.tsx` offers "All members" and
  "Selected members" for a targeted check and runs at once with no popover for a global check, and
  shows a toast that links to the task.
- [ ] T108 [US3] Create the entity `frontend/app/src/entities/checks/` with
  `domain/model/check-definition.ts` (a `CHECK_DEFINITION_KIND` constant, as
  `entities/generators/domain/model/generator.ts` defines the generator kind),
  `api/run-check-definition-from-api.ts`, `domain/use-cases/run-check-definition.ts`,
  `ui/queries/run-check-definition.mutation.ts` and `ui/check-definition-run-button.tsx`, copied from
  `frontend/app/src/entities/generators/ui/generator-definition-run-button.tsx` (popover,
  `RelationshipComboboxList` filtered on `member_of_groups__ids`). No new shared component.
- [ ] T109 [US3] Render the button for `CHECK_DEFINITION_KIND` in
  `frontend/app/src/entities/nodes/object/ui/object-details/action-buttons/details-buttons.tsx::DetailsButtons`.
- [ ] T110 [US3] Add one targeted check with `targets` and a `watch` block to the fixture repository
  `backend/tests/fixtures/repos/infrahub-demo-edge/initial__main/` (Python file, query, `.infrahub.yml`
  entry and the target group object it targets). Only `tests/e2e/conftest.py` and
  `tasks/dev.py::infra_git_import` load this fixture, so the demo data that developers load gains the
  check too; the backend tests use `infrahub-demo-edge-integration` and do not change. Update the E2E
  tests that count checks or check definitions from it. Then write the E2E test in new module
  `tests/e2e/checks/test_check_definition_run.py` (pytest-playwright): the global check
  `backbone_link_redundancy` runs at once from its definition page; the targeted check runs for all
  members and for two selected members, and the check instances of those members hold the results.
  Run with `--pdb` when debugging.
- [ ] T111 [P] In `frontend/app/src/entities/tasks/domain/model/workflow-labels.ts`, add labels for
  `user-check-definition-validation`, `request-check-definition-run` and
  `trigger-check-definition-run` (`proposed-changed-user-checks` already gets "Proposed change"
  through `WORKFLOW_PREFIX_LABELS`). Keep the labels of `git-repository-trigger-user-checks` and
  `git-repository-user-checks-definition-trigger`, so past task runs keep a readable name.
- [ ] T112 [US4] PR #11868 has merged, so the frontend still assumes that a user check run also
  runs the repository checks. Update it and the Vitest tests that assert the pairing:
  - `frontend/app/src/entities/diff/domain/rules/check.ts::checkTypesRunBy`: return the requested
    check type alone, so the CI Pipeline tab no longer marks the User-defined checks and System
    checks groups busy together;
  - `check.ts::checkTypesToRun`: stop dropping `REPOSITORY` when `USER` is also requested, because
    a `USER` request no longer runs the repository checks;
  - `frontend/app/src/entities/diff/ui/checks/checks-text.ts`: the descriptions of
    `CoreUserValidator` and `CoreRepositoryValidator` no longer say that each type runs the other.
- [ ] T113 [P] [US3] Add an `added` changelog fragment in `changelog/`: a check definition page has a
  Run action that runs the check for all members of its target group or for selected members, and
  the task list shows readable names for the new check workflows.
- [ ] T114 Run `cd frontend && pnpm biome:fix`, `cd frontend/app && pnpm test -- entities/checks`
  (check CI's frontend-tests job if the local browser runner fails at teardown), and
  `uv run pytest -c tests/e2e/pytest.ini tests/e2e/checks -s --pdb`. Run quickstart scenario 5.

---

## Dependencies and execution order

### Phase dependencies

- Phase 1 (Setup): no dependency.
- Phase 2 (SDK pull request): after Phase 1. Can run in parallel with Phases 3 and 4. T008 continues
  through the backend work, because regenerated SDK files land on the SDK branch.
- Phase 3 (US4, retry split): after Phase 1. Depends on nothing else (research R13).
- Phase 4 (shared selection and reason types): after Phase 1. Blocks Phases 5, 8 and 9.
- Phase 5 (check instances): after T018 (Phase 4) and T008 (pushed SDK branch, for T031). Blocks
  Phases 6 to 9.
- Phase 6 (US3, mutation): after Phase 5.
- Phase 7 (US2, import baseline): after Phase 5.
- Phase 8 (US2, post-merge): after Phases 4 and 5.
- Phase 9 (US1, proposed change selection): after Phases 3, 4 and 5. T088 replaces the submission
  that T011 guards. The reason codes it uses come from T018, so it does not depend on Phase 8.
- Phase 10 (regenerated files): after Phases 5 to 9.
- Phase 11 (docs): after the behavior it documents.
- Phase 12 (verification and merge): after Phases 2 to 11. T106 needs the SDK pull request merged.
- Phase 13 (frontend): after the backend pull request merges. Not a dependency of any other phase.

### User story dependencies

- US4 is independent of the other stories.
- US3 (GraphQL part) needs the check instances from Phase 5; the Run action needs the merged backend.
- US2 needs Phase 5; its post-merge part also needs Phase 4.
- US1 needs Phases 4 and 5. It gives its full reduction only once US2 has built check instances on
  the default branch (spec, User Story 2, "Why this priority"), but it is testable alone by creating
  the baseline in the test setup.

### Within each phase

- Test tasks first; confirm they fail for the reason the phase fixes.
- Models and schema before flows; flows before workflow registration; changelog fragment last.

### Order and the release (research R18)

The fingerprint storage (T058) and the first-fingerprint run (T059, T060) must reach users in the
same release. Both are in the backend pull request, so merging it as one pull request satisfies this.

---

## Parallel opportunities

- Phases 2, 3 and 4 can run at the same time after Phase 1.
- Phases 6 and 7 can run at the same time after Phase 5.
- In Phase 4: T015, T016 and T017.
- In Phase 5: T025 to T030 (tests), and T037 alongside the schema tasks.
- In Phase 7: T053, T054 and T055.
- In Phase 8: T061 to T066.
- In Phase 9: T077 to T081.
- In Phase 11: T095, T096, T098 and T099.
- Every changelog fragment task marked [P].

### Example: Phase 5 tests

```text
Task: "T025 Component test test_check_instance_merge.py (merge copies no check instance, no conflict on fingerprint)"
Task: "T026 Component test test_check_instance_store.py (create, reuse, deletion rules, global checks)"
Task: "T028 Component test test_user_check_result_lookup.py (lookup by check_instance_id, label fallback, SC-005)"
Task: "T029 Functional test test_check_definition_run.py (results stored, target_members, run_reason)"
```

### Example: Phase 9 tests

```text
Task: "T077 Functional test test_selective_user_checks.py (SC-001 to SC-004, FR-013, global checks)"
Task: "T078 Functional test test_user_check_cleanup.py (FR-006, FR-007, FR-009)"
Task: "T079 Component test test_user_check_validation_lock.py (FR-008)"
Task: "T080 Component test test_branch_not_rebased.py (pipeline on a branch that is not rebased)"
```

---

## Implementation strategy

### Smallest useful increment

US1 is the story customers report, but it gives its reduction only with US2's default-branch
baseline, and both need Phases 4 and 5. The plan ships the backend as one pull request, so the
smallest increment that a user notices is the whole backend pull request (Phases 3 to 12). Inside
that pull request, US4 (Phase 3) is complete and testable on its own first.

### Order of work

1. Phase 1, then Phases 2, 3 and 4 in parallel.
2. Phase 5 once the SDK branch is pushed.
3. Phases 6 and 7, then Phase 8, then Phase 9.
4. Phases 10 and 11, then Phase 12 and the merge order in T106.
5. Phase 13 later, possibly by the frontend team.

---

## Notes

- Do not commit until the owner has reviewed this file. During implementation, commit after each
  task or logical group, with the conventional format `<type>: <description> [IFC-3720]`.
- Comments and docstrings follow `dev/guidelines/code-doc-style.md`: no ticket IDs, no spec
  vocabulary, one-sentence why-comments.
- Tests follow `dev/guidelines/backend/testing.md`: no `unittest.mock`, exact assertions, the
  dataclass test case pattern for parametrized unit tests, no references to tickets in test names.
- Do not run the agent-context update script.
