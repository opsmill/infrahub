# Implementation report: pull request 3, permissions

- **Feature**: owners and sources of nodes, attributes and relationships (advanced RBAC, phase P1), storage option E
- **Jira**: [IFC-3629](https://opsmill.atlassian.net/browse/IFC-3629), in the epic [IFC-3625](https://opsmill.atlassian.net/browse/IFC-3625)
- **Spec directory**: `dev/specs/infp-753-rbac-owners-option-e`
- **Branch**: `rbac-phase1-implementation-ifc3629-m9nt1`, based on pull request 2 ([#11754](https://github.com/opsmill/infrahub/pull/11754), branch `rbac-phase-1-implementation-ifc3627-enevw`, head `bafa70aa4e`)
- **Base commit**: `94ed5e38a7` (the scope decisions of 2026-12-07, on top of `bafa70aa4e`)
- **Head commit**: `5bbb3cede4`
- **Wall-clock time**: about 2 hours 16 minutes, 2026-12-07 14:27Z to 16:43Z
- **Status**: DONE. Every task of "3. Permissions" in tasks.md is ticked. The review ran with `/code-review`.

## 1. Outcome

- Each mutation calls one change check inside its transaction. In Infrahub Community, the check refuses nothing and reads nothing from the database.
- Infrahub Enterprise can replace the check with `dependency_provider.override(build_change_check, ...)`. Every call site gets the check through `get_change_check()` of `backend/infrahub/workers/dependencies.py`.
- When a check refuses, the mutation writes nothing, and the response has one `PERMISSION_DENIED` entry for each refused item, with `extensions.refusal`.
- Object permissions have `applies_to` (`all_objects`, `owned_objects`, `objects_without_owners`). The graph migration `m086` sets `all_objects` on every object permission on every branch. `GRAPH_VERSION` is 86.
- The action `hand_over` and the global permission `manage_ownership` exist. The action `any` does not include `hand_over`.
- Infrahub Community refuses to save an Enterprise value. A stored permission with an Enterprise value that allows gives no right. One that denies stays and denies.
- `node_metadata { permissions }` gives the decisions for each node and field, with one `report` call for each page.
- The setting `security.account_group_tree`, off by default, gives a member of a subgroup the roles of the groups above it. The command `infrahub db account-group-tree-report` lists the roles that accounts would gain.
- `dev/knowledge/backend/permissions.md` and `dev/knowledge/backend/mutations.md` describe the change check, its call sites, `applies_to` and the group tree.

## 2. Chunk ledger

| Chunk | Tasks | ✅ / ⚠️ / ❌ | Commits | Flagged upward |
|---|---|---|---|---|
| 1. Change check module | T098, T088, T089, T090, T091, T081, T092, T097, T082 | 9 / 0 / 0 | `67879955d9`, `af33202277`, `6c567b0873`, `172d1e6131`, `91479ece94`, `2d56998bb9` | The changelog records a change between one owner and none under `owner`, and a template copy the same way. So the collector counts an owner change only for a holder that the user sent (`sent_owner_holders`). A change of only the owners of an attribute gives an `OwnerChange` and no `ItemChange`. |
| 2. Call sites | T093, T094, T095, T096, T083, T085 | 6 / 0 / 0 | `cfc308f12d`, `acfeb16323`, `fbf1eb4859`, `55c35b143b` | `NodeManager.delete(before_delete=...)`. An empty change set calls no check. T085 has no query-count test (decision of 2026-11-18). The owner copy of the prototype conversion was not ported, because pull request 1 already does it. |
| 3. `applies_to` | T099, T100, T086, T101, T102, T103, T084 (partial), T087 | 7 / 1 / 0 | `6ac5bda2d5`, `7e41360e46`, `995278a64d`, `adf1f6189d` | `python_sdk/infrahub_sdk/protocols.py` gets `applies_to` when regenerated (see §6). `UpdateAttributeValuesQuery` wrote a second active value edge on a branch when the value was already correct; fixed. T084 waited for T104. |
| 4. Permission report | T104, T084 | 2 / 0 / 0 | `28252875aa`, `38a057185f` | A request without an account session gets `permissions: null`. An unknown name in `fields` gives no entry and no error. |
| 5. Account group tree | T124 to T130 | 7 / 0 / 0 | `4c78f4e591`, `472aafd33e` | With the setting off, the text and the parameters of the permission queries do not change. The prototype check for a parent removed on a branch lost rows in Neo4j; replaced with `NOT EXISTS`. |
| 6. Docs and checks | T147, T150, T151 | 3 / 0 / 0 | `b3237e1f8a`, `bd8f513e91`, `91cfd9a9da` | Quickstart scenarios 7 and 8 passed on a local stack, 9 checks of 9. `backend.validate-generated` fails on the SDK protocols (see §6). An `EnterpriseRequiredError` gives the code `UNDEFINED_ERROR` (HTTP 403), because the error catalogue does not have it. |
| Review fix | Finding 3 | 1 / 0 / 0 | `85dde4074d`, `5bbb3cede4` | `RelationshipAdd` on the `children` of a hierarchy gives a node two parents. This bug exists on `stable`. |

## 3. Tasks not completed

None of the tasks of pull request 3. These tasks stay open, as planned:

- T139 to T143: object files, moved to pull request 4 on 2026-12-07.
- T149: the consolidated changelog, after all pull requests are in the feature branch.
- T148: the user documentation, in its own pull request.

## 4. Local-pass evidence

The subagents reported a pass line for each run of a group of tests. Each row gives one file and the run that holds it.

| Test id | Type | Run command | Passed at | Environment | Verbatim pass line |
|---|---|---|---|---|---|
| `backend/tests/unit/permissions/change_check/test_collector.py` (17 tests) | unit | `uv run pytest backend/tests/unit/permissions/change_check backend/tests/unit/permissions/test_resolver.py backend/tests/unit/graphql/test_error_formatter.py backend/tests/unit/workers/test_dependencies.py -v -p no:randomly` | 2026-12-07T14:44:46Z | n/a | `121 passed, 17 warnings in 0.13s` |
| `backend/tests/unit/permissions/change_check/test_community.py` (13 tests, among them `test_check_refuses_nothing_and_reads_nothing`) | unit | same run | 2026-12-07T14:44:46Z | n/a | `121 passed, 17 warnings in 0.13s` |
| `backend/tests/unit/permissions/test_resolver.py::TestReportObjectPermission::test_any_action_does_not_include_the_action_for_changing_owners`, `::test_action_for_changing_owners_is_granted_by_its_own_action` | unit | same run | 2026-12-07T14:44:46Z | n/a | `121 passed, 17 warnings in 0.13s` |
| `backend/tests/unit/graphql/test_error_formatter.py::test_format_graphql_errors_gives_one_error_for_each_refused_item_of_a_change`, `::test_refused_change_is_a_permission_denied_error_outside_the_error_list` | unit | same run | 2026-12-07T14:44:46Z | n/a | `121 passed, 17 warnings in 0.13s` |
| `backend/tests/unit/workers/test_dependencies.py::test_process_has_one_community_change_check`, `::test_change_check_comes_from_the_override_of_its_builder` | unit | same run | 2026-12-07T14:44:46Z | n/a | `121 passed, 17 warnings in 0.13s` |
| `backend/tests/component/permissions/change_check/test_community_report.py::test_report_gives_the_decision_for_the_kind_of_each_node`, `test_recording_change_check.py::test_recording_change_check_is_the_change_check_of_the_process` | component | `uv run pytest backend/tests/component/permissions/change_check -v` | 2026-12-07T14:44:53Z | testcontainers | `2 passed, 17 warnings in 23.12s` |
| `backend/tests/component/permissions/change_check/test_change_check_calls.py` (20 tests, `TestChangeCheckCalls` and the IPAM and conversion tests) | component | `uv run pytest backend/tests/component/permissions/change_check/test_change_check_calls.py -v -p no:cacheprovider` | 2026-12-07T15:04:27Z | testcontainers | `20 passed, 17 warnings in 79.45s (0:01:19)` |
| `backend/tests/query_benchmark/ownership/test_change_check_overhead.py::TestChangeCheckOverhead::test_mutation_time_with_and_without_the_change_check` | benchmark | `INFRAHUB_OWNERSHIP_BENCHMARK_DEVICES=20 uv run pytest backend/tests/query_benchmark/ownership/test_change_check_overhead.py -v -s -p no:cacheprovider --no-cov` | 2026-12-07T15:05:31Z | testcontainers | `1 passed, 17 warnings in 51.69s` |
| `backend/tests/component/permissions/test_applies_to.py` (scenarios 9, 10), `test_display_label.py::test_object_permission_display_label_and_hfid_name_the_nodes_other_than_all_nodes`, `backend/tests/component/core/migrations/graph/test_object_permission_applies_to.py::test_object_permissions_get_all_objects_on_each_branch` | component | `uv run pytest backend/tests/component/permissions/test_applies_to.py backend/tests/component/permissions/test_display_label.py backend/tests/component/core/migrations/graph/test_object_permission_applies_to.py -v` | 2026-12-07T15:36:03Z | testcontainers | `14 passed, 18 warnings in 35.12s` |
| `backend/tests/component/permissions/test_applies_to.py::test_each_node_reports_the_decision_for_its_kind_with_one_report_for_the_page`, `::test_query_without_permissions_makes_no_report`, `::test_request_without_account_session_gets_no_permissions` | component | `uv run pytest backend/tests/component/permissions/test_applies_to.py -v -p no:cacheprovider` | 2026-12-07T15:45:43Z | testcontainers | `6 passed, 18 warnings in 34.09s` |
| `backend/tests/component/permissions/test_account_group_tree.py::TestAccountGroupTree` (7 tests), `backend/tests/component/cli/test_account_group_tree_report.py` (4 tests), `backend/tests/unit/permissions/test_manager.py::test_session_that_is_not_authenticated_has_no_group_and_reads_nothing` | component, unit | `uv run pytest backend/tests/component/permissions/test_account_group_tree.py backend/tests/component/cli/test_account_group_tree_report.py backend/tests/unit/permissions/test_manager.py -v` | 2026-12-07T16:07:34Z | testcontainers | `12 passed, 17 warnings in 37.26s` |
| `backend/tests/component/permissions/change_check/test_change_check_calls.py::TestChangeCheckCalls::test_node_that_has_a_parent_gets_no_second_parent_from_the_parent_side` (3 cases, 1 strict xfail) | component | `uv run pytest "backend/tests/component/permissions/change_check/test_change_check_calls.py::TestChangeCheckCalls::test_node_that_has_a_parent_gets_no_second_parent_from_the_parent_side" -v -p no:randomly` | 2026-12-07T16:37:54Z | testcontainers | `3 passed, 1 xfailed, 17 warnings in 28.20s` |

Runs of the existing suites near the changed code:

- Chunk 2, `component/graphql/`, `component/permissions/`, core node, object conversion, resource manager, IPAM and ownership suites with `-n 6`, 2026-12-07T15:11:56Z: `2617 passed, 1 skipped, 4 xfailed, 1 xpassed`.
- Chunk 3, `component/core/migrations/` with `-n 4`: `551 passed, 2 skipped, 8 xfailed, 2 xpassed`.
- Chunk 5, the permission, auth and CLI suites with the setting off (2026-12-07T16:02:26Z): `238 passed, 89 warnings in 111.06s (0:01:51)`. With `INFRAHUB_SECURITY_ACCOUNT_GROUP_TREE=true` (2026-12-07T16:04:43Z): `207 passed, 89 warnings in 88.01s (0:01:28)`.
- Review fix, `component/permissions/change_check/` and `unit/permissions/change_check/` (2026-12-07T16:39:29Z): `55 passed, 1 xfailed, 85 warnings in 68.58s (0:01:08)`. The relationship mutation suites (2026-12-07T16:40:47Z): `35 passed, 85 warnings in 96.99s (0:01:36)`.

Quickstart scenarios 7 and 8, on a local stack built from this branch (project `infrahub-pr3`, removed after the run), with a script in the scratchpad: `setup` 3 passed at 16:20:00Z, `tree-off` 3 passed at 16:20:19Z, `tree-on` 3 passed at 16:20:49Z.

## 5. Review findings

Review mode: command (/code-review)

The review ran at the level `high` on `94ed5e38a7..HEAD` (before the review fix).

| Severity | File | Summary | Handling |
|---|---|---|---|
| important | `backend/infrahub/core/schema/definitions/core/permission.py:67` | The human-friendly ID of an object permission has 5 values, so a lookup by the 4 values of before fails. | Deferred. The spec decided it (research.md, data-model.md), because the uniqueness constraint needs `applies_to`. Recorded as a breaking change in `upgrade-note.md` and in the list of T149 (`5bbb3cede4`). |
| important | `backend/infrahub/permissions/resolver.py:81` | The resolver does not read `applies_to` for `view`, and the change check has no read filter. An edition that keeps a `view` allow with `owned_objects` grants view on all nodes. | Deferred. Community drops such a permission. Recorded as a case of the open point C-5 in `provisional-decisions.md` (`5bbb3cede4`). |
| important | `backend/infrahub/permissions/change_check/collector.py:156` | A move from the parent side gives no old parent. | Checked with a test (`85dde4074d`). Three write paths refuse to give a second parent, so the collector is correct for them. `RelationshipAdd` on the `children` of a hierarchy gives the node two parents: a bug that exists on `stable`. Strict xfail test, and a known limit in the contract. |
| nit | `backend/infrahub/core/account.py:49` | `ObjectPermission.__str__` leaves out `applies_to`, so the account permissions page can show two rows with the same identifier. | Deferred. |
| nit | `backend/infrahub/permissions/change_check/community.py:115` | Community forms offer the Enterprise values, and the save then refuses them. | Deferred to the frontend work ([IFC-3638](https://opsmill.atlassian.net/browse/IFC-3638)). |
| nit | `docs/docs/reference/configuration.mdx:1` | No user page describes the new behavior. | Deferred to T148 (user documentation pull request). |

## 6. Autonomous decisions

- **Scope** (decided by the maintainer on 2026-12-07, `provisional-decisions.md`): object files move to pull request 4; the change check follows the contract as written; T087 has no E2E test.
- **SDK protocols.** `uv run invoke backend.generate` adds `applies_to` to `python_sdk/infrahub_sdk/protocols.py`. The CI job `backend-validate-generated` checks that file, so it fails until the SDK has the change. No commit changes `python_sdk`. The patch is in the scratchpad of the session: `/tmp/claude-1000/s/862832619932/scratchpad/sdk-protocols-applies-to.patch`. The SDK pull request of [IFC-3628](https://opsmill.atlassian.net/browse/IFC-3628) lists this change.
- **`UpdateAttributeValuesQuery`.** The fix stops a second active value edge on a branch when the value is already correct. It also applies to the older migrations that use the query. They then write no duplicate edge; the values they write do not change.
- **`load_for_account` without a change check** uses `ChangeCheckCommunity()`, as the contract says. Both production callers pass `get_change_check()`.
- **Hierarchy bug.** The strict xfail test follows `.agents/rules/testing-python.md` for a known gap. The bug is not fixed here, because it is not part of this feature.
- **Error code.** A refused Enterprise value gives `UNDEFINED_ERROR` with HTTP 403, because `EnterpriseRequiredError` is not in the error catalogue. This was true before this pull request.
- The checklist `checklists/requirements.md` has 2 unticked spec-quality items. All chunks went ahead with them open.

## 7. Suggested next steps

1. Open the SDK pull request with `applies_to` in the protocols (part of [IFC-3628](https://opsmill.atlassian.net/browse/IFC-3628)), then move the `python_sdk` pointer, so `backend-validate-generated` passes.
2. Open pull request 3 on top of #11754.
3. Open a bug ticket for `RelationshipAdd` on the `children` of a hierarchy, which gives a node two parents.
4. Decide the deferred nits: `ObjectPermission.__str__` with `applies_to`, and the error code of `EnterpriseRequiredError`.
