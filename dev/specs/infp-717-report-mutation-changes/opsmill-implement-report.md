# Implementation report: Report what a mutation changed

## Header

| Item | Value |
|------|-------|
| Feature | Report what a mutation changed (`action`, `affected_nodes`, SDK `report_changes`) |
| Spec directory | `dev/specs/infp-717-report-mutation-changes` |
| Infrahub branch | `pog-report-mutation-changes-ifc-3763`, on top of `develop` at `76da87a8c3` since the second rebase (2026-12-17). Its first commit is the spec commit, now `e83b8f0f94`; its last commit points `python_sdk` to the SDK branch head. |
| SDK branch | `pog-report-changes-ihs-328` in `python_sdk/`, on top of `origin/infrahub-develop` at `0f4591f9` since the second rebase, head `a27dca3e` |
| Wall-clock time | About 2 hours 55 minutes for the implementation and review (12:08 to 15:04 UTC, 2026-12-15), then the rebase onto `develop` (see below) |
| Status | DONE for every task this run was allowed to do. The commit SHAs in the chunk ledger, the evidence and the first rebase section are from before the second rebase; the section "Follow-up round" lists the current ones. |

## Chunk ledger

| Chunk | Tasks | Done / partial / blocked | Commits | Points raised |
|-------|-------|--------------------------|---------|---------------|
| Setup (run by the orchestrator) | T001, T002, T003 | 3 / 0 / 0 | Infrahub `8bc4a0c9fa` | The SDK branch was created from `origin/infrahub-develop` with the name the user gave. T002 is the reading list that was passed to every chunk. Upstream tracking was removed from both new branches so that a push cannot reach `origin/feat-mutation-idempotency-markers-ifc-3721` or `origin/infrahub-develop`. |
| A: Part 1 backend tests | T004 to T008 | 5 / 0 / 0 | Infrahub `9f9a17deee` | The newer SDK needs `whenever>=0.10.5`, but `uv.lock` pins 0.9.3 (see the decisions section). `RelationshipAdd` and `RelationshipRemove` tests need object permissions. |
| B1: builder and reporter | T009, T010 | 2 / 0 / 0 | Infrahub `54e0201fec` | The graphene enum is built from a Python enum so that mypy accepts `.value`. |
| B2: `action` on the payloads | T011 to T017 | 7 / 0 / 0 | Infrahub `21b9b3f210` | The `from_pool` upsert test passed, so the T006 stop rule did not apply. `invoke schema.generate-graphqlschema` resyncs `whenever`, so the export command was run directly. |
| C: SDK tests for Part 1 | T018 to T020 | 3 / 0 / 0 | SDK `0f6e3f7e`, Infrahub `1d3d18df2a` | An older server's rejection reaches the SDK as `UndefinedError`, a subclass of `GraphQLError`. |
| D: SDK implementation for Part 1 | T021 to T024 | 4 / 0 / 0 | SDK `314a8ed2`, Infrahub `8adbfb23b1` | `save` now calls the private `_create` and `_update` instead of the public `create` and `update`. A null `affected_nodes` raises `InvalidResponseError` after the response is applied. |
| E: Part 2, delete | T025 to T028 | 4 / 0 / 0 | Infrahub `23508cd63e` | A delete on a user branch of data inherited from the default branch builds no `NodeUpdatedEvent` for the peer that declares the relationship back, so that peer is missing from the list. The test creates its data on the user branch instead. |
| F: Part 3, save and relationships | T029 to T035 | 6 / 1 / 0 | Infrahub `35bbdef5cf` | T035 was partial because a broad run stopped when memory ran low. The orchestrator ran T035 again (see below) and ticked it in `22d8ff4e0b`. |
| H: SDK documentation | T038 to T041 | 4 / 0 / 0 | SDK `456eefb5`, Infrahub `3b6e6e31d5` | `lint-docs` in the SDK still reports 19 spelling errors that were already in generated reference pages on the base commit. |
| G: SDK scenarios against this branch's server | T036, T037 | 2 / 0 / 0 | Infrahub `40ab1d4dac` | The sync client cases run the SDK through `asyncio.to_thread` because the sync requester uses the test server's event loop. |
| I: Infrahub documentation | T042 to T045 | 4 / 0 / 0 | Infrahub `563ae6c2e9` | The customer docs use "node"; `docs/AGENTS.md` asks for "object" (see the decisions section). |
| J: checks and query count measurement | T046, T047, T048, T051 | 4 / 0 / 0 | Infrahub `829c962884`, `bc42bc6dfa` | Two documentation statements were corrected. The query counts are equal for every mutation. |

Chunk H ran while the orchestrator's T035 rerun was in progress; it changed only SDK documentation and started no containers. No two implementation chunks ran at the same time.

T035 rerun by the orchestrator:

- First run: 3531 passed, 19 skipped, 13 xfailed, 0 failed, stopped by the 30-minute `session_timeout` (13:57 to 14:28 UTC).
- The 100 test files that the first run did not reach then ran with `-o session_timeout=3600`: 124 passed, 2 skipped, 0 failed (14:28 to 14:34 UTC).

## Tasks not completed

| Task | Reason |
|------|--------|
| T049 | The user's rules for this run allow only a draft of the SDK pull request description, given in the conversation. Pushing and approval are skipped. |
| T050 | Skipped by the user's rules: do not push the SDK branch or open its pull request. |
| T052 | The user's rules for this run allow only a draft of the Infrahub pull request description, given in the conversation. Pushing and approval are skipped. |
| T053 | Skipped by the user's rules: the `python_sdk` pointer is updated only after the SDK pull request merges. |

## Local-pass evidence

All Infrahub component and functional runs used testcontainers Neo4j (`INFRAHUB_USE_TEST_CONTAINERS=true`), `whenever` 0.10.5 installed into the virtual environment, and `uv run --no-sync`. The final run of every test is listed. Times are UTC on 2026-12-15.

| Test id | Type | Run command | Passed at | Environment | Pass line |
|---------|------|-------------|-----------|-------------|-----------|
| `backend/tests/unit/events/test_affected_nodes.py::test_build[...]` (15 cases) | unit | `uv run --no-sync pytest -n 0 backend/tests/unit/events/test_affected_nodes.py backend/tests/unit/graphql/test_mutation_report.py` | 2026-12-15T12:33:22Z | n/a | `28 passed, 17 warnings in 0.05s` |
| `backend/tests/unit/graphql/test_mutation_report.py::test_selected_report_fields[...]` (7) and `::test_report[...]` (6) | unit | same command | 2026-12-15T12:33:22Z | n/a | `28 passed, 17 warnings in 0.05s` |
| `backend/tests/unit/events/` and `backend/tests/unit/graphql/` | unit | `uv run --no-sync pytest backend/tests/unit/events/ backend/tests/unit/graphql/` | 2026-12-15T13:40:49Z | n/a | `352 passed, 17 warnings in 1.20s` |
| `backend/tests/component/graphql/mutations/report_changes/test_action.py` (13 tests) | integration (component) | `INFRAHUB_USE_TEST_CONTAINERS=true uv run --no-sync pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_action.py` | 2026-12-15T14:51:15Z | testcontainers Neo4j | `13 passed` |
| `report_changes/test_from_pool_upsert.py::test_from_pool_upsert_sent_twice_reports_unchanged_and_draws_no_new_number[kind_with_hfid]` and `[kind_with_default_filter_and_no_hfid]` | integration (component) | same pattern, that file | 2026-12-15T14:52:18Z | testcontainers Neo4j | `2 passed` |
| `report_changes/test_type_names.py`, `report_changes/test_query_counts.py` (7 cases), `backend/tests/component/graphql/test_manager.py` (updated `test_generate_graphql_mutation_create`, `test_generate_graphql_mutation_update`) | integration (component) | same pattern, those files | 2026-12-15T14:52:53Z | testcontainers Neo4j | `22 passed` |
| `report_changes/test_affected_nodes_delete.py` (6 tests, one on a user branch) | integration (component) | same pattern, that file | between 2026-12-15T14:53:46Z and 14:56:11Z | testcontainers Neo4j | `6 passed` |
| `report_changes/test_affected_nodes_save.py` (10 tests) and `report_changes/test_affected_nodes_relationship.py` (10 tests) | integration (component) | same pattern, those files | between 2026-12-15T14:53:46Z and 14:56:11Z | testcontainers Neo4j | `20 passed` |
| `backend/tests/component/graphql/mutations/report_changes/` (whole directory) | integration (component) | `INFRAHUB_USE_TEST_CONTAINERS=true uv run --no-sync pytest -n 0 backend/tests/component/graphql/mutations/report_changes/ -rA` | 2026-12-15T13:40:35Z | testcontainers Neo4j | `49 passed, 17 warnings in 143.64s (0:02:23)` |
| `backend/tests/functional/graphql/test_sdk_report_changes.py::TestSdkReportChanges::*` (6 tests) | integration (functional, in-process SDK client) | `INFRAHUB_USE_TEST_CONTAINERS=true uv run --no-sync pytest -n 0 backend/tests/functional/graphql/test_sdk_report_changes.py` | 2026-12-15T14:56:11Z | testcontainers Neo4j, SDK from `python_sdk/` on `pog-report-changes-ihs-328` | `6 passed` |
| `python_sdk/tests/unit/sdk/test_node_report_changes.py` (30 tests) | unit (SDK) | `( cd python_sdk && uv run pytest tests/unit/sdk/test_node_report_changes.py )` | 2026-12-15T14:54:17Z | n/a | `30 passed` |
| `python_sdk/tests/unit/sdk/test_node_report_changes_typing.py` | type check (SDK) | `( cd python_sdk && uv run ty check tests/unit/sdk/test_node_report_changes_typing.py && uv run mypy tests/unit/sdk/test_node_report_changes_typing.py )` | 2026-12-15T14:54:17Z | n/a | `All checks passed!` and `Success: no issues found in 1 source file` |
| `python_sdk/tests/unit/` (whole suite) | unit (SDK) | `( cd python_sdk && uv run pytest tests/unit/ -q )` | 2026-12-15T12:59:20Z | n/a | `3520 passed, 2 skipped, 1 xfailed, 17 warnings in 27.31s` |
| `python_sdk/tests/integration/test_node_report_changes_older_server.py::TestReportChangesOnOlderServer::test_save_new_node_with_report_changes_raises_and_writes_nothing` and `::test_delete_with_report_changes_raises_and_keeps_node` | integration (SDK) | `( cd python_sdk && uv run pytest -rA tests/integration/test_node_report_changes_older_server.py )` | about 2026-12-15T14:42Z | Docker, released Infrahub 1.12.6 image | `2 passed in 67.29s (0:01:07)` |
| Regression: `backend/tests/component/graphql/mutations/`, `backend/tests/component/graphql/test_manager.py`, `backend/tests/component/core/` | integration (component) | `env -u INFRAHUB_GIT_IMPORT_SYNC_BRANCH_NAMES INFRAHUB_USE_TEST_CONTAINERS=true uv run --no-sync pytest -n 2 --dist loadscope -p no:randomly ...`, then the 100 files not reached with `-n 3 -o session_timeout=3600` | 2026-12-15T14:28:10Z and 2026-12-15T14:34:29Z | testcontainers Neo4j | `3531 passed, 19 skipped, 13 xfailed` (timeout before the end, no failure) and `124 passed, 2 skipped` |

No E2E test was added. The web interface does not change; the component tests, the functional tests through the in-process SDK client and the SDK tests cover the API and the SDK.

### Query counts with and without the new fields (T051)

The same test body, without the new fields, ran on the parent commit `037f83630c` in a temporary detached worktree and on this branch. The counts are equal, also query by query.

| Mutation | Parent commit | This branch |
|----------|---------------|-------------|
| create | 4 | 4 |
| update | 10 | 10 |
| upsert as create | 4 | 4 |
| upsert as update | 14 | 14 |
| `RelationshipAdd` | 10 | 10 |
| `RelationshipRemove` | 9 | 9 |
| delete with cascade delete | 24 | 24 |

## Rebase onto `develop` (2026-12-15 and 2026-12-16)

The spec branch was 108 commits behind `develop` and missed the `whenever` 0.10.5 update. With the user's approval:

1. The spec commit was rebuilt on `origin/develop` (`3f64812f26`) as `4570acedd8` (identical content) and force-pushed to `feat-mutation-idempotency-markers-ifc-3721`, the head of pull request #12026.
2. `pog-report-mutation-changes-ifc-3763` was rebased onto it with `git rebase --onto`, so the old spec commit `037f83630c` was dropped. The only conflict, in `frontend/app/src/shared/api/graphql/generated/graphql-cache.d.ts`, was resolved by running `pnpm codegen` and `pnpm codegen:graphql` again; the regenerated `schema/schema.graphql` was the same as the merged result. The commit SHAs in this report are the rebased ones.
3. `pog-report-changes-ihs-328` was rebased onto `origin/infrahub-develop` (`cf7394a6`, which drops mypy from the SDK) with no conflict.

Checks after the rebase (UTC):

| Check | Command | Time | Result |
|-------|---------|------|--------|
| SDK typing test | `( cd python_sdk && uv run ty check tests/unit/sdk/test_node_report_changes_typing.py )` | 2026-12-15T15:16Z | `All checks passed!` |
| SDK format and lint | `( cd python_sdk && uv run invoke format lint-code )` | 2026-12-15T15:16Z | `All checks passed!` (ruff and ty) |
| SDK unit tests | `( cd python_sdk && uv run pytest tests/unit/ -q -p no:randomly )` | 2026-12-15T15:16:38Z | `3520 passed, 2 skipped, 1 xfailed, 17 warnings in 32.43s` |
| SDK docs | `( cd python_sdk && uv run invoke docs-validate )` | 2026-12-15T15:17Z | passed, no file changed |
| SDK against Infrahub 1.12.6 | `( cd python_sdk && uv run pytest -p no:cacheprovider tests/integration/test_node_report_changes_older_server.py )` | 2026-12-15T15:18:15Z | `2 passed in 78.77s (0:01:18)` |
| Infrahub lint | `uv run invoke lint` | 2026-12-15T15:19Z | 34 errors, all in `dev/specs/ifc-2167-placeholder-automations/benchmark-data/benchmark.py` and `commit_benchmark.py`, which came from `develop` (#12015) and which this feature does not change |
| Infrahub generated files | `uv run invoke docs.validate` | 2026-12-15T15:19Z | passed, no file changed |
| Infrahub unit tests | `uv run pytest -n 0 -p no:randomly backend/tests/unit/events/ backend/tests/unit/graphql/` | 2026-12-15T15:19:04Z | `362 passed, 17 warnings in 1.32s` |
| Feature component and functional tests | `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 -p no:randomly backend/tests/component/graphql/mutations/report_changes/ backend/tests/functional/graphql/test_sdk_report_changes.py` | 2026-12-15T15:22:41Z | `55 passed, 17 warnings in 204.77s (0:03:24)` |
| Regression (T035 scope) | `env -u INFRAHUB_GIT_IMPORT_SYNC_BRANCH_NAMES INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 3 --dist loadscope -p no:randomly -o session_timeout=3600 backend/tests/component/graphql/mutations/ backend/tests/component/graphql/test_manager.py backend/tests/component/core/` | 2026-12-16T12:20:05Z | `4056 passed, 21 skipped, 12 xfailed, 1 xpassed, 68 warnings in 2317.34s (0:38:37)` |

## Review findings

Review mode: plugin (pr-review-toolkit)

Five reviewers ran in parallel (code-reviewer, pr-test-analyzer, silent-failure-hunter, type-design-analyzer, comment-analyzer), then code-simplifier on its own. None reported a high-severity finding, so no fix was made during the review. The section "Follow-up round" says which findings were fixed afterwards.

| Severity | Repository | File | Finding |
|----------|------------|------|---------|
| medium | SDK | `infrahub_sdk/node/node.py`, `infrahub_sdk/node/mutation_result.py` | When `action` is null but `affected_nodes` is not, or a value does not validate, `save` raises a Pydantic `ValidationError` before it updates the client store and the group context, and the message does not say the mutation was applied. Two reviewers reported it. The current server always sets `action` when it is selected. |
| medium | Infrahub | `report_changes/test_query_counts.py` | The test compares with and without the new fields on the same branch, so it does not detect a query that the refactor adds to both. It also has no case for an unchanged upsert, `RelationshipAdd` on `member_of_groups`, or a peer that declares the relationship back. |
| medium | Infrahub | `report_changes/test_affected_nodes_relationship.py` | No test covers `RelationshipAdd` with one peer already attached and one new peer. |
| medium | Infrahub | `report_changes/test_affected_nodes_relationship.py` | The new-profile case checks one entry with `in`, not the whole set. |
| medium | SDK | `tests/unit/sdk/test_node_report_changes.py` | Null `affected_nodes` is tested only for `save`, not `delete`, `create` or `update`, and the group context update is not asserted. The test matches `Error` and part of the message, not `InvalidResponseError` and the whole message. |
| medium | SDK | `tests/unit/sdk/test_node_report_changes.py` | No case pins the unchanged request document for `save(allow_upsert=True)` without `report_changes`. |
| medium | Infrahub | `backend/infrahub/events/affected_nodes.py` | Nothing prevents an `AffectedNode` with `MutationAction.UNDEFINED`. That would raise a `KeyError` after the transaction commits. It cannot happen with today's events. |
| medium | Infrahub | `backend/infrahub/graphql/mutations/relationship.py` | The source changelog's HFID is written onto the shared changelog after the events are queued. This is safe today only because no queued event of the group cases holds that changelog. |
| low | SDK | `infrahub_sdk/node/node.py` | `save` calls the private `_create` and `_update`, so a user subclass that overrides `create` or `update` is no longer called by `save`. No class in the SDK or the backend overrides them. Reviewers suggest a note in the SDK changelog or pull request description. |
| low | Infrahub | `relationship.py` | `RelationshipRemove` on `member_of_groups` calls `collect_ancestors` and discards the result. The old code did the same. Its events carry no `ancestors`, while the add path's events do. This is outside the feature. |
| low | Infrahub | `relationship.py` | The docstrings of the two event-building functions name event classes, which `.agents/rules/code-doc-style.md` forbids. |
| low | Infrahub | `main.py`, `report.py` | The `build_node_mutation_events` docstring states only the `None` case, not `[]`. The `MutationReporter.report` docstring leaves out that a `None` events argument gives null. |
| low | Infrahub | `main.py` | The `created` parameter of `_requested_node_outcome` repeats information already in `action`. |
| low | Infrahub | `affected_nodes.py`, `report.py`, `types/mutation_report.py` | The `labelled_by_node_event` flag is named after its source, not its meaning. `MutationReport` holds a mutable list. No test checks that the hand-written enum mappings cover every value. |
| low | Infrahub | `display_label.py`, `hfid.py`, `computed_attribute.py` | Each builds an `AffectedNodesBuilder` that is never called. This follows data-model.md. |
| low | Infrahub | `report_changes/test_affected_nodes_delete.py`, `report_changes/test_action.py` | No test for the members of a group removed by cascade delete. The second `RelationshipAdd` in `test_action.py` does not check that no group event is sent. `run_mutation` duplicates the shared helper. |
| low | SDK | `infrahub_sdk/node/node.py`, `infrahub_sdk/node/mutation_result.py` | The `update` docstrings do not say what state is left when it raises. The `AffectedNode` docstring does not give every reason `hfid` and `display_label` can be `None`. |
| low | SDK | `tests/integration/test_node_report_changes_older_server.py` | The comment "The latest release whose ..." becomes wrong when another 1.12 patch ships. One assertion depends on test order. |
| low | SDK | `docs/docs/python-sdk/guides/batch.mdx` | With `return_exceptions=True`, an `InvalidResponseError` entry is a mutation that was applied; the guide does not say so. |
| low | Infrahub | `queries-and-mutations.mdx`, `changelog/+infp-717-report-mutation-changes.added.md` | `hfid` is also null when Infrahub could not load it. The changelog fragment is one long sentence. |
| low | Infrahub | `affected_nodes.py` (code-simplifier) | Use `dataclasses.replace` to copy an entry with new labels instead of copying each field. The edit was discarded. |
| low | Infrahub | `types/mutation_report.py` (code-simplifier) | Replace the multi-line conditional in `report_to_payload` with two `if` blocks. The edit was discarded. |

## Decisions to revisit

- **`whenever` version (resolved by the rebase).** During the implementation, the SDK branch needed `whenever>=0.10.5,<0.11.0` while the spec branch's `uv.lock` pinned 0.9.3, so the run installed 0.10.5 into the local virtual environment and used `uv run --no-sync`. `develop` already pins 0.10.5 (#11978), and after the rebase described below the lockfile installs it, so the workaround is no longer needed. The evidence rows above that show `--no-sync` are from before the rebase.
- **"node" or "object" in customer docs.** `docs/AGENTS.md` and the changelog skill ask customer docs to call a populated instance an "object". The organization writing rules say "node". Chunk I used "node" in `queries-and-mutations.mdx` and the changelog fragment.
- **Inherited data on a user branch.** Chunk E found that a delete on a user branch of data that exists on the default branch builds no `NodeUpdatedEvent` for the peer that declares the relationship back. The list matches the events, so the gap is in event building. Whether it exists before this branch is not known. The user-branch test creates its data on the user branch.
- **T035 by the orchestrator.** Chunk F stopped its broad component run when memory ran low. The orchestrator ran it again with 2 workers, then the files that the run did not reach before its time limit, and ticked T035.
- **Review finding triage.** No finding was rated high, so nothing was fixed in the review phase. The medium SDK finding on validation errors before the store update is the closest to a spec requirement (the response is applied before an error is raised); it needs a malformed server response to happen.
- **Upstream tracking removed.** `git switch -c` set the new branches to track `origin/feat-mutation-idempotency-markers-ifc-3721` and `origin/infrahub-develop`. The tracking was removed so that a bare `git push` cannot publish to those branches.

## Follow-up round (2026-12-17)

The user decided the open questions and chose the review findings to fix.

### Decisions

- **`affected_nodes` is never null.** The field is `[InfrahubAffectedNode!]!` on every payload that has it. The server returns `[]` when no object changed, and also when the request built no events, which happens only for internal code without an account session. The SDK reads the field as a required list and has no special handling: the private `_create` and `_update` are gone and `save` calls the public `create` and `update` again. FR-011, both contracts, data-model.md, plan.md, research.md (R5) and quickstart.md were updated in the same commit. This replaces the earlier review finding on validation errors before the store update and the null tests.
- **"node" or "object".** Each set of docs keeps the term it already uses: "object" in the Infrahub docs page and changelog fragment, "node" in the SDK guides. API names do not change.
- **Inherited data on a user branch.** Reproduced on `develop` without this feature; filed as [INBOX-550](https://opsmill.atlassian.net/browse/INBOX-550).
- **`collect_ancestors` in `RelationshipRemove`.** Not dead code: the ancestors are loaded but not passed to `GroupMemberRemovedEvent`. Filed as [INBOX-551](https://opsmill.atlassian.net/browse/INBOX-551).
- **Optional fields of the GraphQL request context.** Filed as a tech debt item in Notion: [Make the background tasks, the event service and the account session required in the GraphQL request context](https://app.notion.com/p/439228b8302581cb84b7f15438e39f48).
- **Profiles are not listed.** A `RelationshipAdd` of a new profile lists only the source, because Infrahub sends no `NodeUpdatedEvent` for the profile. The user accepted this as it is.

### Review findings fixed

All medium findings except the two that the null decision removed, and these low findings: the docstrings, the `hfid` note in the docs, the changelog sentence, the older-server test comment and order, the shared test helper and the stricter check in `test_action.py`, the `created` parameter, the renamed flag (`labels_from_node_changelog`), the tuple in `MutationReport`, the enum mapping tests, and a test for the members of a group removed by cascade delete. A report with an invalid `action` now raises `InvalidResponseError` in the SDK. Not fixed: the code-simplifier suggestions, and the builders that the display label, HFID and computed attribute mutations create without calling (data-model.md asks for them).

Commit `6b17790220` updates a unit test to expect the tuple that the next commit `5c1d2ca829` introduces, so that test fails on `6b17790220` alone; the branch head passes.

### Review of both branches before the pull requests

The `reviewing-pull-requests` skill reviewed both branches against their base branches. Its two important findings on the Infrahub branch were accepted as they are: the `python_sdk` pointer targets an SDK commit that is not pushed yet, and `affected_nodes` lists objects of kinds the caller has no `view` permission on (the user's reasoning: a caller who was allowed to make the change can see what it changed; see spec "VI. Security" and research R9). All its other findings, on the docs, the changelog fragment and the SDK error message, were fixed.

### Commits

| Repository | Commits |
|------------|---------|
| SDK | `2046a2d1` (required list, no null handling), `38c0b076` (tests), `eb6c3677` (docs), then the fixes from the review of both branches: `3d342676` and `a27dca3e` (error message), `407c0b74` (docs) |
| Infrahub | `f8801956e0` (non-null field, spec documents), `00faf54f14` (wording), `e73ee41454` (type test), `6b17790220`, `5c1d2ca829`, `897316dc8d` (review fixes), `b4c38f4c04` (docs fixes from the review of both branches), then a last commit that points `python_sdk` to the SDK head |

### Second rebase

Both branches were rebased on 2026-12-17: the SDK branch onto `origin/infrahub-develop` (`0f4591f9`) with no conflict, the Infrahub branch, spec commit included, onto `origin/develop` (`76da87a8c3`). The only conflicts were in `frontend/app/src/shared/api/graphql/generated/graphql-cache.d.ts`, resolved at each commit by taking `develop`'s version and running `pnpm codegen` and `pnpm codegen:graphql` again. At the head, regenerating `schema/schema.graphql` and the frontend types changes no file.

### Checks (UTC, 2026-12-17)

| Check | Command | Time | Result |
|-------|---------|------|--------|
| SDK unit tests, new tests included | `( cd python_sdk && uv run pytest tests/unit -q -n 4 )` | 10:27Z | `3536 passed, 2 skipped, 1 xfailed` |
| SDK format, lint, docs | `( cd python_sdk && uv run invoke format lint-code docs-validate )` | 10:27Z | `All checks passed!`, docs exit 0 |
| SDK against Infrahub 1.12.6, both orders | `( cd python_sdk && uv run pytest tests/integration/test_node_report_changes_older_server.py -v )` | 09:11Z and 09:12Z | `2 passed` each time |
| Regression (T035 scope), before the second rebase | `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 2 --dist loadscope -o session_timeout=3600 backend/tests/component/graphql/mutations backend/tests/component/graphql/test_manager.py backend/tests/component/core` | 10:19:32Z | `4061 passed, 21 skipped, 12 xfailed, 1 xpassed` |
| Feature unit, component and functional tests after the second rebase | `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/unit/events/test_affected_nodes.py backend/tests/unit/graphql/test_mutation_report.py backend/tests/component/graphql/mutations/report_changes/ backend/tests/component/graphql/test_manager.py backend/tests/functional/graphql/test_sdk_report_changes.py` | 10:36:45Z | `106 passed` |
| Infrahub lint | `uv run invoke lint` | 10:38Z | 34 errors, all in the `develop` files under `dev/specs/ifc-2167-placeholder-automations/benchmark-data/` |
| Infrahub generated files | `uv run invoke docs.validate` | 10:38Z | exit 0 |

## Next steps

1. Run `/pre-ci`.
2. Push the SDK branch and open its draft pull request against `infrahub-develop` (T049).
3. Push the Infrahub branch and open its draft pull request against `develop` (T052); it replaces #12026, which is closed with a comment once the new pull request is open.
4. When the SDK pull request merges, point `python_sdk` to the merged commit (T053), and add the pull request link to the Notion tech debt item.
