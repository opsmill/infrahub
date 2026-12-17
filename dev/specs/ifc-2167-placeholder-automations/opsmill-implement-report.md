# Implementation report: PR A — Fingerprint storage

- **Status**: DONE
- **Spec directory**: `dev/specs/ifc-2167-placeholder-automations`
- **Scope of this run**: phase 1 (PR A) only
- **Branch**: `ifc-2167-a-fingerprint-storage`, based on `docs/ifc-2167-fingerprint-delivery` (PR #12015)
- **Base commit**: `743bec7077`
- **Head commit**: `bbbff6af9b` before this report
- **Backend diff**: 7 files, 394 insertions (estimate in plan.md: 350–420)

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits | Lint and format |
|-------|-------|----|----|----|---------|-----------------|
| Phase 1: PR A — Fingerprint storage | 1 (T049) | 1 | 0 | 0 | `a154fb2bef` | ruff, ruff format, ty and mypy pass |
| Review fixes | — | — | — | — | `bbbff6af9b` | ruff, ruff format, ty and mypy pass |

Decisions that the chunk flagged:

- The non-unique RANGE index `template_fingerprint_branch` on `TemplateFingerprint(branch)` is declared in `node_indexes`, with no graph migration. `backend/AGENTS.md` lists new database indexes under "Ask First": a maintainer must approve it in the review of this pull request.
- The repository deletes records by key only. The deletion of a branch's records, and its query, belong to PR B, where the branch data deleter runs it.
- `SchemaFingerprints` and `FingerprintDecision` were left out of `models.py`. They belong to PR C.
- After the cubic review, the `TemplateFingerprint` `StandardNode` subclass was replaced by the label constant `TEMPLATE_FINGERPRINT_LABEL`, and research Decision 2, data-model.md, plan.md and task T004 were updated. The maintainers are asked to confirm it (see the questions below), since INFP-441 mentions `StandardNode` objects.
- `backend/tests/helpers/template_fingerprint.py`, the unit test package and `backend/tests/component/hfid/` were left out, because no PR A test uses them.

## Tasks not completed

None for phase 1. Tasks of phases 2 to 7 are out of the scope of this run.

## Local-pass evidence

Command, run from `backend/`: `uv run pytest tests/component/core/template_fingerprint/test_repository.py -v`. Environment: Neo4j through testcontainers.

| Test id | Type | Passed at (UTC) | Verbatim pass line |
|---------|------|-----------------|--------------------|
| `test_repository.py::test_get_by_family_returns_only_that_family` | component | 2026-12-14T22:19:51Z | `PASSED [ 12%]` |
| `test_repository.py::test_upsert_creates_then_overwrites_one_vertex_per_key` | component | 2026-12-14T22:19:51Z | `PASSED [ 25%]` |
| `test_repository.py::test_writes_skip_branch_without_branch_vertex` | component | 2026-12-14T22:19:51Z | `PASSED [ 37%]` |
| `test_repository.py::test_writes_skip_branch_being_deleted` | component | 2026-12-14T22:19:51Z | `PASSED [ 50%]` |
| `test_repository.py::test_insert_missing_creates_only_missing_records` | component | 2026-12-14T22:19:51Z | `PASSED [ 62%]` |
| `test_repository.py::test_delete_removes_only_listed_keys` | component | 2026-12-14T22:19:51Z | `PASSED [ 75%]` |
| `test_repository.py::test_writes_on_empty_list_send_no_query` | component | 2026-12-14T22:19:51Z | `PASSED [100%]` |

`test_writes_skip_branch_being_deleted` fails when the status condition is removed from the two write queries: it was run against that version, and it failed.

## Review findings

Review mode: command (/code-review), at the xhigh level.

| Severity | File | Finding | Handling |
|----------|------|---------|----------|
| important | `backend/infrahub/core/query/template_fingerprint.py` | The upsert and insert-missing queries wrote a record for a branch whose deletion had started, because the Branch vertex keeps the DELETING status until the end of the deletion. | Fixed in `bbbff6af9b`: both queries skip a branch in the DELETING status, and a test covers it. |
| important | `backend/infrahub/core/query/template_fingerprint.py` | The queries match the Branch vertex by name, so a flow that runs after a branch was deleted and created again with the same name writes to the new branch. | Deferred. The repository docstring now states this limit. Matching on the identity of the branch changes what the setup flows pass to the repository, which PR F builds. |

## Autonomous decisions

- The PR A branch starts from the branch of PR #12015, so the stack is #12015 → A → B → … and the spec documents are on the base branch.
- The second review finding is deferred to the flows that write records (PR F), with the limit written in the repository docstring.
- The index is declared in this pull request, as `performance.md` recommends, and waits for maintainer approval.

## Questions for the maintainers (section of the PR A description)

### Fingerprint records are not `StandardNode` objects

[INFP-441](https://opsmill.atlassian.net/browse/INFP-441) states the goal "to store these as StandardNode objects in database". This pull request stores each record as a vertex with the `TemplateFingerprint` label, read and written only by `TemplateFingerprintRepository`, without a `StandardNode` subclass:

- The repository writes records in batches keyed by `(family, branch, kind)`, inserts only the missing ones during an upgrade, and skips a branch that is missing or being deleted. The `StandardNode` API creates, updates, reads and deletes one vertex at a time by its `id`, so none of these operations could use it.
- A subclass would only provide the label name, and its inherited `save()` would let other code write a record without the `MERGE` on the key.
- The schema change records and the diff vertices follow the same approach: dataclasses, a repository and dedicated queries.

Can you confirm that this replaces the `StandardNode` wording of INFP-441?

### Index on `TemplateFingerprint(branch)`

The pull request declares a non-unique RANGE index on `TemplateFingerprint(branch)`. The benchmark in `performance.md` measured, at 1,000 branches and 40,000 records, a `MERGE` of 20 records going from 230 ms to 1.47 ms, and the deletion of one branch's records from 7.86 ms to 0.87 ms. `backend/AGENTS.md` lists new indexes under "Ask First": should it stay?

## Suggested next steps

1. Decide in the review of PR A whether the `TemplateFingerprint(branch)` index stays.
2. Decide in PR F whether the writes match the branch by its identity rather than by its name.
3. Push the branch and open PR A on top of PR #12015, then start phase 2 (PR B) on a branch stacked on this one.

# Implementation report: PR B — Branch cleanup

- **Status**: DONE
- **Branch**: `ifc-2167-b-branch-cleanup`, stacked on `ifc-2167-a-fingerprint-storage`
- **Scope**: phase 2 (PR B) only, task T050

## What the pull request does

- The deletion of one branch's records lives in this pull request: `TemplateFingerprintRepository.delete_for_branch`, which the branch data deleter calls through an injected collaborator.
- The branch lock of the write queries (PR A) orders a fingerprint write with the deletion, so the position of the step does not matter; a delete that resumes after an interruption runs every step again.

## Local-pass evidence

Command, run from `backend/`: `uv run pytest tests/component/branch/test_template_fingerprint_cleanup.py -v`. Environment: Neo4j through testcontainers.

| Test id | Type | Result |
|---------|------|--------|
| `test_delete_removes_only_the_records_of_the_deleted_branch` | component | `PASSED`; fails when the deleter does not run the fingerprint deletion |
| `test_resumed_delete_removes_the_records_of_the_branch` | component | `PASSED`; fails when the deleter does not run the fingerprint deletion |

The existing deletion tests `test_delete_by_branch.py` and `test_075_finish_deleting_branches.py` pass.

## Review findings

Review mode: command (/code-review), at the xhigh level. One finding, important: positioned as the first step of the deletion, the fingerprint delete could miss a write that read the branch as open and committed after it. Fixed by the branch lock of the write queries, in PR A.

## Decisions for the review

- The deleter takes the repository as an injected `template_fingerprint_deleter` collaborator, like the one it takes for the schema change records; every place that builds `BranchDataDeleter` passes it.

# Implementation report: PR C — Recompute decision

- **Status**: DONE
- **Branch**: `ifc-2167-c`, on `pmi-ifc-2167-placeholder-automations` after PR #12017 and PR #12024 merged
- **Base commit**: `d9c9affba1`
- **Head commit**: `3b12fa19be` before this report
- **Backend diff**: 6 files, 467 insertions
- **Source of the combined implementation**: branch `claude/friendly-goodall-b7a3eu` (`1de29445f0`)

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits |
|-------|-------|----|----|----|---------|
| Phase 3: PR C — Recompute decision | 1 (T051) | 1 | 0 | 0 | `06bf86ce1c`, `a2d228fd29`, `3b12fa19be` |

Decisions:

- `SchemaFingerprints` and `FingerprintPlan` (named `FingerprintDecision` in the combined branch) are added to `models.py`. `SchemaFingerprints.as_records()` is left out because no code in this pull request calls it. The setup flows of later phases add it.
- `refresher.py` and `backend/tests/helpers/template_fingerprint.py` are left out because they need code from later phases.
- The decision is the class `TemplateFingerprintPlanner`, in `planner.py`. It takes the name of the default branch in its constructor, and `plan` applies the rules of contracts/recompute-decision.md. Its rules are the ones of the combined branch. `test_planner.py` has one parametrized case per row of the contract tables.
- The collector is the class `TemplateFingerprintCollector`. It takes the schema manager, the default branch and the altered branches in its constructor instead of reading the registry, so its unit tests build a schema manager and need no patch of the registry. The setup flow of PR F reads the registry and builds it. Its tests call `collect`; no module function computes the fingerprints outside the class.
- The spec now matches the code:
  - task T009 states that the collector tests build their own schema branches and compare HFID fingerprints with `hfid_hash`;
  - the "Collector" section of contracts/fingerprint-store.md describes the constructor of the collector and `collect`.

## Tasks not completed

None for phase 3.

## Local-pass evidence

Command, run from `backend/`: `uv run pytest tests/unit/core/template_fingerprint -v`. Environment: local, no service needed. Passed at 2026-12-17T10:04:20Z; 18 tests passed.

| Test id | Type | Verbatim pass line |
|---------|------|--------------------|
| `test_collector.py::test_families_match_the_trigger_types_of_the_automations` | unit | `PASSED` |
| `test_collector.py::test_display_label_fingerprints_are_the_template_hashes` | unit | `PASSED` |
| `test_collector.py::test_hfid_fingerprints_are_the_hfid_hashes` | unit | `PASSED` |
| `test_collector.py::test_fingerprints_equal_the_hashes_in_the_automations` | unit | `PASSED` |
| `test_collector.py::test_collect_reads_default_branch_and_altered_branches` | unit | `PASSED` |
| `test_collector.py::test_collect_hfid_reads_default_branch_and_altered_branches` | unit | `PASSED` |
| `test_planner.py::test_plan[record-of-branch-out-of-scope-is-deleted]` | unit | `PASSED` |
| `test_planner.py::test_plan[record-of-kind-without-template-on-in-scope-branch-is-deleted]` | unit | `PASSED` |
| `test_planner.py::test_plan[branch-deleted-records-and-recomputes-nothing]` | unit | `PASSED` |
| `test_planner.py::test_plan[no-event-branch-records-and-recomputes-nothing]` | unit | `PASSED` |
| `test_planner.py::test_plan[event-branch-out-of-scope-records-and-recomputes-nothing-but-still-deletes]` | unit | `PASSED` |
| `test_planner.py::test_plan[recorded-equal-to-schema-does-nothing]` | unit | `PASSED` |
| `test_planner.py::test_plan[default-branch-missing-record-recomputes-and-records]` | unit | `PASSED` |
| `test_planner.py::test_plan[default-branch-different-record-recomputes-and-records]` | unit | `PASSED` |
| `test_planner.py::test_plan[other-branch-template-identical-to-default-is-skipped-and-recorded]` | unit | `PASSED` |
| `test_planner.py::test_plan[other-branch-template-different-from-default-recomputes-and-records]` | unit | `PASSED` |
| `test_planner.py::test_plan[other-branch-kind-missing-on-default-recomputes-and-records]` | unit | `PASSED` |
| `test_planner.py::test_plan[records-of-other-branches-are-never-written]` | unit | `PASSED` |

Checks that the tests fail when a rule is removed:

- without the rule that skips a kind identical to the default branch, or without the `branch_deleted` check, the two matching decision tests fail;
- when records of branches out of scope are kept, the two matching decision tests fail;
- when the collector reads only the default branch, both `test_collect_*` tests fail.

## Review findings

Review mode: command (/code-review), at the xhigh level.

No important findings.

## Autonomous decisions

- The source of the combined implementation is the branch `claude/friendly-goodall-b7a3eu`, the only branch that contains `decision.py` and `collector.py`.

# Implementation report: PR D — Legacy placeholder reader

- **Status**: DONE
- **Branch**: `ifc-2167-d`, stacked on `ifc-2167-c`
- **Base commit**: `87aaa42af9`
- **Head commit**: `320f8b9c90` before this report
- **Backend diff**: 6 files, 398 insertions, 6 deletions
- **Source of the combined implementation**: branch `claude/friendly-goodall-b7a3eu` (`1de29445f0`)

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits |
|-------|-------|----|----|----|---------|
| Phase 4: PR D — Legacy placeholder reader | 1 (T052) | 1 | 0 | 0 | `336ea9bcf5`, `c6b7121af0`, `320f8b9c90` |

Decisions:

- The recorder `PlaceholderFingerprintRecorder` takes the repository in its constructor. `record_missing` returns the number of records created, read from the result of `insert_missing`, and logs the branches that the repository skipped at debug level.
- The first parameter of `record_missing` is named `automations` instead of `deleted`, because the global upgrade of PR E passes the live automations. contracts/fingerprint-store.md and task T027 state the new signature.
- The component test of the combined branch runs through `trigger_configure_all` and the setup flows, which belong to PR E and PR F. A smaller component test replaces it: it builds real display label and HFID automations, runs `record_missing` twice and checks that records are created once, that an existing record is kept and that a peer automation is rejected.
- The setup flows, `setup_triggers` and `TriggerSetupReport` are not changed. The unit test file differs from the file of the combined branch only by the call of the parser, which takes the branches in scope of each family.

## Changes after the cubic review

- `336ea9bcf5`: the display label and HFID automations write the matched field label and the fingerprint suffix of their description with the constants `FIELD_NAME_LABEL` and `HASH_MARKER` of `infrahub/trigger/constants.py`, which the reader parses.
- `c6b7121af0`: the recorder computes the branches in scope of each family once, instead of once per automation. Without the per-family scope, the case `[branch-in-scope-of-the-other-family-only]` fails.

## Tasks not completed

None for phase 4.

## Local-pass evidence

Environment: local macOS, Neo4j through testcontainers for the component test.

| Test id | Type | Run command (from `backend/`) | Passed at (UTC) | Verbatim pass line |
|---------|------|-------------------------------|-----------------|--------------------|
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[other-family-prefix]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[family-prefix-without-separator]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[trigger-on-real-fields]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[trigger-on-placeholder-and-real-field]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[branch-name-with-slash-and-dash]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[different-kinds-around-by]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[no-by-segment]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[no-branch-segment]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[description-without-hash]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[description-with-empty-hash]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[branch-not-in-scope]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[branch-in-scope-of-the-other-family-only]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[display-label-placeholder]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/unit/trigger/test_placeholder_fingerprint_recorder.py::test_parse[hfid-placeholder]` | unit | `uv run pytest tests/unit/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |
| `tests/component/trigger/test_placeholder_fingerprint_recorder.py::test_record_missing_creates_missing_records_once` | component | `uv run pytest tests/component/trigger/test_placeholder_fingerprint_recorder.py -v` | 2026-12-17T09:22:21Z | `PASSED` |

Checks that the tests fail when a rule is removed (each broken rule failed only its own case):

- without the check that the kind is the same on both sides of `by`: `[different-kinds-around-by]` fails;
- when a trigger that also matches a real field is accepted: `[trigger-on-placeholder-and-real-field]` fails;
- when an empty hash is accepted: `[description-with-empty-hash]` fails;
- when the recorder inserts only the first record: the component test fails.

## Review findings

Review mode: command (/code-review), at the xhigh level.

No important findings.

## Autonomous decisions

- The branch `ifc-2167-d` starts from `ifc-2167-c`, as the phase base "C" states.
- The component test of the combined branch is replaced by a test that does not run the setup flows, to keep them out of this pull request.

# Implementation report: PR E — Upgrade and initialization

- **Status**: DONE
- **Branch**: `ifc-2167-e`, stacked on `ifc-2167-d`
- **Base commit**: `0a905c894c`
- **Head commit**: `aaa2cd0b96` before this report
- **Backend diff**: 10 files, 489 insertions, 23 deletions
- **Source of the combined implementation**: branch `claude/friendly-goodall-b7a3eu`

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits |
|-------|-------|----|----|----|---------|
| Phase 5: PR E — Upgrade and initialization | 2 (T056, T053) | 2 | 0 | 0 | `7a5d341ddc`, `948cb5f270`, `449509373b` |
| Review fixes | — | — | — | — | `b14af875b4`, `1886df705c`, `aaa2cd0b96` |

Decisions:

- `trigger_configure_all` holds the display label and HFID configuration locks, always taken in the same order by `template_fingerprint_locks()`, while it does these steps in order:
  - reads the display label and HFID trigger definitions, the branches in scope and the live automations;
  - records the missing fingerprints of both families in one `record_missing` call, which commits;
  - runs `setup_triggers`.
- The first-start seed is `seed_template_fingerprints(db)` in `workflows/initialization.py`. `WorkflowWorkerExecution.initialize` runs it at API server startup, after `setup_task_manager_identifiers` and under both locks, and now takes `database`. T024 asked for the seed inside the flow, but that causes an import cycle (`workers.dependencies` → `services` → `worker` → `initialization`). The combined branch has the same placement.
- The interruption test removes the `display-label-process-jinja2` deployment, so `setup_triggers` raises a `KeyError` after the records commit and before any automation is deleted. No mock is used.
- Assertions that hold only once PR F stops creating the self placeholders and switches the setup flows are moved to PR F and listed in tasks.md Phase 5:
  - no placeholder automation remains after `trigger_configure_all` (T026, T056);
  - the setup flows submit nothing on the unchanged schema (T024, T026, T056).
  This PR checks instead that a placeholder of a branch out of scope survives the interrupted run and is deleted by the retry, and that `TemplateFingerprintPlanner` recomputes nothing for the copied kinds except the kind whose placeholder was deleted by hand.
- `SchemaFingerprints.as_records()` is added. `tests/helpers/template_fingerprint.py` is a shorter copy of the helper of the combined branch.

## Tasks not completed

None for phase 5.

## Local-pass evidence

Environment: local Linux, Python 3.14, Neo4j and the Prefect test server through testcontainers. Commands run from `backend/`.

| Test id | Type | Run command | Passed at (UTC) | Verbatim pass line |
|---------|------|-------------|-----------------|--------------------|
| `tests/component/trigger/test_placeholder_fingerprint_recorder.py::TestGlobalUpgrade::test_interrupted_upgrade_keeps_copied_fingerprints_and_retry_finishes` | component | `uv run pytest tests/component/trigger/test_placeholder_fingerprint_recorder.py tests/component/core/test_initialization.py -v` | 2026-12-17T14:54:50Z | `PASSED` |
| `tests/component/trigger/test_placeholder_fingerprint_recorder.py::TestGlobalUpgrade::test_upgrade_records_each_live_placeholder` | component | same | 2026-12-17T14:54:50Z | `PASSED` |
| `tests/component/trigger/test_placeholder_fingerprint_recorder.py::TestGlobalUpgrade::test_repeated_upgrade_keeps_existing_records` | component | same | 2026-12-17T14:54:50Z | `PASSED` |
| `tests/component/core/test_initialization.py::TestFirstStartTemplateFingerprints::test_first_start_records_every_template_and_next_update_recomputes_nothing` | component | same | 2026-12-17T14:54:50Z | `PASSED` |
| `tests/unit/trigger/test_tasks.py::test_configure_all_reads_template_triggers_under_family_locks` | unit | `uv run pytest tests/unit/trigger tests/unit/workflows tests/unit/services -q` | 2026-12-17T15:05:58Z | `PASSED` |

The component run ended with `11 passed`, and the unit run with `537 passed`. Before the review fixes, the suites of the touched code (`tests/component/trigger/`, `tests/unit/trigger/`, the `template_fingerprint` tests, `tests/component/branch/test_template_fingerprint_cleanup.py`, `tests/unit/workflows`, `tests/unit/services`) ended with `576 passed` at 2026-12-17T14:39:38Z.

Checks that the tests fail when the code is broken:

- with `setup_triggers` before `record_missing`, the interruption test fails with `AssertionError: assert [] == [(Fingerprint...`, because no record exists after the interrupted run;
- when one more automation is deleted before the interruption, the interruption test fails on the exact set of automation names;
- with the reads outside the locks, the unit test fails with `assert {'gather_all_automations'} == {...}`.

## Review findings

Review mode: command (/code-review), at the xhigh level.

| Severity | File | Finding | Handling |
|----------|------|---------|----------|
| high | `backend/infrahub/trigger/tasks.py` | The global upgrade read the display label and HFID trigger definitions and the branches in scope before it took the family locks, so a setup flow for a newer schema could write in between and the forced update then restored the older automations. | Fixed in `b14af875b4`, with a unit test. |
| medium | `backend/infrahub/services/adapters/workflow/worker.py` | The first start and `infrahub upgrade` now wait for the two `configure-action-rules-<family>` locks, which have no TTL and no acquire timeout. If a worker dies while it holds one, both wait forever without a log line. The setup flows already wait on these locks the same way. | Deferred: question for the maintainers. |
| medium | `backend/infrahub/trigger/tasks.py` | Both locks are held during `setup_triggers` for every trigger type, which blocks the display label and HFID setup flows for that whole time. | Deferred. Applying only the two families under the locks changes which automations `setup_triggers` deletes. |
| medium | `backend/infrahub/services/adapters/workflow/worker.py` | The seed runs only on the first start, after `setup_task_manager_identifiers`. If that flow fails, no later start runs the seed or the flow again. | Deferred. The flow already had this limit before this PR. |
| medium | `backend/infrahub/services/adapters/workflow/worker.py` | The seeding of the database and the order of the locks are in the Prefect workflow adapter, which takes `database` only for this. A function in `workflows/initialization.py` called from `server.py` would keep the adapter free of database code. | Deferred: same placement as the combined branch, question for the maintainers. |
| medium | `backend/tests/component/core/test_initialization.py` | The first-start test copied the body of `WorkflowWorkerExecution.initialize` and computed its expected kinds with the API the collector uses. | Fixed in `1886df705c`: the test calls `initialize` (with `_setup_task_manager` replaced by `setup_task_manager_once`) and pins the `TestingFp*` kinds. |
| medium | `backend/tests/component/trigger/test_placeholder_fingerprint_recorder.py` | Subset check on the automation names after the interrupted run. | Fixed in `1886df705c`: exact set. |
| low | `backend/infrahub/trigger/tasks.py` | The automation list is read twice while the locks are held: once for the records and once by `setup_triggers`. | Deferred. |
| low | `backend/infrahub/workflows/initialization.py` | The collector is built from the registry in three places, and both families are collected the same way in each. | Deferred. |
| low | `backend/infrahub/core/template_fingerprint/models.py` | `SchemaFingerprints.as_records` repeats `TemplateFingerprintPlanner._records`. | Deferred. |
| low | `backend/tests/helpers/template_fingerprint.py` | `Any` annotation, and a base class that repeats `TestInfrahubApp`. | Fixed in `1886df705c`. |
| low | `dev/specs/.../tasks.md`, `contracts/fingerprint-store.md`, `research.md` | Missing blank line after a list, and the docs said the workflow worker runs the seed. | Fixed in `aaa2cd0b96`. |

## Autonomous decisions

- The branch `ifc-2167-e` starts from `ifc-2167-d`, as the phase base "D" states.
- The assertions that need PR F are moved to PR F rather than brought here with PR F's changes.
- The lock TTL finding is deferred because giving these locks a TTL also changes the setup flows that take them.

## Questions for the maintainers

- Should the `configure-action-rules-<family>` locks get a TTL or an acquire timeout, now that the first start and `infrahub upgrade` wait on them?
- Should the first-start seed move out of the workflow adapter to a function called from `server.py`?

## Suggested next steps

1. Run `/pre-ci`, then push `ifc-2167-e` and open the PR on `ifc-2167-d`.
2. Answer the two questions above in the review of this PR.

# Implementation report: PR F — Display label and HFID activation

- **Status**: DONE, except the live check T041, which goes to the PR description
- **Branch**: `ifc-2167-f`, stacked on `ifc-2167-e`
- **Base commit**: `94789b4a7a`
- **Head commit**: `a847ed9674` before this report
- **Backend diff**: 14 files, 748 insertions, 179 deletions
- **Source of the combined implementation**: branch `claude/friendly-goodall-b7a3eu`

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits |
|-------|-------|----|----|----|---------|
| Phase 6, part 1: code and tests | T017–T023, T029, T031, the PR F parts of T026 and T030, the assertions that Phase 5 moved to PR F, T037 | 10 | 1 | 0 | `3082ca2a37`, `b101b62633`, `70dd1fce1b` |
| Phase 6, part 2: documentation, changelog and checks | T033, T035, T047, T040, T054 | 5 | 0 | 0 | `379be008dd`, `1b946e1ae8` |
| Review fixes | — | — | — | — | `a847ed9674` |

Decisions:

- Both setup flows follow the order of `contracts/recompute-decision.md`. Under `trigger_configuration_lock`, each flow:
  1. gathers its triggers and runs `setup_triggers`;
  2. builds the collector;
  3. calls `record_missing` with `report.deleted`;
  4. reads the records and builds the plan;
  5. hands the plan to the refresher.
- `TemplateFingerprintRefresher.apply(plan, branch_name, context)` only carries out a plan: it deletes, submits, then upserts. On the combined branch, `refresh()` also read the records and decided.
- The tests of PR E that used only the planner now run the setup flows with a `WorkflowRecorder`.
- A setup flow started for a deleted branch times out while it waits for the schema to converge, refreshes the registry and then submits and writes nothing. The test is named `test_setup_started_for_deleted_branch_writes_no_record`.
- The changelog fragment of this PR is `changelog/+ifc-2167-activation.changed.md`, for display labels and HFIDs only. `events.md` drops only these two families; the computed attribute family is left for PR G.

## Tasks not completed

- T037 (⚠️): `backend/infrahub/computed_attribute/gather.py` still uses `TRIGGER_PLACEHOLDER_FIELD`. PR G removes that use.
- T041: the live scenarios and the SC-005 measurement need a stack built from this branch and the previous release. They go to the PR description.

## Local-pass evidence

Environment: local Linux, Python 3.14, Neo4j and the Prefect test server through testcontainers. Commands run from `backend/`.

| Test id | Type | Run command | Passed at (UTC) | Verbatim pass line |
|---------|------|-------------|-----------------|--------------------|
| `tests/component/display_labels/test_setup.py::TestDisplayLabelSetup::*` | component | `uv run pytest tests/component/display_labels/ tests/component/hfid/ tests/component/trigger/ tests/component/core/test_initialization.py tests/component/branch/test_template_fingerprint_cleanup.py tests/component/core/template_fingerprint/ -v` | 2026-12-17T18:16:19Z | `PASSED` |
| `tests/component/hfid/test_setup.py::TestHFIDSetup::*` | component | same | 2026-12-17T18:16:19Z | `PASSED` |
| `tests/component/display_labels/test_gather.py` (T017 cases) | component | same | 2026-12-17T18:16:19Z | `PASSED` |
| `tests/component/trigger/test_placeholder_fingerprint_recorder.py::TestGlobalUpgrade::*`, including `test_setup_flows_record_the_placeholders_they_delete` | component | same | 2026-12-17T18:16:19Z | `PASSED` |
| `tests/component/core/test_initialization.py::TestFirstStartTemplateFingerprints::test_first_start_records_every_template_and_next_update_recomputes_nothing` | component | same | 2026-12-17T18:16:19Z | `PASSED` |
| `tests/component/branch/test_template_fingerprint_cleanup.py::TestCleanupWithSetupFlow::test_setup_started_for_deleted_branch_writes_no_record` | component | `uv run pytest tests/component/branch/test_template_fingerprint_cleanup.py -v` | 2026-12-17T19:10:27Z | `PASSED [ 75%]` |
| `tests/component/branch/test_template_fingerprint_cleanup.py::TestCleanupWithSetupFlow::test_recreated_branch_with_same_template_is_recomputed` | component | same | 2026-12-17T19:10:27Z | `PASSED [100%]` |

The first run ended with `1 failed, 52 passed`. The failure was the deleted-branch test before its fix, which then passed alone at 2026-12-17T18:23:58Z and again after the review fix at 2026-12-17T19:10:27Z (`4 passed`). The unit suites of trigger, display_labels, hfid, template_fingerprint, workflows, services and event ended with `627 passed` at 2026-12-17T18:30:08Z, and `tests/functional/display_labels tests/functional/hfid` with `3 passed` at 2026-12-17T18:32:19Z.

Checks that the tests fail when the code is broken:

- before the implementation, 17 of the new or changed tests failed for the expected reasons;
- without the carry-over call in both flows, `test_setup_flows_record_the_placeholders_they_delete` fails with `assert 5 == 1` submissions;
- with the refresher writing records before it submits, `TestHFIDSetup::test_failed_submission…` fails.

## Review findings

Review mode: command (/code-review), at the xhigh level.

| Severity | File | Finding | Handling |
|----------|------|---------|----------|
| medium | `backend/infrahub/display_labels/tasks.py`, `backend/infrahub/hfid/tasks.py` | The setup flows copy the placeholder fingerprints after `setup_triggers` has deleted the automations. A failure between the deletion and `record_missing` loses those fingerprints, and the next run recomputes the affected kinds in full. `trigger_configure_all` records before it deletes. | Deferred: the contract and Phase 5 put the report-based copy in the setup flows. Question for the maintainers. The values stay correct; the cost is extra recomputes. |
| medium | `backend/infrahub/core/template_fingerprint/planner.py` | When a branch template goes back to the default-branch template, nothing is submitted, so the values that an earlier recompute wrote on the branch keep the old rendering. | Deferred: spec User Story 2 scenario 5 asks for no submission, and the release before this one behaves the same. Question for the maintainers. |
| medium | `backend/infrahub/display_labels/tasks.py` | For a kind whose template reads a peer of its own kind, the peer automation has the same name as the old placeholder (`<family>::<branch>::X::by::X`). `setup_triggers` updates it in place, so the setup flow does not copy its fingerprint, and the next run recomputes the kind once. | Deferred. The global upgrade reads the live automations and copies it. |
| medium | `backend/infrahub/core/template_fingerprint/refresher.py` | The recomputes are submitted one at a time while the family lock is held. | Deferred: the contract requires submission before the write under the lock. |
| medium | `backend/infrahub/hfid/tasks.py` | The two setup flows repeat about 30 lines of orchestration. | Deferred, as on the combined branch. |
| low | `backend/infrahub/trigger/models.py` | `TriggerSetupReport.modified_triggers_with_type` has no caller. | Fixed in `a847ed9674`. |
| low | `backend/infrahub/display_labels/models.py`, `backend/infrahub/hfid/models.py` | Nothing in the application reads `target_kind` any more; only tests do. | Deferred. |
| low | `backend/infrahub/display_labels/tasks.py` | The collector is built inside the lock because its constructor takes the altered branches, contrary to the component design rule. | Deferred: same shape as PR E. |
| low | `backend/infrahub/core/template_fingerprint/refresher.py` | The plan does not hold its branch, so `apply()` takes `branch_name` separately and nothing checks that the two match. | Deferred. |
| medium | `dev/knowledge/backend/display-labels-and-hfid.md` | Two statements were broader than the code: the carry-over is limited to branches in scope, and a `BranchDeletedEvent` run can still record carried-over fingerprints. | Fixed in `a847ed9674`. |
| low | `backend/tests/component/branch/test_template_fingerprint_cleanup.py` | A failed assertion before the `try` left the deleted branch in the registry for the next tests. | Fixed in `a847ed9674`. |

## Autonomous decisions

- Phase 6 was split into two chunks: code and tests, then documentation, changelog and checks.
- T037 stays partial until PR G, which starts from the integration branch and removes the last use outside the recorder.

## Questions for the maintainers

- Should the setup flows copy the placeholder fingerprints from the live automations before `setup_triggers`, as the global upgrade does, instead of from the deletion report?
- Should a branch whose template goes back to the default-branch template be recomputed?

## Suggested next steps

1. Run `/pre-ci` on `ifc-2167-f`, then open the PR on `ifc-2167-e`.
2. Run T041 on a live stack and record the results in the PR description.
