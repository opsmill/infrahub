# Implementation Plan: Record template fingerprints in the database instead of placeholder automations

**Branch**: `docs/ifc-2167-fingerprint-delivery` | **Date**: 2026-11-19 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `dev/specs/ifc-2167-placeholder-automations/spec.md`

## Summary

Infrahub stops creating the task manager automations that never run and only hold a template fingerprint: one per kind for display labels and HFIDs, and one per self-targeting Jinja2 computed attribute, on the default branch and on every branch that owns its schema.

- **Display labels and HFIDs**: the fingerprint last applied is recorded in Neo4j as an internal `TemplateFingerprint` vertex keyed by family, branch and kind. The setup flows compare the schema fingerprints with the records, submit the same recomputes as today, and record a fingerprint only after its recompute is submitted, all under the existing per-family lock.
- **Jinja2 computed attributes**: the setup flow already decides from the schema and the `changed_elements` of the event, and reads the automation hash only to compare a branch with the default branch. It now reads that hash from the default branch schema, so no record is needed.
- **Upgrade**: the fingerprints held by the placeholder automations are copied into records before global cleanup in upgrade step 5, or from the deletion report when a schema-event worker runs first, so an unchanged schema triggers no recompute after the upgrade.
- **Branch lifecycle**: branch deletion removes the branch's records; each setup run removes the records of branches that no longer own their schema and of removed kinds or templates.

The design decisions and their sources are in [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.14 (backend only)

**Primary Dependencies**: Prefect (setup flows, automations, `TriggerSetupReport`), Neo4j driver through the `Query` class pattern. No new dependency.

**Storage**: Neo4j. New internal label `TemplateFingerprint` (no edges, not branch-aware, not in the user schema). No graph migration: the label is new and no existing data changes shape. PR A will decide on the recommended non-unique RANGE index on `TemplateFingerprint(branch)` (research Decision 3).

**Testing**: pytest. Unit tests for the decision rules and the carry-over parsing; component tests (testcontainers Neo4j and the Prefect test server) for the repository, the three setup flows with a `WorkflowRecorder`, branch deletion and the carry-over; regression run of `tests/integration_docker/test_computed_attributes.py`. SC-005 is measured on a running instance: the duration of an unchanged schema update before and after the change, on the same schema and branch count, recorded in the PR.

**Target Platform**: Linux server (API server, task workers, `infrahub upgrade` CLI)

**Project Type**: Web application backend (monorepo `backend/` + `frontend/app/`). No frontend change.

**Performance Goals**: An unchanged schema update takes no longer than today (SC-005). The setup flows replace the reading and comparison of K × (B + 1) placeholder automations per family with one Neo4j read and at most one delete and one write per flow run.

**Constraints**: Same recompute submissions as the current release (FR-012, SC-002); record after submission (FR-006); no lost change under concurrent schema updates (FR-007); records invisible to API and UI (FR-011); downgrade not supported (spec Assumptions).

**Scale/Scope**: The instance in INFP-441 reached 11,000 automations. Records are bounded by (kinds with a display label + kinds with an HFID) × (branches owning their schema + 1). Code touched: `display_labels/`, `hfid/`, `computed_attribute/` (gather and setup flow), `trigger/tasks.py`, `workflows/initialization.py`, `core/branch/data_deleter.py`, and a new `core/template_fingerprint/` package.

No item is marked NEEDS CLARIFICATION: each open point is resolved in research.md.

## Constitution Check

*GATE: evaluated against `.specify/memory/constitution.md` v1.0.0 before Phase 0 and again after Phase 1.*

- **I. Schema-Driven Integrity**: PASS with a note. `TemplateFingerprint` is internal bookkeeping, not infrastructure data, and follows the existing internal vertices that live outside the user schema and are written through a repository (the schema change records and the diff vertices). No generated file changes.
- **II. Branch-Safe by Default**: PASS with a justified deviation. The records are scoped to a branch by a property, like `DiffRoot.diff_branch`, and every query filters on family and, where relevant, branch. Branch deletion and the loss of a branch's own schema are handled explicitly (FR-008, research Decision 10). The records are hard-deleted and have no temporal history; see Complexity Tracking.
- **III. Type Safety & Explicit Contracts**: PASS. Frozen dataclasses for keys, records and the decision; query results through `get_data()`; typed repository methods ([contracts/fingerprint-store.md](./contracts/fingerprint-store.md)). No GraphQL or REST contract changes.
- **IV. Test Discipline**: PASS. Unit tests for the pure decision and parser; component tests for the repository and the setup flows with recorded submissions; the existing integration Docker suite for computed attributes runs as a regression. No E2E test: there is no user-facing UI change (the only visible effect is the automation count in the task manager, checked in a component test and in [quickstart.md](./quickstart.md)).
- **V. Query Performance & Efficiency**: PASS. Parameterized queries; bulk `UNWIND` writes and deletes by condition (no N+1); reads return three properties. The [benchmark](./performance.md) covers reads, deletes and writes. PR A will review the branch index recommendation.
- **VI. Security & Input Boundaries**: PASS. No new API surface. Values written come from the schema registry and from automation names and descriptions written by Infrahub; all bound as parameters.
- **VII. Simplicity & Maintainability**: PASS. Follows the repository pattern of the schema change records; the decision component serves two callers (display labels and HFIDs); no fingerprint store for computed attributes because nothing would read it; no new dependency.

**Result (before Phase 0)**: PASS, one deviation recorded in Complexity Tracking.

**Re-check after Phase 1**: PASS. The data model and contracts add no API surface, no schema change visible to users, no graph migration. The deviation in Complexity Tracking is unchanged.

## Notes on the spec

The spec was amended after review, so it now records fingerprints for display labels and HFIDs only (research Decision 1), and SC-002 lists the cases in which an extra recompute is allowed. One point of timing remains:

| Spec item | Plan | Reason |
|---|---|---|
| User Story 3 scenario 4: a kind without a placeholder is recomputed after the upgrade | Recomputed at the first schema update after the upgrade. Today `infrahub upgrade` recreates a missing automation without a recompute | Research Decision 8 |

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-2167-placeholder-automations/
├── plan.md                         # This file
├── research.md                     # Phase 0: decisions and their sources
├── data-model.md                   # Phase 1: TemplateFingerprint and in-memory values
├── quickstart.md                   # Phase 1: validation scenarios
├── contracts/
│   ├── recompute-decision.md       # Decision rules and order of execution in the setup flows
│   └── fingerprint-store.md        # Repository, collector, carry-over, first-start seed
├── checklists/
│   └── requirements.md             # From /speckit-specify
└── tasks.md                        # Phase 2 (/speckit-tasks, not created here)
```

### Source Code (repository root)

```text
backend/infrahub/
├── core/template_fingerprint/              # NEW package
│   ├── __init__.py
│   ├── constants.py                        # TEMPLATE_FINGERPRINT_LABEL
│   ├── models.py                           # TemplateFamily, frozen dataclasses
│   ├── repository.py                       # TemplateFingerprintRepository
│   ├── collector.py                        # schema fingerprints per family and branch in scope
│   ├── planner.py                          # pure recompute plan (contracts/recompute-decision.md)
│   └── refresher.py                        # apply a plan: delete records, submit recomputes, record
├── core/query/template_fingerprint.py      # NEW: get, upsert, insert-missing, delete, delete-branch queries
├── core/branch/data_deleter.py             # BranchDataDeleter: delete the branch's records
├── trigger/
│   ├── placeholder_fingerprint_recorder.py # NEW: parse eligible placeholder automations into records
│   ├── constants.py                        # TRIGGER_PLACEHOLDER_FIELD kept: the carry-over matches on it
│   ├── configurator.py                     # NEW: TriggerConfigurator: under both family locks, commit both families from live automations before setup_triggers
│   ├── template_trigger_gatherer.py        # NEW: TemplateTriggerGatherer: display label and HFID trigger definitions
│   ├── automation_store.py                 # NEW: PrefectAutomationStore: read and configure the task manager automations
│   └── tasks.py                            # trigger_configure_all: builds TriggerConfigurator
├── schema/storage/branches.py              # NEW: RegistrySchemaBranches: the schema branches in scope, from the registry
├── schema/storage/refresher.py             # NEW: RegistryBranchRefresher: bring the branches of the registry up to the database
├── schema/storage/loader.py                # NEW: StoredSchemaLoader: load the stored schemas, return the schema branches in scope
├── core/template_fingerprint/seeder.py     # NEW: TemplateFingerprintSeeder: first-start seed
├── services/adapters/workflow/task_manager_setup.py # NEW: PrefectTaskManagerSetup: task manager and identifier setup
├── services/adapters/workflow/initializer.py # NEW: TaskManagerInitializer: initial setup, identifiers and seed under both family locks
├── services/adapters/workflow/worker.py    # builds TaskManagerInitializer
├── display_labels/
│   ├── models.py                           # stop emitting the self-targeting placeholder definitions
│   └── tasks.py                            # display_labels_setup_jinja2: lock, carry-over, decision, submit, record
├── hfid/
│   ├── models.py                           # same as display_labels/models.py
│   └── tasks.py                            # hfid_setup: same as display_labels/tasks.py
└── computed_attribute/
    ├── gather.py                           # skip targets_self trigger nodes instead of neutralizing them
    └── tasks.py                            # computed_attribute_setup_jinja2: candidates and default-branch hash from the schema

backend/tests/
├── unit/core/template_fingerprint/         # NEW: decision table, collector on schema fixtures
├── unit/trigger/test_placeholder_fingerprint_recorder.py # NEW: name and description parsing
├── component/core/template_fingerprint/    # NEW: repository queries on Neo4j
├── component/display_labels/               # update test_gather.py; NEW setup-flow test with WorkflowRecorder
├── component/hfid/                         # NEW: setup-flow test with WorkflowRecorder
├── component/computed_attribute/           # update test_scoped_recompute_jinja2.py and test_gather.py; branch skip test
├── component/trigger/                      # NEW: placeholder fingerprint recording on Neo4j; the upgrade sequence on the Prefect test server (PR E)
├── component/branch/                       # NEW: branch deletion removes the records; no record is written for a deleted branch
└── functional/computed_attributes/test_local_computation.py   # replace the placeholder-field assertions

dev/knowledge/backend/
├── display-labels-and-hfid.md              # "Async Backfill After Schema Changes": records instead of automations
├── computed-attributes.md                  # "Self-Targeting Filter": no automation for self-targeting nodes
└── events.md                               # "Branch scoping of automations": placeholder families removed

changelog/                                  # Towncrier fragments for F and G
```

**Structure Decision**: Backend only. Persistence and the pure decision live in a new `core/template_fingerprint/` package with its queries in `core/query/`, following `core/preferences/` and `core/query/preference.py`, because the branch deleter in `core/branch/` uses the repository. The carry-over lives in `trigger/` because it reads task manager automations. The three setup flows keep their place and delegate to these components; collaborators are built at the top of each flow and passed in (`.agents/rules/backend-component-design.md`).

## Pull request delivery

A through F form one stack. Review each PR against its immediate predecessor. A and G target `develop`; G can merge independently at any point. Each PR carries its own tests. A–E prepare internal storage and upgrade compatibility. F and G each include a Towncrier fragment describing the automations that disappear from the task manager when that PR lands.

| Spec Kit phase | PR | Base | Scope |
|---|---|---|---|
| 1 | A · Fingerprint storage | `develop` | Add the record model, Cypher queries, repository and repository tests. Include the branch index proposal and its benchmark evidence in this review. |
| 2 | B · Branch cleanup | A | Remove records when their branch is deleted and test cleanup, including a resumed deletion. |
| 3 | C · Recompute decision | B | Collect schema fingerprints and test the pure decision for each family and branch. |
| 4 | D · Legacy placeholder reader | C | Parse legacy display label and HFID placeholders and insert missing records idempotently. Test rejection of peer triggers with similar names. |
| 5 | E · Upgrade and initialization | D | Copy existing fingerprints before global setup deletes placeholders. Seed missing records on first start. Hold the family lock through commit and cover interrupted and repeated setup. |
| 6 | F · Display label and HFID activation | E | Switch both families to the new decision and retire their self placeholders. Include worker carry-over from the deletion report before deciding a recompute, peer-trigger coverage and the family documentation. |
| 7 | G · Jinja2 computed attributes | `develop` | Build candidates from the event branch schema, retain changed-element scoping and peer triggers, and document the independent change. |

Ship E before activating F. A worker can process a schema event before the global upgrade step, so its recovery path ships in F alongside the gatherer change that removes the placeholders.

## Risks

| Risk | Effect | Mitigation |
|---|---|---|
| A worker on the new release runs a setup flow while another worker still runs the old release during a rolling upgrade | The old worker recreates placeholder automations that the new one deletes | Upgrades already require all workers on the same release; the carry-over and the deletion are idempotent, so the state converges at the next setup run |
| The carry-over misparses an automation | A missing record, so one extra recompute for that kind | Parsing is unit-tested on names with `/` and `-` in the branch name; an automation that fails a check is skipped, never recorded with a wrong value |
| The lock is now held during submissions | A second setup flow for the same family waits longer | Submitting creates flow runs only; the number of submissions per event is unchanged |
| A record is left for a deleted branch if the branch deleter fails after the records step | Stale records | The deleter is retried as a whole; the setup flows also delete records of branches out of scope |
| A setup flow whose worker registry still holds a deleted branch writes records for it after the branch deleter ran | A new branch with the same name and the same template skips its recompute (User Story 4 scenario 2) | `upsert` and `insert_missing` write a record only when a `Branch` vertex with that name exists, checked in the same query; covered by a component test |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Principle II: hard delete and no temporal history for `TemplateFingerprint` | A record describes which fingerprint was last applied by a background process; there is no past state that a user or a query needs to read, and the records must disappear with their branch (SC-004) | Branch-aware, soft-deleted nodes would need edges to the branch graph, would appear in diffs and merges, and would need to be in the user schema, which FR-011 forbids. `Preference` and `DiffRoot` use the same hard-delete approach |

### Revision: Implementation Sync 2026-12-14

Split delivery into six stacked PRs for display labels and HFIDs and one independent Jinja2 PR.
