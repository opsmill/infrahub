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
