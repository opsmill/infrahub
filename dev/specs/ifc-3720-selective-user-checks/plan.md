# Implementation Plan: Run user checks only for the check definitions and members a proposed change affects

**Branch**: `feat-selective-user-checks-ifc-3720` | **Date**: 2026-12-14 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `dev/specs/ifc-3720-selective-user-checks/spec.md`

**Jira**: [IFC-3720](https://opsmill.atlassian.net/browse/IFC-3720) | **Design**: [INFP-506 design document](https://app.notion.com/p/421228b8302581608143cac79873a3bc)

## Summary

Teams that review proposed changes wait for every user check to run on every member of its target
group. This plan makes a proposed change run only the check definitions and members that the branch
affects, using the selection that artifact definitions already use, and keeps a baseline of check
results on the default branch so that later proposed changes can skip unaffected members.

The approach:

- A new branch-local node, `CoreCheckInstance`, stores the last result of each check definition for
  each member (D1, D8). The check's query registers it as a subscriber of its query group through a
  change in the Python SDK (D10).
- Check definitions get a fingerprint and dependency files at import, computed like the generator
  fingerprint plus the timeout (FR-019).
- The proposed change pipeline selects check definitions and members through two components
  extracted from the artifact path, so artifacts and checks share one copy of the selection
  (research R3). A full run deletes the results and validators of what it did not select (FR-006)
  under a lock per proposed change and check definition, the same pattern as artifacts (R2).
- Default-branch runs come from the import (FR-016, FR-017) and from the post-merge selection, which
  gains a third definition kind (R4 to R6).
- Users run a check definition from a Run action or a GraphQL mutation with an explicit permission
  check (FR-020, R12).
- A retry of User checks and a retry of Repository checks run only their own type (FR-023, R13).
- A branch that is not rebased after the upgrade keeps today's behavior until it is rebased, because
  its schema does not have the new node and attributes (R19).

## Technical Context

**Language/Version**: Python 3.14 (backend, SDK); TypeScript 6 and React 19 (frontend)

**Primary Dependencies**: FastAPI, Pydantic 2, Prefect (flows), Neo4j 2026.10, the Infrahub Python
SDK (`python_sdk/` submodule), graphene (GraphQL)

**Storage**: Neo4j. One new node kind, three optional attributes on `CoreCheckDefinition`, one optional
attribute on `CoreStandardCheck`, one field on the held regeneration JSON stored on
`CoreRepository.delivery_held_regeneration` (format 1 to 2)

**Testing**: pytest unit, component and functional tests; Vitest for the frontend; pytest-playwright
E2E tests in `tests/e2e/`

**Target Platform**: Linux server (Docker), task workers running Prefect flows

**Project Type**: web service with a companion SDK and a web frontend

**Performance Goals**: on a 400-member target group where the branch changes one member that is the
root node of the query, one check run instead of 400 (SC-001). Each pipeline run reads the member IDs
and check instances of every check definition, because FR-003 and FR-018 depend on them (R14). Today
the pipeline already loads every member of every check definition, with a prefetch of each member
node, so the new reads are smaller than today's

**Constraints**: never miss an affected member: when the affected members cannot be determined, run
every member (FR-002), and a check instance without a subscription counts as missing (R10). A narrowed
run never deletes a check instance (FR-014). No graph migration; a database from the previous release
loads without errors (FR-025)

**Scale/Scope**: target groups of hundreds to thousands of members; one more node per member and check
definition on each branch where checks run

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|---|---|---|
| I. Schema-Driven Integrity | PASS | All additions go through the core schema definitions; generated files are regenerated (`uv run invoke backend.generate`, `schema.generate-graphqlschema`, `pnpm codegen`). Code that writes the new node or attributes first checks that the branch schema has them (R19). |
| II. Branch-Safe by Default | PASS | `CoreCheckInstance` is `LOCAL`, like `CoreArtifact`; merge behavior is specified in research R1 and tested (a component test that a merge copies no check instance and reports no conflict; quickstart scenario 10). The import attributes of a check definition never produce a merge conflict (R1). Proposed change runs write to the source branch, UI and API runs to the branch the user views. |
| III. Type Safety & Explicit Contracts | PASS | Pydantic models for flow parameters, frozen dataclasses for selection results, a GraphQL contract in [contracts/check-definition-run.graphql](./contracts/check-definition-run.graphql) defined before implementation. The held regeneration format change reads both formats (R6). |
| IV. Test Discipline | PASS | Unit tests for the selection components, the fingerprint and the held regeneration models; component tests for the flows, the merge behavior and a branch that is not rebased; functional tests for the pipeline; the existing E2E suite kept green by the backend pull request. The Vitest and E2E tests for the Run action come with the frontend tasks (R16); until they land, the feature is not complete in the constitution's sense, which Complexity Tracking records. |
| V. Query Performance & Efficiency | PASS | One query for the member IDs of all target groups and one for the check instances of all definitions in each pipeline run. Results are found by `validator__ids` first. Deletions of results and check instances go through one batch per definition, not one call per node. |
| VI. Security & Input Boundaries | PASS | The run mutation checks object permission on `CoreCheckInstance` explicitly, because the GraphQL analyzer does not map a `Run` mutation to a kind (R12). The branch status check comes from the GraphQL middleware, as for every mutation. |
| VII. Simplicity & Maintainability | PASS | No new selection logic and no new setting. The extraction in R3 serves two callers (artifacts and checks) and removes a copy instead of adding one. |

Frontend principles, for the frontend tasks done later: the Run action copies the generator Run button into a new `entities/checks/`
entity with the same layers (`api`, `domain`, `ui`). No new shared component.

Post-design re-check: PASS. The design adds no unjustified complexity; see Complexity Tracking.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3720-selective-user-checks/
├── spec.md
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/
│   ├── check-definition-run.graphql
│   └── internal-interfaces.md
├── checklists/
│   └── requirements.md
└── tasks.md             # Phase 2 output (/speckit-tasks)
```

### Source Code (repository root)

```text
backend/infrahub/
├── checks/                                   # NEW package
│   ├── models.py                             # CheckDefinitionRunSource, CheckDefinitionModel, RequestCheckDefinitionRun
│   ├── instances.py, members.py              # check instance store, member loading
│   └── tasks.py                              # request_check_definition_run, run_check_definitions
├── core/schema/definitions/core/
│   ├── check.py                              # CoreCheckInstance; CoreCheckDefinition attributes, instances
│   └── propose_change_validator.py           # CoreStandardCheck.check_instance_id
├── core/constants/infrahubkind.py            # CHECKINSTANCE
├── core/diff/conflicts_enricher.py           # _IMPORT_COMPUTED_ATTRIBUTES gains the check definition fingerprint
├── core/regeneration/
│   ├── definition_selection.py               # NEW DefinitionChangeSelector
│   ├── member_selection.py                   # NEW MemberSelector, MemberSelection
│   ├── members.py                            # member_run_reason replaces should_render_artifact, run_generator
│   └── models.py                             # MemberRunReason, DEFINITION_MISSING_FINGERPRINT
├── core/merge/
│   ├── selective_regen/models.py             # unions gain the check kind; LoadedDefinition.group_id optional
│   ├── selective_regen/gate.py               # evaluate() with no target group
│   ├── selective_regen/orchestrator.py       # CascadeTerminal(CheckSelector); fingerprint fallback filter
│   ├── selective_regen/definition_selector/  # base.py: follows_repository_fallback, no target group; NEW check_selector.py
│   ├── regeneration_dispatcher.py            # check_runs, _owned, _join_requests, submit_full_regeneration
│   ├── regeneration_barrier.py               # _candidates_by_identifier
│   ├── regeneration_release.py               # check_requests, check_selector
│   └── builder.py                            # wires CheckSelector
├── core/validators/checks_runner.py          # receives run_checks_until_drained, wait_for_check_run
├── git/
│   ├── fingerprint/composer.py               # compose_check_definition
│   ├── integrator.py                         # check closure, fingerprint, import result; sets check.check_instance
│   ├── graphql_queries.py                    # result lookup by check_instance_id, label fallback
│   ├── models.py                             # UserCheckData changes; old trigger models removed
│   ├── tasks.py                              # run_user_check changes; trigger_user_checks flows removed
│   └── writeback/models.py, abandoner.py     # HeldRegeneration format 2, ReleaseLease
├── graphql/
│   ├── mutations/check_definition.py         # NEW CheckDefinitionRequestRun
│   └── schema.py                             # CoreCheckDefinitionRun
├── proposed_change/
│   ├── models.py                             # retry flags; user check request models
│   └── tasks.py                              # retry split; user check pipeline and definition flows
├── workflows/catalogue.py                    # four new workflows, two removed
└── config.py                                 # selective_execution_after_merge description

backend/tests/
├── unit/core/regeneration/                   # selection components, member_run_reason
├── unit/core/merge/                          # CheckSelector, dispatcher, release, barrier, global checks
├── unit/git/writeback/                       # format 1 read as format 2
├── unit/git/fingerprint/                     # check fingerprint inputs
├── component/checks/                         # run flow, check instance lifecycle, FR-014
├── component/core/diff/merge/                # check instances not merged; no conflict on import attributes
├── component/graphql/                        # run mutation, permissions
├── component/proposed_change/                # retry split, cleanup, lock, branch not rebased
└── functional/checks/                        # pipeline selection end to end

python_sdk/infrahub_sdk/checks.py             # check_instance attribute, subscriber registration (separate SDK PR)

frontend/app/src/entities/checks/             # NEW, frontend tasks: api, domain, ui (Run button)
frontend/app/src/entities/nodes/object/ui/object-details/action-buttons/details-buttons.tsx
frontend/app/src/entities/tasks/domain/model/workflow-labels.ts  # labels for the new workflows

tests/e2e/checks/test_check_definition_run.py # NEW, frontend tasks
backend/tests/fixtures/repos/infrahub-demo-edge/initial__main/  # one targeted check with watch

docs/docs/                                     # when a check runs, watch for checks, running a check
dev/knowledge/backend/                         # user checks file; selective-merge-regeneration.md
changelog/                                     # one fragment per user-visible change
```

**Structure Decision**: backend changes sit next to the code they extend. The new `infrahub/checks/`
package holds the branch-level check run, which has no proposed change, as `infrahub/generators/`
holds the generator run. The proposed change flows stay in `proposed_change/tasks.py` next to the
artifact flows they mirror.

### Key implementation notes

- The feature branch is based on `develop` at `728d8d2fc6` (2026-12-14), so it contains #11724 and
  the `python_sdk` pointer `80d5153d` (R2). Bring in `develop` again before each pull request starts.
- Docs changes in `docs/docs/` go through the OpsMill docs writing skill.
- Regenerate the configuration reference after changing the description of
  `selective_execution_after_merge` (`uv run invoke docs.generate`).

## Pull requests

Two pull requests, developed together and merged together, plus frontend tasks for later. A pull
request of about 10,000 lines is acceptable for this feature.

| Pull request | Repository and base | Contains | Requirements | Estimated size |
|---|---|---|---|---|
| SDK | `opsmill/infrahub-sdk-python`, `infrahub-develop` | `InfrahubCheck.check_instance` registers the check instance as a query group subscriber (R10), plus the regenerated SDK protocols and schema files | FR-012 | ~100 lines of code, plus generated files |
| Backend | this repository, `develop` | everything below | FR-001 to FR-019, FR-020 to FR-022 for the GraphQL mutation, FR-023 to FR-025 | ~8,000 lines: ~2,400 production code, ~4,500 tests, ~800 generated files, ~400 docs |

The backend pull request contains, in this order of work:

1. the retry split, including the merge-conflict early return (R13);
2. the extraction of `DefinitionChangeSelector`, `MemberSelector` and `member_run_reason` from the
   artifact path, with no change in behavior (R3);
3. the check instances: schema (`CoreCheckInstance`, the three check definition attributes, the
   conflict exclusion of the fingerprint, `CoreStandardCheck.check_instance_id`), the `python_sdk`
   pointer update, `run_user_check` writing check instances and linking results,
   `REQUEST_CHECK_DEFINITION_RUN` and `TRIGGER_CHECK_DEFINITION_RUN`, the schema check for branches
   that are not rebased (R8, R11, R19);
4. the run mutation `CoreCheckDefinitionRun` with its permission check (R12);
5. the default-branch baseline from the import: fingerprint, dependency files, runs on create, update
   and first fingerprint (R7, R8);
6. the post-merge selection: `CheckSelector`, the selector base changes, held regeneration format 2,
   the fingerprint fallback (R4 to R6);
7. the proposed change selection: the user check pipeline and definition flows, cleanup, the FR-008
   lock, the task log (R14, R15);
8. the regenerated files: core schema, `protocols.py`, `schema/schema.graphql` and the generated
   frontend GraphQL types, which CI requires in the same pull request even though no frontend code
   changes;
9. docs, release notes, the `dev/knowledge/` updates and the changelog fragments.

Integration and merge order:

- The SDK pull request is developed alongside. While both are open, the backend pull request points
  `python_sdk` at the pushed head commit of the SDK branch; a pointer to an unpushed commit breaks
  every other checkout.
- The SDK pull request merges into `infrahub-develop` first. The backend pull request then moves the
  pointer to that merge commit and merges into `develop`.
- One pull request removes the earlier ordering constraints: the fingerprint storage and the
  first-fingerprint run (R18), and the post-merge and proposed change selection, land together.
- #11724 is already on `develop`, which this branch is based on (R2).
- The backend pull request updates `dev/guidelines/checks-pipeline.md` if PR #11868 has added the rule
  "Send `check_type: USER` or `check_type: REPOSITORY`, never both" by then (R13).
- The existing E2E test
  `tests/e2e/proposed-changes/test_proposed_changes_checks.py::TestProposedChangesChecks` expects a
  "User" entry on the Checks tab. After the baseline import, a branch that changes nothing a check
  reads gets no `CoreUserValidator`, and with PR #11868 the "User-defined checks" group appears only
  when a user check runs. The backend pull request adds test data that makes a user check run in that
  test, whether or not PR #11868 has merged, and keeps the E2E suite green.
- The generated SDK files (`python_sdk/infrahub_sdk/protocols.py` and
  `python_sdk/infrahub_sdk/schema/generated/`) change with the new schema, and the `validate-generated`
  CI job checks them, so the SDK pull request also carries them, regenerated each time the backend
  schema changes while both pull requests are open.

Frontend tasks, kept for later and possibly the frontend team. They need the backend pull request
merged, because they use its GraphQL mutation and generated types:

- the Run action on the check definition page, its Vitest tests and the E2E test
  `tests/e2e/checks/test_check_definition_run.py`, with the targeted check added to the
  `infrahub-demo-edge` fixture repository (R16);
- labels in `frontend/app/src/entities/tasks/domain/model/workflow-labels.ts` for the new workflows,
  and removal of the two removed ones (R14);
- in PR #11868's code, if it has merged: `checkTypesRunBy` returns the requested check type alone, and
  the two groups are no longer marked busy together (R13).

Until the frontend tasks land, users run a check definition through the GraphQL mutation only, and
the task list shows the raw names of the new workflows.

Release notes and docs, in the backend pull request:

- Release notes:
  - the first import on the default branch after the upgrade runs every check once;
  - until a repository is imported on the default branch after the upgrade, every merge runs every
    member of its check definitions, because they have no fingerprint yet (R5);
  - add `watch` blocks to check definitions and reimport each repository;
  - the order of steps after the upgrade, in one paragraph: upgrade, let the first import of each
    repository finish on the default branch, then rebase the open branches. A branch that is not
    rebased keeps running every check for every member, and so does a branch rebased before that
    first import (finding 10, R19);
  - the count of the `git-repository-run-user-check` workflow now includes default-branch and UI runs.
- User documentation, in the page that explains when a check runs: a member without a stored result
  (check instance) on the branch always runs, so a check definition runs in a proposed change until
  a run on the branch has created a check instance for each of its members (finding 4, R14).
- User documentation of `CoreCheckDefinitionRun`: the permissions it needs, which are create and
  update on `CoreCheckInstance` for the branch, plus `edit_default_branch` for a run on the default
  branch, which every mutation on the default branch requires; an external CI pipeline's API token
  needs both to run checks on the default branch (finding 6, R12).
- The `dev/knowledge/` updates for checks and post-merge regeneration, because the constitution
  requires architecture changes to update `dev/knowledge/backend/`.

## Findings that disagree with the spec or the sources

Status on 2026-12-14: the owner confirmed the plan's choices in findings 5, 6, 11 and 13, and the spec
now states findings 1, 4, 7, 8 and 10. Finding 12 is withdrawn. A later review of the tasks against
the code led to further owner decisions, listed in [tasks.md](./tasks.md), "Owner decisions", and
carried into the spec, research, data model and contracts.

1. PR #11724 is merged (2026-12-13), not open. The spec's *Behavior compared with other validator
   types* and *Assumptions* call it open (R2).
2. The versioned field is `HeldRegeneration.format: Literal[1]`; `ReleaseLease` has no version and is
   stored inside it (R6).
3. The SDK already supports `watch` on check definitions and the editor warning at the current
   pointer. The SDK pull request needs only the subscriber registration (R7, R10).
4. A member without a check instance makes its check definition run even when the branch changes
   nothing the definition depends on (FR-003, FR-018). Artifact definitions do not do this, and the
   *Behavior compared* section does not list the difference (R14).
5. The spec does not say whether an artifact definition or generator without a fingerprint forces the
   check definitions of its repository after a merge. The plan does not force them (R5).
6. A run through the mutation on the default branch also needs the global permission
   `edit_default_branch`, which every mutation on the default branch requires (R12).
7. Resolved 2026-12-14: FR-007 now applies only to check definitions for which a full run runs at
   least one member; otherwise the validator is deleted, following D6 (R14).
8. `CoreCheckDefinition` also needs `dependencies_complete`, which the shared selection code reads; the
   spec lists dependency files and fingerprint only (R7).
9. The generator Run button has no E2E test to copy; the check E2E test is new, and it needs a
   targeted check in the `infrahub-demo-edge` fixture repository (R16).
10. The spec does not mention branches that are not rebased after the upgrade. Their schema lacks the
    new node and attributes, so the plan keeps today's behavior on them until they are rebased, and the
    release notes ask users to rebase after the first import on the default branch (R19).
11. D3 runs a check definition when it is created or updated through the API, as artifact definitions
    do. The spec (FR-016) runs it only on a repository import on the default branch, and the plan
    follows the spec (R8).
12. Withdrawn. A merge conflict on `dependencies` or `dependencies_complete` means two branches
    changed the file path or `watch` block of the same definition differently, which is a real
    conflict. Only the fingerprint, which includes the commit ID, needs the exclusion (R1).
13. A user check that overrides `collect_data` never registers its subscription; the plan runs its
    members every time and documents the limit (R10).

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
|---|---|---|
| Held regeneration format 2 with a reader for format 1 | A new held field must not be dropped by an older reader without an error | A default field under format 1 loses held check runs without a log; format 2 alone makes stored values unreadable after the upgrade (R6) |
| `follows_repository_fallback` attribute on selectors | FR-004 narrows the fallback for checks while artifact definitions and generators keep it | Filtering by kind inside the generic fallback function puts participant knowledge into it (R5) |
| `check_instance` set on the SDK check after construction | User check classes that override `__init__` would fail on a new constructor argument | A constructor argument breaks those classes at run time (R10) |
| Run action and its E2E test after the backend pull request | The owner asked for one backend pull request and frontend work done separately, possibly by the frontend team | Bundling the UI into the backend pull request mixes reviewers and grows it past the agreed size; the backend is usable through the GraphQL mutation meanwhile |
| Schema guard for branches that are not rebased | The upgrade writes the new schema on the default branch only, and imports and pipelines still run on other branches | Without it, imports and pipelines fail on every branch that is not rebased (R19) |
