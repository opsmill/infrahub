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

# Implementation report: PR G — Jinja2 computed attributes

- **Status**: DONE
- **Branch**: `ifc-2167-g`, based on the integration branch `pmi-ifc-2167-placeholder-automations`, independent of PRs C to F, as the phase base "Release base" states
- **Base commit**: `d9c9affba1`
- **Head commit**: `b342a295b2` before the last update of this report
- **Backend diff**: 8 files, 486 insertions, 118 deletions
- **Source of the combined implementation**: branch `claude/friendly-goodall-b7a3eu`

## Chunk-by-chunk ledger

| Chunk | Tasks | ✅ | ⚠️ | ❌ | Commits |
|-------|-------|----|----|----|---------|
| Phase 7: PR G — Jinja2 computed attributes | 2 (T055, T048) | 2 | 0 | 0 | `9cec3c1018`, `c44275fbf5`, `af5058e7c6`, `fe6482f38d` |

The review fixes are part of the commits they amend, except the fix of the comparison with the default-branch template, which is `b342a295b2`.

Decisions:

- No code on this base depends on PRs C to F, so the computed attribute part of the combined branch applied without adaptation. The sentence about carry-over and stored fingerprints in `computed-attributes.md` was left out, because that code arrives with PRs D and F.
- `events.md` drops only the Jinja2 computed attribute family. PR F drops the display label and HFID families.
- The changelog fragment is `changelog/+ifc-2167-jinja2.changed.md`.

## Tasks not completed

None for phase 7.

## Local-pass evidence

Environment: local Linux for the runs of 2026-12-17 and local macOS for the runs of 2026-12-22 and 2026-12-23, Python 3.14, Docker with testcontainers. Commands run from `backend/` unless stated.

| Test id | Type | Run command | Passed at (UTC) | Verbatim pass line |
|---------|------|-------------|-----------------|--------------------|
| `tests/component/computed_attribute/test_gather.py::test_gather_trigger_computed_attribute_jinja2_skips_template_reading_only_its_node` | component | `uv run pytest tests/component/computed_attribute/test_placeholder_removal.py tests/component/computed_attribute/test_scoped_recompute_jinja2.py tests/component/computed_attribute/test_gather.py tests/functional/computed_attributes/test_local_computation.py -v` | 2026-12-17T20:13:35Z | `PASSED` |
| `tests/component/computed_attribute/test_gather.py::test_gather_trigger_computed_attribute_jinja2_different_branch` | component | same | 2026-12-17T20:13:35Z | `PASSED` |
| `tests/component/computed_attribute/test_scoped_recompute_jinja2.py::TestScopedRecomputeJinja2::test_deleted_branch_event_submits_nothing` | component | same | 2026-12-17T20:13:35Z | `PASSED` |
| `tests/component/computed_attribute/test_scoped_recompute_jinja2.py::TestScopedRecomputeJinja2::test_branch_not_owning_its_schema_submits_nothing` | component | same | 2026-12-17T20:13:35Z | `PASSED` |
| `tests/component/computed_attribute/test_scoped_recompute_jinja2.py::TestScopedRecomputeJinja2::test_diverging_branch_submits_only_attributes_whose_template_differs` | component | same | 2026-12-17T20:13:35Z | `PASSED` |
| `tests/component/computed_attribute/test_scoped_recompute_jinja2.py::TestScopedRecomputeJinja2::test_scoped_recompute_on_branch_owning_its_schema` (3 cases) | component | `uv run pytest tests/component/computed_attribute` in two parallel runs | 2026-12-23T16:36:05Z | `36 passed` and `31 passed` |
| `tests/functional/computed_attributes/test_branch_schema_change.py` (2 tests) | functional | `uv run pytest tests/functional/computed_attributes` | 2026-12-23T16:36:05Z | `15 passed` |
| `tests/component/computed_attribute/test_placeholder_removal.py::TestPlaceholderRemoval::test_setup_deletes_placeholder_and_keeps_peer_automation` | component | `uv run pytest tests/component/computed_attribute/test_placeholder_removal.py "tests/functional/computed_attributes/test_local_computation.py::TestJinja2ComputedAttributeWithRelationship::test_remote_trigger_preserves_real_fields" -v` | 2026-12-17T20:20:30Z | `PASSED [ 50%]` |
| `tests/functional/computed_attributes/test_local_computation.py::TestJinja2ComputedAttributeWithRelationship::test_remote_trigger_preserves_real_fields` | functional | same | 2026-12-17T20:20:30Z | `PASSED [100%]` |
| `tests/functional/computed_attributes/test_local_computation.py::TestJinja2ComputedAttributeWithRelationship::test_self_targeting_trigger_is_not_gathered` | functional | the four-file command above | 2026-12-17T20:13:35Z | `PASSED` |

The four-file run ended with `30 passed` on 2026-12-17. On 2026-12-22:

- the four-file run on `fe6482f38d` ended with `32 passed` at 2026-12-22T14:33:59Z;
- the unit tests of `computed_attribute`, `trigger` and `core/schema_branch_computed` ended with `170 passed` at 2026-12-22T14:34:05Z;
- on `9cec3c1018` alone, `test_scoped_recompute_jinja2.py`, `test_gather.py` and `test_local_computation.py` ended with `31 passed` at 2026-12-22T14:49:30Z.

Before the review fixes:

- `uv run pytest tests/component/computed_attribute tests/functional/computed_attributes -q` ended with `77 passed` at 2026-12-17T19:49:46Z;
- the unit tests of `computed_attribute`, `trigger` and `core/schema_branch_computed` ended with `170 passed` at 2026-12-17T19:29:09Z;
- T039, `uv run pytest backend/tests/integration_docker/test_computed_attributes.py` from the repository root, on an image built from this branch with `uv run invoke dev.build`, ended with `12 passed` at 2026-12-17T19:55:45Z.

Checks that the tests fail when the code is broken:

- before the code change, the two `test_gather.py` tests, `test_self_targeting_trigger_is_not_gathered` and `test_placeholder_removal.py` failed, because they found self-targeting triggers or automations;
- without the deleted-branch check, `test_deleted_branch_event_submits_nothing` fails with three attributes submitted;
- with the default-branch comparison forced to "differs", `test_diverging_branch_submits_only_attributes_whose_template_differs` fails;
- with a kind or an attribute missing from the default branch reported as identical, the case of `test_scoped_recompute_on_branch_owning_its_schema` without a change set fails with nothing submitted;
- without the fix of the comparison, the two cases of that test with a change set and both tests of `test_branch_schema_change.py` fail, because the stored values keep the previous rendering.

`test_branch_not_owning_its_schema_submits_nothing` and the other new cases of `test_scoped_recompute_jinja2.py`, except the two with a change set on a branch, also pass on the old code: they protect existing behavior. The first one also passes without the schema ownership check, because the comparison with the default-branch template skips the same attributes.

## Review findings

Review mode: command (/code-review), at the xhigh level. A second review at the same level on 2026-12-22, before the commits were regrouped, reported no important findings.

| Severity | File | Finding | Handling |
|----------|------|---------|----------|
| medium | `changelog/+ifc-2167-jinja2.changed.md` | The fragment limited the removal to attributes that read only their own node, while the code removes the own-kind automation of every Jinja2 computed attribute. | Fixed in `c44275fbf5`. |
| medium | `dev/knowledge/backend/computed-attributes.md` | The doc said optional cross-node attributes are computed through `NodeCreatedEvent`, described the change itself, left out the deletion by `trigger_configure_all` and named `ComputedAttrJinja2TriggerDefinition.targets_self` as the filter. | Fixed in `af5058e7c6`: creation runs inline for every Jinja2 computed attribute, and both reconciles are described. The unused property and the test filter that used it were removed in `c44275fbf5`. |
| medium | `backend/infrahub/computed_attribute/gather.py` | A template that reads a peer of its own kind (for example `parent__name__value`) has no automation, so changing the parent does not recompute the other nodes. | Documented as a limit in `computed-attributes.md` and `events.md`. The gather is unchanged: the placeholder of the previous release never ran either. |
| medium | `backend/tests/component/computed_attribute/test_placeholder_removal.py` | The test left automations on the Prefect server that other tests on the worker share. | Fixed in `c44275fbf5`: a teardown restores the automations. |
| medium | `backend/infrahub/computed_attribute/tasks.py` | When a branch template goes back to the default-branch template, nothing is submitted, so the values that an earlier recompute wrote on the branch keep the old rendering. | Fixed in `b342a295b2`. |
| medium | `backend/infrahub/computed_attribute/tasks.py` | The comparison with the default-branch template drops attributes that `RecomputeScoper` selected for a change to a field they read. | Fixed in `b342a295b2`. The spec (User Story 2 scenario 5, FR-005, SC-002) and research Decision 1 describe the new behavior. |
| medium | `backend/tests/component/computed_attribute/test_scoped_recompute_jinja2.py` | `test_branch_not_owning_its_schema_submits_nothing` passes without the schema ownership check. | Deferred: no schema that the check alone rejects exists, as noted above. |
| medium | `backend/tests/component/computed_attribute/test_gather.py` | The rewritten test no longer checks that the default-branch automation excludes the altered branches. | Deferred. |
| low | `backend/infrahub/computed_attribute/tasks.py` | The deleted-branch check ran after the schema was read. | Fixed in `9cec3c1018`. |
| low | `backend/infrahub/computed_attribute/tasks.py` | Two schema lookups per candidate. | Fixed in `9cec3c1018`. |
| low | `backend/infrahub/computed_attribute/gather.py` | A comment named another part of the code. | Fixed in `c44275fbf5`. |
| low | `backend/infrahub/computed_attribute/tasks.py` | The `targets_self` filter of the candidates is always true. | Deferred. |
| low | `backend/infrahub/hfid/models.py` | Display labels and HFIDs still use placeholder automations. | Out of scope: PR F changes them. |

## Autonomous decisions

- The user chose the integration branch as the base of PR G.
- The gather keeps skipping self-targeting trigger nodes that read a peer of the same kind. The limit is documented instead of creating a new automation.

## Questions for the maintainers

- Should a template that reads a peer of its own kind get an automation, so that changing the peer recomputes the nodes that read it?

## Suggested next steps

1. Run `/pre-ci` on `ifc-2167-g`, then open the PR on `pmi-ifc-2167-placeholder-automations`.
2. Decide the deferred test findings in the review of the PR.
