# Implementation report: selective user checks (IFC-3720)

- Feature: selective user checks. The backend work belongs to IFC-3754 and the SDK work to IHS-327.
- Spec directory: `/home/ubuntu/emdash/worktrees/infrahub-9a2bed99/feat-selective-user-checks-ifc-3720/dev/specs/ifc-3720-selective-user-checks`
- Status: DONE. Every test that the run added or changed has local-pass evidence. The review ran in plugin mode.
- Base commit: `9075d080`, the commit that moves `python_sdk` to the tip of `origin/infrahub-develop`. The spec branch head before setup was `070353d064`.
- Head of `feat-selective-user-checks-ifc-3754` before the first report commit: `d667cd4311c196e06ffa9409096acef99f1a3477`. Before the report update for the follow-up fixes: `8f91b667c1`.
- Head of `feat-check-instance-subscriber-ihs-327` (in `python_sdk/`): `14d1efc6d47f0747d6a6674e7bb1ef141b249b2a`. The `python_sdk` pointer in the main repository points at this commit.
- Wall-clock time: from about 14:00Z to 21:40Z on 2026-12-14.
- Nothing is pushed and no pull request is open. Neither branch has an upstream.

Setup:

- `feat-selective-user-checks-ifc-3754` was created from `origin/feat-selective-user-checks-ifc-3720`.
- The merge of `origin/develop` (at `728d8d2fc6`) changed nothing, because the branch already contained it.
- `feat-check-instance-subscriber-ihs-327` was created from `origin/infrahub-develop` at `6aa0b962`. The old pointer, `80d5153d`, was 8 commits behind it, so the pointer move was committed as `9075d080`.

## Chunk ledger

| Chunk | Tasks | Outcome | Commits | Flags |
| --- | --- | --- | --- | --- |
| Phase 1 extras | T002, T003 | 2 done | `0c02b090c9` | Unit baseline: 8639 passed, with 6 errors in `tests/unit/helpers/test_prefect_diagnostics.py` that were already there. PR #11868 is not merged. |
| 1: Phase 2, SDK | T004 to T008 | 4 done, T008 local part only | SDK `beedc566`; main `84807d0da1` | 19 Vale errors in generated `sdk_ref` docs that the chunk did not touch. |
| 2: Phase 3, retry split | T009 to T014 | 6 done | `0d07d7345e` | The chunk dropped an assertion on the per-repository conflict log line, because the test does not capture the task logger. |
| 3: Phase 4a | T015, T016, T018 to T020 | 5 done | `7efd3e9399` | Differences from the spec: disagreements 1 to 4. |
| 4: Phase 4b | T017, T021 to T023 | 4 done | `f79814c5d5`, `3bedfdd2e6` | Differences from the spec: disagreements 5 and 6. The orchestrator left T024 for itself. |
| 5: Phase 5a, schema | T025, T031 to T036 | 7 done | `9e83f86526`, `b59012952a`, `f5a80f0227`; SDK `14d1efc6` | No migration is needed: every new field is optional and the graph version stays 85. `python_sdk/infrahub_sdk/schema/generated/` does not exist on the SDK branch. |
| 6: Phase 5b | T030, T037, T038 | 3 done | `88ca4b2b64` | The discriminator is named `definition_type`. |
| 7: Phase 5c | T026, T027, T039, T040 | 4 done | `29297fd0d4`, `e5e649f298` | `29297fd0d4` does not import on its own; the next commit fixes it. |
| 8: Phase 5d | T028, T041 to T044 | 5 done | `da60f9184f`, `195ee3508e` | None. |
| 9: Phase 5e | T029, T045 to T047 | 4 done | `ccd7e613aa`, `efb11377d4` | Disagreement 7. |
| 10: Phase 6, mutation | T048 to T052 | 5 done | `ea779da3ae`, `7b2a92c8c6` | Disagreement 8. The tests do not exercise the `edit_default_branch` permission, because the test client bypasses that checker. |
| 11: Phase 7a | T053, T054, T056, T057 | 4 done | `7b1c99b63e`, `43460b4016` | The tests pin no literal fingerprint hashes, as in the generator tests. |
| 12: Phase 7b | T055, T058 to T060 | 4 done | `1a9cd53dd4` | The import submits the runs before the early return of a re-clone. Otherwise the first fingerprint of a definition would never start a run. |
| 13: Phase 8a | T063, T067 to T070 | 5 done | `1a850a281b` | Left a temporary gap that chunk 15 closed. |
| 14: Phase 8b | T062, T065, T071, T072, part of T064 | 4 done, T064 partial | `a4b4e73ee0`, `7b06f4b9b2` | Chunk 15 finished T064. |
| 15: Phase 8c | T061, T064, T066, T073 to T076 | 7 done | `182cce195b`, `b0b7ab2c80`, `ecc5ff2fb8` | An integration test logs `'deleted' is not a valid DiffAction` and falls back to a full regeneration. The test passes; whether this happens on develop too was not checked. |
| 16: Phase 9a | T082 to T084 | 3 done | `3264979053`, `4552041577` | `3264979053` does not import on its own. |
| 17: Phase 9b | T079, T080, T085, T086, part of T087 | 4 done, T087 partial | `69f6760c65`, `c166b3ebac` | Disagreements 9 to 12. |
| 18: Phase 9c | T077, T087 to T089 | 4 done | `cc8ca8106d`, `f542d0f58d` | `fetch_check_definition_targets` was removed because nothing used it. The functional tests simulate commits and watched files instead of making real commits. |
| 19: Phase 9d | T078, T081 | 2 done | `9767463a49` | Disagreements 13 and 14. |
| 19b: test fix | none | done | `578a8d5cac` | Three tests assumed that an import on `main` starts no check run. |
| 20: Phase 9e | T090 to T092 | 3 done | `e4609a4526`, `3b63607001`, `11e26981f6` | The rerun test was renamed; `tasks.md` keeps its old name. |
| 21: Phase 10 | T093, T094 | 2 done | `48a331c6be`, `042e0388f9` | The SDK protocols were already current. |
| 22: Phase 11a, docs | T095, T096 | 2 done | `fa7fc30548` | The docs skill's review gates and its Notion docs queue were skipped. Its working files were moved out of the repository. |
| 23: Phase 11b | T097 to T100 | 4 done | `94f7d85787` | The release notes text is below. |
| 24: Phase 12 | T101 | done | `c25c880508` | The full unit run matches the baseline. |
| 25: Phase 12 | T102 | done | `3535351811`, `55918f78a9` | The E2E data loader now retries on `Transaction.Outdated`. The cleanup now deletes a repository validator that is created late. |
| Review fixes | none | 5 fixes | `6b45288cd5`, `16d6f77cd1`, `f844e8d523`, `9279b00f83`, `d667cd4311` | See "Review findings". |

## Tasks not completed

T001 is ticked. Setup step 1 did its work:

- The merge of `origin/develop` changed nothing, because the branch already contained develop at `728d8d2fc6`.
- `python_sdk` is on `origin/infrahub-develop`.
- `_wait_for_check_run` (`proposed_change/tasks.py:1055`) and `ArtifactRunPlanner` (`proposed_change/artifact_retry.py:51`) are present on the base commit.

On 2026-12-15, `origin/develop` was at `8df424268f`, 35 commits ahead of this branch. Merge it again before T105.

Deferred by the owner. These are unticked and not blocked:

- T103: manual quickstart scenarios on a development stack.
- T104: the owner runs `/pre-ci`.
- T105 and T106: pushing, opening pull requests, reviewing them and the merge order.

Local part only, as the owner asked:

- T008: the SDK lint and unit tests pass and the SDK changes are committed in `beedc566` and `14d1efc6`. Nothing is pushed.
- T031 is ticked: the pointer moves to the local head, `14d1efc6`.
- T097 is ticked: the fragment `changelog/+selective-user-checks-upgrade.changed.md` exists and the release notes text is below. No release notes page was created.

Not done, because the task makes an outward-facing change:

- T024: open a Jira follow-up ticket. Proposed ticket text: "Move the proposed change generator selection (`proposed_change/tasks.py::run_generators` and `request_generator_definition_check`) onto the shared `DefinitionChangeSelector` and `MemberSelector` in `infrahub/core/regeneration/`, which selective user checks now use. Generators in a proposed change would then select definitions and members by the same rules as user checks and merges. Not decided: whether generators keep their current run reasons in the task log."

Out of scope:

- T107 to T114 (Phase 13, the frontend).

## Local-pass evidence

The environment for every backend run was testcontainers Neo4j, Redis and Prefect, with commands run from `backend/` and `INFRAHUB_USE_TEST_CONTAINERS=true`. "n/a" means a unit test with no services. Parametrized cases are listed in one row per test function.

| Test id | Type | Run command | Passed at (UTC) | Environment | Verbatim pass line |
| --- | --- | --- | --- | --- | --- |
| `python_sdk/tests/unit/sdk/checks/test_checks.py::test_collect_data_query_parameters[check_instance_set_registers_subscriber, check_instance_unset_keeps_request_unchanged]`, `::test_collect_data_registers_subscriber_for_check_with_fixed_init` | unit | `cd python_sdk && uv run pytest tests/unit/sdk/checks/test_checks.py -v` | 2026-12-14T14:21:36 | n/a | `PASSED` (3 lines) |
| `tests/component/proposed_change/test_repository_checks_retry_split.py::TestRepositoryChecksRetrySplit` (7: `test_pipeline_retry_runs_only_its_own_checks[repository, user]`, `test_full_run_through_generators_runs_internal_and_user_checks`, `test_user_retry_with_merge_conflicts_starts_nothing`, `test_other_retries_with_merge_conflicts_run_internal_checks[repository, all, artifact]`) | component | `uv run pytest tests/component/proposed_change/test_repository_checks_retry_split.py -q -p no:randomly -rA` | 2026-12-14T17:58:43 (after the T009 change) | testcontainers | `7 passed` |
| `tests/integration/message_bus/operations/request/test_proposed_change.py::TestProposedChange::test_run_generators_validate_requested_jobs` | integration | same command plus this file | 2026-12-14T14:38:17 | testcontainers | `PASSED` |
| `tests/unit/core/regeneration/test_members.py::test_member_run_reason[17 ids]`, `test_definition_selection.py::test_definition_change_selector[10 ids]` | unit | `uv run pytest backend/tests/unit/core/regeneration/test_members.py backend/tests/unit/core/regeneration/test_definition_selection.py -rA -p no:randomly` | 2026-12-14T14:48:05 | n/a | `62 passed`; lines in `chunk4a-unit-evidence.txt` |
| `tests/unit/core/regeneration/test_member_selection.py::test_select_decides_each_member[6 ids]` | unit | `uv run pytest tests/unit/core/regeneration/test_member_selection.py -rA -q -p no:randomly` | 2026-12-14T14:56:31 | n/a | `PASSED` (6 lines) |
| `tests/component/core/diff/merge/test_check_instance_merge.py::test_check_instances_are_not_merged_and_do_not_conflict`, `::test_check_definition_fingerprint_does_not_conflict_while_dependencies_do` | component | `uv run pytest tests/component/core/diff/merge/test_check_instance_merge.py -rA` | 2026-12-14T15:03:19 | testcontainers | `PASSED` (2 lines) |
| `tests/unit/core/node/test_delete_validator.py::test_repository_cascade_reaches_exactly_expected_kinds[read-only-repository, read-write-repository]` (changed) | unit | `uv run pytest tests/unit/core/node/test_delete_validator.py -rA` | 2026-12-14T15:06:13 | n/a | `PASSED` (2 lines) |
| `tests/component/checks/test_branch_not_rebased.py` (3 tests), `tests/unit/checks/test_models.py` (4 cases) | component, unit | `uv run pytest tests/component/checks/test_branch_not_rebased.py tests/unit/checks -rA -q` | 2026-12-14T15:13:28 | testcontainers | `PASSED` (7 lines) |
| `tests/component/checks/test_check_instance_lock.py::TestCheckInstanceLock::test_concurrent_writes_create_one_instance_per_member`; `test_check_instance_store.py::TestCheckInstanceStore` (7 tests); `test_check_members.py::TestCheckMemberLoader::test_loads_the_members_of_several_groups_and_the_parameter_values`; `tests/unit/checks/test_instances.py` (5 tests) | component, unit | `uv run pytest tests/component/checks/ tests/unit/checks/ -rA -q` | 2026-12-14T15:28:09 | testcontainers | `PASSED` (14 lines) |
| `tests/component/git/test_user_check_result_lookup.py::TestUserCheckResultLookup::test_lookup[8 ids]` | component | `uv run pytest tests/component/git/test_user_check_result_lookup.py -rA` | 2026-12-14T15:35:29 | testcontainers | `PASSED` (8 lines) |
| `tests/component/git/test_git_repository.py::test_execute_python_check_registers_the_check_instance_as_subscriber` | component | `uv run pytest tests/component/git/test_git_repository.py -k execute_python_check -rA` | 2026-12-14T15:34:23 | testcontainers | `PASSED` |
| `tests/unit/git/test_git_repository_query.py::TestStoredUserCheckQuery` (6 cases) | unit | `uv run pytest tests/unit/git/test_git_repository_query.py -rA` | 2026-12-14T15:35:34 | n/a | `PASSED` (6 lines) |
| `tests/functional/checks/test_check_definition_run.py::TestCheckDefinitionRun` (8 tests, 3 changed in `578a8d5cac`) | functional | `uv run pytest tests/functional/checks/test_check_definition_run.py -rA` | 2026-12-14T19:06:56 | testcontainers | `8 passed` |
| `tests/component/graphql/test_mutation_check_definition_run.py` (8 tests) | component | `uv run pytest tests/component/graphql/test_mutation_check_definition_run.py tests/component/checks -rA -q -n 4 --dist loadscope` | 2026-12-14T16:05:54 | testcontainers | `PASSED` (8 lines) |
| `tests/functional/checks/test_mutation_check_definition_run.py::TestMutationCheckDefinitionRun::test_run_waits_for_every_member`, `::test_run_without_waiting_returns_a_task` | functional | `uv run pytest tests/functional/checks/test_mutation_check_definition_run.py -rA -q` | 2026-12-14T16:08:14 | testcontainers | `PASSED` (2 lines) |
| `tests/unit/git/fingerprint/test_composer_check_definition.py`, `test_composition_completeness.py[check_definition]`, `tests/unit/git/closure_builder/test_python_closure.py` (2 tests), `tests/unit/checks/test_branch_schema.py` (3 tests) | unit | `uv run pytest <these files> -rA -q -p no:randomly` | 2026-12-14T16:15:11 | n/a | `PASSED`; lines in `chunk-t053-evidence.txt` |
| `tests/integration/git/test_fingerprint_check_definition.py::TestFingerprintCheckDefinition` (16 cases; changed in `6b45288cd5`) | integration | `uv run pytest tests/integration/git/test_fingerprint_check_definition.py tests/integration/proposed_change/test_proposed_change_conflict.py -rA -q` | 2026-12-14T21:34:30 | testcontainers | `21 passed` |
| `tests/unit/core/merge/selective_regen/` (orchestrator, fallbacks, gate, base and generator selector tests) and `tests/unit/core/regeneration/test_members.py::test_map_subscribers_by_member_records_whether_each_subscriber_belongs_to_a_group` | unit | `uv run pytest <these files> -rA -q` | 2026-12-14T16:52:39 | n/a | `78 passed` |
| `tests/unit/core/merge/selective_regen/definition_selector/test_check_selector.py` (13 cases), `tests/unit/core/merge/test_regeneration_dispatcher.py`, `test_regeneration_release.py` | unit | `uv run pytest <these files> -q -rA` | 2026-12-14T17:15:52 | n/a | `58 passed` |
| `tests/component/message_bus/operations/event/test_branch.py::test_merged` (changed); `tests/component/core/merge/test_held_regeneration.py` (changed counts) | component | `uv run pytest <file> -rA` | about 2026-12-14T17:15 | testcontainers | `PASSED`; `9 passed` |
| `tests/integration/git/test_git_live_remote.py::TestRepositoryRemoteOperations::test_conflict_then_abandon` | integration | `uv run pytest tests/integration/git/test_git_live_remote.py -rA` | about 2026-12-14T17:14 | testcontainers | `48 passed` |
| `tests/unit/git/writeback/` (`test_models.py`, `test_store.py`, `test_abandoner.py`), `tests/unit/core/merge/test_regeneration_barrier.py` and the release and dispatcher tests | unit | `uv run pytest <these files> -rA -q` | 2026-12-14T17:31:36 | n/a | `PASSED` (lines in the chunk 15 ledger) |
| `tests/component/proposed_change/test_merge_selective_checks.py::TestMergeSelectiveCheckSelection` (2 tests) | component | `uv run pytest tests/component/proposed_change/test_merge_selective_regen.py tests/component/proposed_change/test_merge_selective_checks.py -rA` | 2026-12-14T21:30:47 (rerun after the fixes) | testcontainers | `22 passed` (with the fix suite) |
| `tests/integration/proposed_change/test_merge_selective_regen.py::TestGeneratorOutputSelection::test_generator_output_runs_only_the_artifacts_and_checks_of_the_members_it_wrote` | integration | `uv run pytest tests/integration/proposed_change/test_merge_selective_regen.py -rA` | 2026-12-14T17:31:07 | testcontainers | `PASSED` |
| `tests/unit/core/regeneration/test_definitions.py` (6 cases), `tests/unit/proposed_change/test_models.py` (3 cases), `tests/unit/core/validators/test_wait_for_check_run.py` (2 tests, moved) | unit | `uv run pytest <these files> -rA` | 2026-12-14T17:38:59 | n/a | `PASSED` (11 lines) |
| `tests/unit/proposed_change/test_user_checks.py` (26 cases) | unit | `uv run pytest tests/unit/proposed_change/ tests/unit/checks/ tests/unit/git/ -q -n 4` | 2026-12-14T21:27:02 | n/a | `1096 passed` |
| `tests/component/checks/test_branch_not_rebased.py::TestProposedChangeOnBranchNotRebased::test_every_member_of_every_definition_runs_without_check_instances`; `tests/component/proposed_change/test_user_check_validation_lock.py::TestUserCheckValidationLock::test_cancelled_run_holds_the_lock_until_its_member_checks_stop` | component | `uv run pytest tests/component/checks/ tests/component/proposed_change/test_user_check_validation_lock.py ... -rA -n 4 --dist loadscope` | 2026-12-14T21:30:47 | testcontainers | `22 passed` |
| `tests/functional/checks/test_selective_user_checks.py::TestSelectiveUserChecks` (13 cases) | functional | `uv run pytest tests/functional/checks/ -rA -q` (serial) | 2026-12-14T21:36:56 | testcontainers | `31 passed` |
| `tests/functional/checks/test_user_check_cleanup.py::TestUserCheckCleanup` (7 tests) | functional | same | 2026-12-14T21:36:56 | testcontainers | `31 passed` |
| `tests/integration/proposed_change/test_proposed_change_conflict.py::TestProposedChangePipelineConflict::test_happy_pipeline`, `::test_rerun_user_checks_runs_the_added_member_and_deletes_the_result_of_a_member_not_selected` | integration | `uv run pytest tests/integration/proposed_change/test_proposed_change_conflict.py -rA` | 2026-12-14T21:34:30 | testcontainers | `21 passed` (with the fingerprint suite) |
| `tests/integration_docker/test_telemetry_usage_counts.py::TestTelemetryUsageCounts` (4 tests changed) | integration (docker) | `uv run pytest backend/tests/integration_docker/test_telemetry_usage_counts.py -rA` | 2026-12-14T19:39:22 | image `infrahub:local` built from the branch | `6 passed` |
| `tests/component/checks/test_check_definition_runner.py::TestCheckDefinitionRunner::test_member_runs_use_the_commit_of_the_request_over_the_repository_commit[commit_of_the_request, commit_of_the_repository]`, `::test_a_target_group_deleted_during_the_run_raises_and_deletes_no_check_instance` (review fixes) | component | `uv run pytest tests/component/checks/ tests/component/proposed_change/test_user_check_validation_lock.py tests/component/proposed_change/test_merge_selective_checks.py tests/component/proposed_change/test_user_check_definition_failures.py -rA -q -n 4 --dist loadscope` | 2026-12-14T21:30:47 | testcontainers | `PASSED` (3 lines) |
| `tests/component/proposed_change/test_user_check_definition_failures.py::TestUserCheckDefinitionFailures` (3 tests, review fixes) | component | same | 2026-12-14T21:30:47 | testcontainers | `PASSED` (3 lines) |
| `tests/functional/checks/test_check_definition_run.py::TestCheckDefinitionRun::test_check_that_cannot_run_stores_its_failure_and_raises` (review fix) | functional | `uv run pytest tests/functional/checks/ -rA -q` | 2026-12-14T21:36:56 | testcontainers | `PASSED` |
| `tests/e2e/proposed-changes/test_proposed_changes_checks.py::TestProposedChangesChecks::test_should_display_checks_on_a_proposed_change[chromium]`, `::test_should_delete_proposed_changes[chromium]`; `test_artifact_check_ordering.py::test_failed_checks_come_first_across_independent_definition_pages[chromium]` (cleanup changed) | e2e | `sleep infinity \| INFRAHUB_TESTING_IMAGE_VER=local INFRAHUB_TESTING_DOCKER_PULL=false uv run pytest -c tests/e2e/pytest.ini tests/e2e/proposed-changes -s --pdb` | 2026-12-14T20:45:04 | image `infrahub:local`, testcontainers, Chromium | `15 passed, 2 skipped` (both skips were already marked) |

Each test added by the review fixes failed before its fix. The logs are `fix1-before.log`, `fix2-before.log`, `fix3-before.log`, `fix4-before.log` and `fix6-before.log` in the session scratchpad.

Regression runs, all from T101 at about 2026-12-14T20:20Z:

- Full unit suite: 8791 passed, 10 xfailed and 6 errors. The baseline has the same 6 errors.
- Component: 597 passed and 3 xfailed, all xfail marks that were already there.
- Functional: 30 passed.
- Changed integration modules: 78 passed.
- Docker integration: 6 passed.

## Review findings

Review mode: plugin (pr-review-toolkit)

Five agents reviewed `9075d080..55918f78a9`: code-reviewer, pr-test-analyzer, silent-failure-hunter, type-design-analyzer and comment-analyzer. code-simplifier then ran alone on a clean tree. Its four edits were turned into low findings and discarded with `git restore .`.

### High-severity findings, fixed

| Severity | File | Summary | Fix |
| --- | --- | --- | --- |
| high | `backend/infrahub/git/integrator.py` | An import submitted its check runs before the new commit was stored, so a run could execute the previous commit. | Fixed in `6b45288cd5`: `RequestCheckDefinitionRun.commit` carries the imported commit. |
| high | `backend/infrahub/git/tasks.py` (`run_user_check`) | A check that could not run kept its previous SUCCESS. Affected errors: timeout, repository error, missing file. | Fixed in `d667cd4311`: the task stores failure and critical, then raises the error again. |
| high | `backend/infrahub/proposed_change/user_checks.py` (`validate`) | A failure after `start()` left the validator queued. | Fixed in `f844e8d523`: the validator is completed as failed. |
| high | `backend/infrahub/checks/runner.py`, `user_checks.py` | A missing target group was read as "no members", which deleted every check instance, or the validator and its results. | Fixed in `9279b00f83`: `TargetGroupNotFoundError` is raised before anything is deleted. |
| medium, fixed with the high ones | `backend/infrahub/proposed_change/user_checks.py` (`_load_repository`) | A repository without a commit gave the commit `""`. | Fixed in `16d6f77cd1`: shared `load_repository_at_commit`, which raises `RepositoryWithoutCommitError`. |
| low, not real | `backend/infrahub/checks/instances.py:238` | The `node.object.id` of an instance might be None. | No change: the SDK always requests the peer ID. A comment in `members.py:58` that claims otherwise has nothing to support it. |

### Medium findings, deferred

| File | Summary |
| --- | --- |
| `backend/infrahub/proposed_change/user_checks.py`, `proposed_change/tasks.py` | The lock does not order pipeline runs, so the request of an older pipeline can delete a validator or results that a newer pipeline wrote. |
| `backend/infrahub/proposed_change/user_checks.py` | On a branch that is not rebased, results of members that left the group, or of deleted definitions, are never deleted. |
| `backend/infrahub/git/integrator.py` | Runs are lost, without a log line, when submitting them fails after the fingerprint is saved. |
| `backend/infrahub/checks/runner.py` | The mutation returns `ok: true` when none of the requested nodes is a member. |
| `backend/infrahub/checks/runner.py` | Member failures are logged without a traceback, and `CheckDefinitionRunError` does not chain its cause. |
| `backend/infrahub/proposed_change/tasks.py` | A USER retry on a repository with merge conflicts changes nothing that users can view. Owner decision 2 asks only for a log line. |
| `backend/infrahub/git/models.py` | The five proposed change fields of `UserCheckData` are optional separately instead of as one group. |
| `backend/infrahub/git/models.py` | The validator IDs of `CheckRepositoryImportStatus` and `CheckRepositoryMergeConflicts` became optional without need. |
| `backend/infrahub/proposed_change/user_checks.py` | The branch diff is copied into every member payload and nothing reads it. |
| `backend/infrahub/checks/models.py` | An empty `target_members` list means every member. |
| `backend/infrahub/proposed_change/user_checks.py` | Whether a branch is rebased is read back from a selection reason code. |
| `backend/infrahub/git/models.py` | `run_reason` is typed `str`, not `MemberRunReason`. |
| `backend/infrahub/core/regeneration/models.py` | `MemberDecision.runs` repeats what `reason` says. |
| `backend/infrahub/checks/runner.py`, `user_checks.py` | Member runs start all at once, with no limit. |
| `backend/infrahub/core/validators/checks_runner.py`, `dev/knowledge/backend/user-checks.md` | They claim that no old run still writes once the lock is released, which the code does not guarantee. |
| `backend/infrahub/git/tasks.py:2164` | The comment says a check instance exists only on the branch of the run, but a branch can use one it inherited. |
| `docs/docs/checks/run-check-definition.mdx` | The meaning given for `ok` is wrong when `wait_until_completion` is false. |
| `dev/knowledge/backend/user-checks.md` | The paragraph after the member-planning table is wrong for rows 1 and 4, and the actor that sets `check_instance` is wrong. |
| `backend/infrahub/proposed_change/user_checks.py:632` | The docstring says only the members' results are kept, which is untrue on a branch that is not rebased. |
| `backend/tests/component/graphql/test_mutation_check_definition_run.py` | No test grants only the create permission or only the update permission. |
| `backend/tests/functional/checks/` | Results are collected in a dict keyed by name, so a duplicate result cannot fail an assertion. |
| `backend/tests/component/proposed_change/test_repository_checks_retry_split.py` | Four retry types are not covered for merge conflicts. |
| `backend/tests/functional/checks/test_check_definition_run.py`, `test_user_check_cleanup.py` | Test methods depend on writes made by earlier methods. |

### Low findings, deferred

- **Tests:**
  - A schema branch is replaced in the registry without being restored.
  - The E2E poll stops at the first validator, and the E2E cleanup hides every exception.
  - `test_branch_schema.py` uses `httpx_mock` against the Infrahub API.
  - FR-001 (Profile changes) and the negative case of FR-005 are tested at unit level only.
  - Only one ordering of the rebase case is tested at component level.
- **Error handling:**
  - When every member is deleted between loads, the validator ends as SUCCESS.
  - A cancelled run leaves the validator IN_PROGRESS; this was already the case for artifacts.
  - `import_python_check_definitions` updates fingerprints without starting runs; no production code calls it.
- **Types:**
  - A global check is keyed by the definition ID in one place and by None in another.
  - `HeldRegeneration.format` could be `Literal[2]`. A worker on the old release raises when it reads format 2.
  - Two lookup tables of reasons cover only some reasons.
  - `UserCheckPipelinePlan` is declared frozen but its lists are changed in place.
  - The reason of a validator deletion is lost.
  - The user check payload carries two execution IDs that nothing reads.
- **Code layout and performance:**
  - The code that loads a repository was duplicated; fixed in `16d6f77cd1`.
  - The definition flow keeps its database session open while the member runs wait.
- **Comments and docs:**
  - Raises section of the runner is incomplete.
  - The knowledge page says that the flow returns the conclusion when the instance is gone; it does not return there.
  - "Every check definition" in the config description and a changelog fragment is too broad.
  - The E2E module docstring states the selection rule too broadly.
  - Unclear wording in `integrator.py:717`, `fallbacks.py`, `orchestrator.py` and `base.py:48`.
  - Docstrings describe plans as if they ran something.
  - The SDK workaround in `graphql_queries.py` is named without a version.
- **code-simplifier (discarded edits):**
  - `user_checks.py:706`: build the set of running IDs once.
  - `checks/runner.py:203`: build `set(target_members)` once.
  - `graphql/mutations/check_definition.py:94`: store the workflow service once.
  - `core/regeneration/definition_selection.py:56`: move the setup of `flags` and `reasons` next to their loop.

### Follow-up fixes and decisions after the review

The owner went through the deferred findings on 2026-12-15 and 2026-12-16. Commits on `feat-selective-user-checks-ifc-3754`:

| Commit | Change |
| --- | --- |
| `a8f8d80c2e` | When a later step of an import fails, the runs of the check definitions whose fingerprints changed are still submitted before the error is raised. Before, a later import of the same commit found the fingerprints unchanged and never ran them. |
| `09c8dca95a` | A member check that cannot run is logged with its traceback, and `CheckDefinitionRunError` chains the first failure. |
| `483a15ce93` | `UserCheckData` drops the five fields that nothing read, including the branch diff copied into every member payload. The proposed change ID and validator ID are one optional `UserCheckValidation`, and `run_reason` is typed `MemberRunReason`. The validator IDs of `CheckRepositoryImportStatus` and `CheckRepositoryMergeConflicts` are required again. |
| `4c78c93af0` | Tests: a run with only the create or only the update permission is refused; the functional result helpers fail on two results with the same name; the helper that removes the check instance kind from a branch schema restores the schema on exit. |
| `e2ebc794c8` | Tests: the data, generator, schema and test retries on a repository with merge conflicts. |
| `85acdac089` | Docs, comments and docstrings that were wrong or too broad, listed in the commit message. The E2E test waits for every user validator to complete and no longer hides errors from its branch deletion. The pipeline plan and the result reconciliation, both frozen, are built once instead of being changed after creation. The four code-simplifier edits are applied. |
| `8f91b667c1` | The spec documents describe the implementation, for the disagreements below. |

Tests run for these commits, from `backend/`:

- unit tests of proposed_change, checks, core/regeneration, core/merge/selective_regen and git: 1415 passed;
- component modules `test_mutation_check_definition_run.py`, `test_branch_not_rebased.py` and `test_repository_checks_retry_split.py`: 25 passed;
- functional modules `test_selective_user_checks.py` and `test_user_check_cleanup.py`: 20 passed;
- `uv run invoke docs.lint` passes; ruff and mypy pass on the changed files.

The E2E test was changed but not run again.

Findings dropped because they match how generators and artifact definitions already behave, or a case that is not supported:

- the mutation returns `ok: true` when none of the requested nodes is a member;
- member runs start all at once, with no limit;
- an empty `target_members` list means every member;
- the validator ends as SUCCESS when every member is deleted between loads;
- workers on two releases at once during an upgrade (this also covers `HeldRegeneration.format`).

Kept outside this epic, as core work:

- the upgrade should mark branches `NEED_UPGRADE_REBASE` when the core schema changes, and the proposed change pipeline should stop early on such a branch; the fallback for branches that are not rebased can be removed then;
- pipeline runs are not ordered under the lock, so the request of an older pipeline can delete a validator or results that a newer one wrote.

Not changed, by decision or because the fix was larger than expected:

- A global check is keyed by the definition ID in its member decision and by `None` in the check instance store. Using one key would change `MemberDecision.member_id`, which `core/regeneration/member_selection.py` shares. Both reads of a global instance test `group_id is None`, so the code is consistent.
- The E2E wait makes an unexpected validator less likely to pass unnoticed; it does not rule one out, because each definition flow creates its validator when it starts.
- A USER retry on a repository with merge conflicts only logs a warning, as owner decision 2 asks.
- The functional test classes keep depending on the order of their methods, to share one costly setup.
- `MemberDecision.runs` stays a field; the lookup tables of reasons, the reason of a validator deletion, `httpx_mock` in `test_branch_schema.py`, the unit-only coverage of FR-001 and the negative case of FR-005, the single ordering of the rebase case, the cancelled run that leaves a validator IN_PROGRESS (as for artifacts), and `import_python_check_definitions` (older than this branch and called only by integration tests) are left as they are.

Follow-up: the user check definition flow keeps its database session open while the member runs wait. Releasing it needs `UserCheckDefinitionValidation.validate()` split into a planning step and a running step.

## Autonomous decisions

- **Review fixes:**
  - When the target group is missing, the fix raises an error instead of logging a warning and continuing. This matches the behavior before the change. The spec does not cover this case.
  - The fix for the crashed check catches only the error types that the run raises (timeout, repository, commit and file errors), and then raises the error again.
- **Python SDK pointer:** at setup the pointer moved to the tip of `origin/infrahub-develop` (`9075d080`), because that is where the SDK branch starts.
- **T024:** I did not create the Jira ticket, because doing so is outward-facing. The proposed text is in "Tasks not completed".
- **T102:** the E2E command needed `INFRAHUB_TESTING_IMAGE_VER=local INFRAHUB_TESTING_DOCKER_PULL=false` to test the image built from this branch. Runs 1 to 3 failed on a Neo4j `Transaction.Outdated` error in the data load and on a cleanup race; `55918f78a9` fixes both.
- **Release notes:** the wording "includes UI runs" was changed to "the mutation", because there is no UI yet.
- **Tests that depend on order:** the functional test classes share data and depend on the order of their methods, as the review notes. I left them that way.

### Disagreements between the code and the spec documents

`8f91b667c1` updates the spec documents for every item below except 13, where no spec text disagreed, and 19, which was wrong: `python_sdk/infrahub_sdk/schema/generated/` exists, `uv run invoke backend.generate` writes it and CI checks it. Two items are more precise than the list says. For 8, the permission check still runs first and the rebase check second, before the definition is read. For 12, only the pipeline reads the branch schema; the definition flow reads `BRANCH_NOT_REBASED` from the selection reasons of its request.


1. `member_run_reason` has no `member_id` parameter.
2. The `DefinitionChangeSelector` constructor takes an extra `branch` argument.
3. `RegenerationDefinition` has an added `repository_id` field.
4. A selection by modified kinds sets the MODIFIED_KINDS flag without a reason.
5. `MemberSelector.select` has no `definition` argument.
6. `MemberSelection.impacted_subscriber_ids` and `DefinitionSelection.every_member` are not in data-model.md.
7. When a check instance is deleted before the check query runs, the conclusion is FAILURE, not the check's own result.
8. The order of the mutation errors differs from `contracts/check-definition-run.graphql:27-33`: the rebase check runs first.
9. Check instances are created before results are matched; research.md:684-685 has the opposite order.
10. Members added to the target group are found from the `members` field in the diff and from the membership on each branch.
11. There is no NO_QUERY member reason. Definitions without a query run as EVERY_MEMBER with the detail "the check definition has no query". The places that say otherwise are spec.md:429, data-model.md:132 and research.md:484; T018 and T086 also disagree with each other.
12. Three related differences:
    - A branch that is not rebased is detected from the selection reason.
    - The deletion request has no reason field.
    - A proposed change never deletes check instances, against contracts/internal-interfaces.md:107-110 and research.md:350-365.
13. When a definition is deleted on a branch, creating a validator on `main` fails with NODE_NOT_FOUND. This is how the relationship already behaved.
14. A reverted change still selects the definition, because the diff still lists the node.
15. research.md:685 names `run_checks_and_update_validator` and `_wait_for_check_run`. The code has `run_checks_until_drained` and `wait_for_check_run`.
16. research.md:739-741 describes one log format, but the run flow logs `<name> on <branch>: N ran: N every member`.
17. research.md:443-445: the log of a global check uses member reasons.
18. spec.md:247-249 (FR-018) says every member runs until a merge affects the definition. The code runs every member only on the first run of each proposed change, unless the definition has no fingerprint.
19. `python_sdk/infrahub_sdk/schema/generated/`, which the task text names, does not exist.
20. `tasks.md` keeps the old name of the rerun test. Its new name is `test_rerun_user_checks_runs_the_added_member_and_deletes_the_result_of_a_member_not_selected`.

### Release notes text (T097)

After the upgrade, the first import of each repository on the default branch runs every check definition of the repository that has a query, for every member of its target group. Until that import has run, every merge into the default branch runs every member of those check definitions. A check definition without a query runs in proposed changes only.

Add a `watch` block to each check definition in `.infrahub.yml`, then import each repository again. A check definition without `watch` runs every member after each import of a new commit on the default branch.

Steps for administrators, in this order:

1. Upgrade Infrahub.
2. Let the first import of each repository finish on the default branch.
3. Rebase every open branch. A proposed change on a branch that is not rebased runs every check definition for every member, and so does a proposed change on a branch rebased before step 2, until the branch is rebased again.
4. Add a `watch` block to each check definition in `.infrahub.yml` and import the repository again, so that an import of a new commit runs only the check definitions whose definition or watched files changed.

The count of the `git-repository-run-user-check` workflow in the usage telemetry now also includes the checks that run on the default branch and through the `CoreCheckDefinitionRun` mutation.

## Suggested next steps

1. Update `feat-selective-user-checks-ifc-3720` from `origin/develop` first and push it (needs the owner's go-ahead), then merge the updated feature branch into `feat-selective-user-checks-ifc-3754`, so that the pull request does not show the develop changes. A trial merge of develop conflicts in `backend/infrahub/git/tasks.py`, `backend/tests/integration/git/fingerprint_base.py` and the generated frontend GraphQL files.
2. Run `/pre-ci` (T104). Only you can start it.
3. Run quickstart scenarios 1 to 4 and 5b to 10 by hand on a development stack (T103), and the E2E test of T102 again.
4. Open tickets for the two core issues above and the session follow-up, if wanted.
5. Open the T024 follow-up ticket with the proposed text.
6. Push the SDK branch and open its pull request, then the main pull request, in the merge order of T105 and T106.
