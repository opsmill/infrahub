# Implementation report: running user-defined checks from the UI (IFC-3779)

**Status: INCOMPLETE.** Three end-to-end tests have no passing run at HEAD; they are left to the pull request's CI (§3, §4).

- Spec directory: `dev/specs/ifc-3779-check-definition-run-ui`
- Branch: `ple-check-definition-run-ifc-3779`, stacked on `feat-selective-user-checks-default-branch-ifc-3754` (#12068) at `1464e8db58`
- Base commit (the spec commit, after the rebase): `37f049dbc7`
- Head commit: `97ac205332`
- The branch was rebased once during the run, after chunk 7, onto the new base commit `1464e8db58`. The SHAs below are the SHAs after that rebase.

## 1. Outcome

| | Count |
|---|---|
| Tasks in this run (T001–T022, T025) | 23 |
| Done | 21 |
| Partial | 2 (T020, T022) |
| Blocked | 0 |
| Left to the conductor: T023 (development stack), T024 (user docs), T026 (verification) | 3 |

## 2. Chunk ledger

| Chunk | Tasks | Outcome | Commits | Flagged upward |
|---|---|---|---|---|
| 1. Setup and the menu item tooltip | T001–T003 | 3 done | `4deb90b7f6` (T001, T002), T003 | `pnpm test -- <folders>` runs the whole suite, so the brief was changed to `pnpm test <folders>`. The tooltip text is in a `hidden` description, so it does not join the item's accessible name. |
| 2. Refactor into `entities/groups/` | T004–T007 | 4 done | one commit each | Behavior of the generator definition page is unchanged, as the T001 test shows. |
| 3. US1, the check definition page | T008–T011 | 4 done | one commit each | The page showed the generic "You don't have permission to create this object." message. Fixed in the review pass (§5). |
| 4. US2, a node's page | T012–T014 | 3 done | one commit each | The GraphQL cache missed the chunk 3 mutation, so it was regenerated. A shared `RunForNodeStartedAlert` was added. |
| 5. US3, the CI Pipeline tab | T015–T017 | 3 done | one commit each | The subagent wrote the label and description texts. The System checks description needs a look from the user. |
| 6. US4, task names | T018 | 1 done | one commit | |
| 7. Fixture and end-to-end tests | T019–T022 | T019 and T021 done; T020 and T022 partial | `378a9ce302`, `607f3d9fae`, `2e2ea6a3d6`, `89b3d55e09` (SHAs before the rebase) | The host ran out of memory while running the tests (§3). |
| 8. Changelog | T025 | 1 done | `5be47e4fc1` | Some fragments differ from the task's list (§6). |

## 3. Tasks not completed

- **T020** (not ticked): `tests/e2e/proposed-changes/test_proposed_changes_checks.py::TestProposedChangesChecks::test_should_display_checks_on_a_proposed_change` timed out:
  `AssertionError: Timed out after 180s waiting for the user validators on the proposed change pc-checks to complete`.
  Selecting the user checks alone took 95 s on this host. Swap use was 34–37 GB out of about 37 GB, because three other Infrahub stacks and a Supabase stack were running. The fixture that T020 adds passed inside the T021 and T022 runs.
- **T022** (not ticked): `tests/e2e/objects/test_object_details_generators.py::TestObjectDetailsGenerators::test_member_item_tooltip_names_its_scope` failed once because no tooltip appeared. A script against the same stack then showed the tooltip on 4 of 4 hovers. Every rerun then failed during setup with `Page.goto: Timeout 30000ms exceeded` on `/login`.
- **T021, after the review fix:** `test_run_disabled_for_read_only_account` passed at 12:56:38Z. Commit `f4a940b685` then changed the disabled-reason text it asserts, and the test has not been run again since.
- **Three reruns of these three tests, after the user stopped another stack:** each one failed while loading the session's data, before any of the three tests ran. The image was rebuilt from `97ac205332`. Logs: `e2e-rerun.log`, `e2e-rerun-2.log` and `e2e-rerun-3.log` in the session scratchpad.
  1. The base schema load timed out after the SDK's default 60 s, while the database used more than 200% CPU.
  2. With `INFRAHUB_TIMEOUT=600`, `tests/e2e/data/ipam_pools.py::data_ipam_pools` failed: creating `2001:db8::c:26/128` returned `50N42: Unexpected error`, and the server logged `neo4j.exceptions.TransactionError: Transaction failed`.
  3. The base schema load got `502 Bad Gateway` from the load balancer.
- These three tests are left to the end-to-end job of the pull request. All four modules carry `pytestmark = pytest.mark.shard_branches_repo`, so the `shard_branches_repo` job of `.github/workflows/ci.yml` runs them.

## 4. Local-pass evidence

**Unit and component tests.** The tests were run again at HEAD `97ac205332`, and every file listed below passed.

- Command: `cd frontend/app && pnpm test entities/groups entities/generators entities/checks entities/diff entities/tasks entities/nodes entities/permission shared/components/aria`
- Passed at: 2026-12-17T13:39:17Z
- Environment: Vitest 5.1.1 in browser mode, Playwright Chromium, node v24.14.1, darwin-arm64
- Pass lines: `Test Files  155 passed (155)` and `Tests  1044 passed (1044)`

| Test file | Type |
|---|---|
| `entities/checks/api/run-check-definition-from-api.test.ts` | unit |
| `entities/checks/domain/rules/can-run-check-definitions.test.ts` | unit |
| `entities/checks/domain/use-cases/run-check-definition.test.ts` | unit |
| `entities/checks/ui/check-definition-run-button.test.tsx` | component |
| `entities/checks/ui/node-checks-menu-section.test.tsx` | component |
| `entities/diff/domain/rules/check.test.ts` | unit |
| `entities/diff/ui/checks/checks-text.test.ts` | unit |
| `entities/diff/ui/checks/checks.test.tsx` | component |
| `entities/generators/ui/generator-definition-run-button.test.tsx` | component |
| `entities/generators/ui/node-generators-menu-section.test.tsx` | component |
| `entities/groups/api/get-definitions-targeting-node-from-api.test.ts` | unit |
| `entities/groups/api/get-target-group-kind-counts-from-api.test.ts` | unit |
| `entities/groups/domain/rules/select-definitions-targeting-node.test.ts` | unit |
| `entities/groups/domain/use-cases/get-definitions-targeting-node.test.ts` | unit |
| `entities/groups/ui/target-group-run-button.test.tsx` | component |
| `entities/nodes/object/ui/object-details/action-buttons/details-buttons.test.tsx` | component |
| `entities/permission/domain/rules/get-permission.test.ts` | unit |
| `entities/tasks/domain/rules/get-workflow-label.test.ts` | unit |
| `shared/components/aria/menu-item-tooltip.test.tsx` | component |

**End-to-end tests.** These ran against a stack that was already running.

- Command: `tail -f /dev/null | INFRAHUB_ADDRESS=http://localhost:55038 uv run pytest -c tests/e2e/pytest.ini <node> -s --pdb`
- Environment: compose project `infrahub-test-f963b312`, image `e2e-ifc-3779` built from the worktree, Chromium 148.0.7778.96, Neo4j capped at a 2 GB heap and a 1 GB page cache.
- On macOS, `sleep infinity` does not exist, so `tail -f /dev/null` keeps pdb's input open instead.

| Test id | Passed at (ISO 8601) | Verbatim pass line |
|---|---|---|
| `tests/e2e/objects/test_check_definition_run.py::TestCheckDefinitionRun::test_run_for_all_targets[chromium]` | 2026-12-17T12:48:29Z | `PASSED` |
| `…::test_run_for_selected_targets[chromium]` | 2026-12-17T12:51:46Z | `PASSED` |
| `…::test_run_global_check_without_options[chromium]` | 2026-12-17T12:54:28Z | `PASSED` |
| `…::test_run_disabled_for_read_only_account[chromium]` | deferred — local E2E could not load data (§3); CI shard `shard_branches_repo`. Its assertion changed in `f4a940b685` after the 12:56:38Z pass | (`1 passed in 29.87s` before the change) |
| `tests/e2e/objects/test_object_details_checks.py::TestObjectDetailsChecks` (4 tests) | 2026-12-17T13:00:22Z | `4 passed in 192.83s (0:03:12)` |
| `tests/e2e/objects/test_object_details_generators.py::TestObjectDetailsGenerators::test_member_item_tooltip_names_its_scope[chromium]` | deferred — local E2E could not load data (§3); CI shard `shard_branches_repo` | |
| `tests/e2e/proposed-changes/test_proposed_changes_checks.py::TestProposedChangesChecks::test_should_display_checks_on_a_proposed_change[chromium]` | deferred — local E2E could not load data (§3); CI shard `shard_branches_repo` | |

## 5. Review findings

Review mode: command (/code-review)

The review covered `37f049dbc7..HEAD` before the fixes below, and followed `REVIEW.md`.

| Severity | File | Finding | Outcome |
|---|---|---|---|
| low | `entities/checks/domain/rules/can-run-check-definitions.ts` | A refused run showed "You don't have permission to create this object.", and the default-branch text also said "this object". | Fixed in `f4a940b685`. The texts are now "You need permission to create and update Check Instance objects to run checks", "Switch to the default branch to run checks" and "Switch to a branch other than the default branch to run checks". A denial now carries the stored decision as an optional `reason`, so the rule can tell the three cases apart. |
| low | `docs/docs/proposed-changes/overview.mdx`, `docs/docs/artifacts/overview.mdx` | Both pages still say "Run all"; the tab now names what each action runs. | Deferred to T024. |
| low | `entities/checks/ui/check-definition-run-button.tsx` | The started notification and the disabled button copied the generator's code. | Fixed in `97ac205332`. The shared parts are `groups/ui/definition-run-started-alert.tsx` and `groups/ui/disabled-run-button.tsx`, used by both buttons and also by `generator-run-button.tsx`. |

## 6. Autonomous decisions

- **Changelog (T025):** the subagent followed the changelog skill over the task's list.
  - It wrote two new fragments, `+check-definition-run-ui.added.md` and `+run-for-object-tooltip.changed.md`; the second covers only the Generators items, which v1.12 already ships.
  - It edited the base branch's `+ci-pipeline-retry.added.md` so that it names the new labels, because no release tag contains the CI Pipeline tab.
  - It wrote no fragment for the fix that stops user-defined and system checks from waiting for each other, or for the task names, because users of a release would see no change.
- **Permission model:** a denial now carries an optional `reason`, a shared type in `entities/permission`. Other callers do not read it.
- **The ALLOW_OTHER text:** the review fix added a text for this case, although the review did not flag it, because the old text had the same "this object" problem.
- **Three end-to-end tests left to CI:** after three local attempts failed while loading data, the three tests without a pass are left to the `shard_branches_repo` job of the pull request. The user should confirm this.
- **End-to-end runs against a stack that was already running:** after the data load passed on a fresh stack, T021 and T022 ran against that stack with `INFRAHUB_ADDRESS`. This is the mode `tests/e2e/README.md` documents.

## 7. Next steps

1. Confirm that the three deferred end-to-end tests pass in the pull request's `shard_branches_repo` job, then tick T020 and T022.
2. T023: follow the notification's link on a development stack.
3. T026: run the verification.
4. The user reviews the CI Pipeline texts, especially the System checks description.
