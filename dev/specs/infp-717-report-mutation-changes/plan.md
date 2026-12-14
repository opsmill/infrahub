# Implementation Plan: Report What a Mutation Changed

**Branch**: `feat-mutation-idempotency-markers-ifc-3721` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/infp-717-report-mutation-changes/spec.md`. Design document (status Approved): [INFP-717 · Report what a mutation changed](https://app.notion.com/p/opsmill/INFP-717-Report-what-a-mutation-changed-421228b8302581b9b599e26d2d227a4c). The spec applies where the two differ.

## Summary

Automation authors cannot tell from a mutation response whether the request changed anything, or which other nodes it changed. Each node mutation and relationship mutation already builds a list of events for the nodes it changed, then sends them in the background and discards the list.

The plan:

- Both mutation paths build their events, send them, and keep them for the report, as three separate steps.
- A pure component, `AffectedNodesBuilder`, turns those events into one entry per node.
- A component, `MutationReporter`, assembles `action` and `affected_nodes` from what the mutation passes it, setting each one only when the request selects it. The mutation copies the report onto its payload.
- The SDK adds `report_changes`, which selects the two fields and returns `SaveResult` or `DeleteResult`.

No query is added, because the events are built today whether or not a client selects the fields. A request that selects neither field does no work for the report (FR-007).

Two research findings changed the expected behavior (details in [research.md](research.md)):

- A node removed by cascade delete carries its stored HFID, not null, when its kind defines one (R2). The spec's edge case and the FR-004 test now say so.
- One node can have a created event and an updated event in the same request, so the entry keeps the strongest action (DELETED, then CREATED, then UPDATED) instead of the first one (R3).

## Technical Context

**Language/Version**: Python 3.14 (backend), Python 3.10 to 3.13 (SDK)

**Primary Dependencies**: graphene and graphql-core (backend GraphQL), Pydantic 2, httpx (SDK). No new dependency.

**Storage**: Neo4j. Nothing new is stored.

**Testing**: pytest component tests with testcontainers (backend); SDK unit tests; backend functional tests that run the `python_sdk` submodule's SDK through the in-process client of `TestInfrahubApp` against this branch's server; one SDK integration test on `infrahub-testcontainers` against an older released image (SC-005); mypy and ty for the overloads. SDK integration tests that need the new fields can run only after Infrahub 1.13.0 ships, so they are not part of this work.

**Target Platform**: Infrahub API server; SDK on Linux, macOS and Windows

**Project Type**: web service plus client library

**Performance Goals**: no extra database query per mutation (FR-007, SC-004); `action` is set and `affected_nodes` is built only when the request selects them (FR-007)

**Constraints**:

- A request without the new fields gets today's response.
- The list has no size limit.
- The SDK does not read the server version.

**Scale/Scope**: six payloads gain `affected_nodes`, eight gain `action` (create, update, upsert for every kind, `RelationshipAdd`, `RelationshipRemove`, and the three override mutations); four SDK methods in two classes

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | How |
|-----------|--------|-----|
| I. Schema-Driven Integrity | Pass | No data or node schema change. `schema/schema.graphql` and the frontend types are regenerated. |
| II. Branch-Safe | Pass | The list comes from the events of the request's branch. Nothing is stored, so merge is unaffected. |
| III. Type Safety and Contracts | Pass | Contracts in [contracts/](contracts/) before implementation. `AffectedNode` is a frozen dataclass; SDK results are Pydantic models; overloads type the return value. |
| IV. Test Discipline | Pass, with one exception | Component tests for each mutation, SDK unit tests, backend functional tests through the in-process SDK client, and one SDK integration test against an older server. No E2E test: the web interface does not change. The constitution asks for E2E tests for user-facing features; the user-facing surface here is the API and SDK, which the component, functional and SDK tests cover. |
| V. Query Performance | Pass | No query added; SC-004 test compares query counters by name. The report is computed only for the fields a request selects. |
| VI. Security | Pass | No authentication or authorization change. The list reports every node the request changed and adds no permission check, so it adds no work (research R9). |
| VII. Simplicity | Pass | Two new components: `AffectedNodesBuilder`, and `MutationReporter`, which every mutation in scope calls instead of repeating the selection and report logic. One `Protocol`, `AffectedNodesSource`, because the reporter's unit tests use a recording double. No client setting, no version check. |

Post-design re-check: unchanged. `MutationReporter` replaces branching that would otherwise repeat in six mutations (research R1).

## Decisions Requested for This Plan

### Delivery and the SDK result

All three parts are implemented in one run, with one pull request per repository, so no merged build holds Part 1 without Part 3 (research R5).

- `SaveResult` and `DeleteResult` have their final type from the start: `affected_nodes: list[AffectedNode]`.
- The GraphQL field stays nullable. Null means the request built no events, which happens only for internal code without an account session.
- The SDK raises an error when a server returns null for `affected_nodes` with `report_changes=True`, instead of reading it as an empty list, which means "no other node changed".

### SC-002: capturing the events of one request

A test helper runs one mutation with a new `MemoryInfrahubEvent` adapter, runs the request's background tasks, and returns the response and the captured events. A second helper derives the expected set of `(id, action)` pairs from the events with its own implementation of the FR-003 rules. Each test asserts that the response set equals the derived set, and pins the literal expected set for its scenario. Research R6.

### SC-004: measuring the number of database queries

Each mutation in scope runs on `CountingInfrahubDatabase` (`backend/tests/helpers/db_query_counter.py`) twice, on identical new data, without and with the new fields. The test asserts that the two `Counter`s of query names are equal. During implementation the same test body, without the new fields, runs once on the parent commit, and the PR description records that its counter equals the feature branch's. Research R7.

## Design

### Backend

1. **`backend/infrahub/events/affected_nodes.py`** (new): `AffectedNode`, the `AffectedNodesSource` protocol and `AffectedNodesBuilder` ([data-model.md](data-model.md)). Unit-tested with constructed events, no database.
2. **`backend/infrahub/graphql/mutations/report.py`** (new): `SelectedReportFields` and the pure function `selected_report_fields`; `RequestedNodeOutcome`, `MutationReport` and `MutationReporter` (research R1). Unit-tested with a recording `AffectedNodesSource`, no database.
3. **`backend/infrahub/graphql/types/mutation_report.py`** (new): graphene `InfrahubNodeMutationAction` enum, `InfrahubAffectedNode` type, and the mapping from `MutationReport` to the payload values.
4. **`backend/infrahub/graphql/manager.py`**: `generate_graphql_mutation_create` (also used for Upsert), `generate_graphql_mutation_update` and `generate_graphql_mutation_delete` add the new fields to the payload attributes.
5. **`backend/infrahub/graphql/mutations/main.py`**: `build_node_mutation_events` returns `list[InfrahubEvent] | None`; `emit_node_mutation_events` keeps its signature and becomes build, then send; `InfrahubMutationMixin.mutate` builds, sends, and copies the report from `MutationReporter` onto the payload.
6. **`backend/infrahub/graphql/mutations/relationship.py`**: event building in `RelationshipAdd` and `RelationshipRemove` moves into one function per mutation that returns the events; the mutation sends them, then copies the report from `MutationReporter`. For `members` and `member_of_groups`, when `affected_nodes` is selected, the source changelog takes the HFID the loaded source node holds and is passed as a known changelog for the source entry's labels (research R3).
7. **`display_label.py`, `hfid.py`, `computed_attribute.py`**: set `action` through `MutationReporter`, with no events.
8. **`backend/infrahub/graphql/mutations/resource_manager/ip_pools.py`**: no change; it keeps calling `emit_node_mutation_events`. No field.
9. **`backend/infrahub/graphql/mutations/ipam.py`**: no change. IP prefix and IP address mutations go through `InfrahubMutationMixin.mutate`, so they get both fields, and the list reports their events as they are today; the gaps in those events are a known limitation (research R10).

### SDK (`python_sdk`, branch `infrahub-develop`)

- New module `infrahub_sdk/node/mutation_result.py` with `NodeMutationAction`, `AffectedNode`, `MutationResult`, `SaveResult`, `DeleteResult` ([contracts/sdk.md](contracts/sdk.md)).
- `InfrahubNode` and `InfrahubNodeSync`: overloads and the `report_changes` parameter on `save`, `create`, `update`, `delete`; the mutation query adds the new fields only when it is `True`; `_process_mutation_result` builds the result.
- `infrahub_sdk/protocols_base.py`: the same overloads on `save`, `create`, `update` and `delete` of the asynchronous and synchronous node protocols, so a caller typed through `client.get(kind=SomeProtocol)` can pass `report_changes`.

### Documentation

- `docs/`: the `report_changes` parameter and the GraphQL fields, with the FR-014 points (minimum version 1.13.0, no size limit, no promised order, asynchronous changes not reported, an unchanged save still sends the node). Written with the `opsmill-docs-writing-infrahub-docs` skill.
- SDK documentation in `python_sdk/docs/docs/python-sdk/`: `guides/create_update_delete.mdx` for `report_changes` and the results, `guides/batch.mdx` for results from a batch, and the reference page `sdk_ref/infrahub_sdk/node/node.mdx`, regenerated with `uv run invoke docs-generate` in the SDK repository.
- `dev/knowledge/backend/events.md` and `mutations.md`: the events are returned to the mutation and turned into `affected_nodes`; the precedence rule; that group membership events are derived in node mutations too.
- Towncrier fragments in both repositories.

## Delivery

The work runs in one `/speckit-opsmill-implement` run and produces two pull requests:

- one in [opsmill/infrahub-sdk-python](https://github.com/opsmill/infrahub-sdk-python), targeting `infrahub-develop`, which merges first;
- one in this repository, which holds Parts 1 to 3 and updates the `python_sdk` pointer to the merged SDK commit.

The parts set the order of work within the run:

| Part | Server | SDK | Tests |
|------|--------|-----|-------|
| 1 | whole GraphQL contract; `action` on eight payloads; `build_node_mutation_events` and the relationship mutations return their events; `AffectedNodesBuilder` and `MutationReporter` with unit tests | `report_changes`, overloads, `SaveResult`, `DeleteResult`, error on a null `affected_nodes` | `action` (FR-001, FR-002), FR-006, FR-008, SC-003, SC-004, SDK request equality (FR-010), overload type test (FR-009), SC-005 against an older server image |
| 2 | `affected_nodes` on delete | none | User Story 2, SC-002 for delete, R2 labels |
| 3 | `affected_nodes` on create, update, upsert, `RelationshipAdd`, `RelationshipRemove` | none | User Story 3, SC-002 for each mutation, SC-001, FR-013, documentation |

Until Part 3 is done on the working branch, `affected_nodes` returns null on the payloads whose part has not landed, so the SDK tests that read the list run after Part 3.

SC-005 needs an Infrahub image older than the minimum version: the SDK integration test starts the latest released image older than 1.13.0 with `infrahub-testcontainers`, pinned in the test class so it stays older after 1.13.0 ships, saves with `report_changes=True`, asserts the GraphQL validation error, and reads that no node was written.

## Project Structure

### Documentation (this feature)

```text
dev/specs/infp-717-report-mutation-changes/
├── spec.md
├── plan.md              # this file
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── graphql.md
│   └── sdk.md
├── checklists/
└── tasks.md             # created by /speckit-tasks
```

### Source Code (repository root)

```text
backend/infrahub/
├── events/affected_nodes.py                       # new
├── graphql/types/mutation_report.py               # new, GraphQL types and mapping
├── graphql/manager.py                             # payload fields
└── graphql/mutations/
    ├── report.py                                  # new, selection and MutationReporter
    ├── main.py                                    # build, send, report
    ├── relationship.py                            # build, send, report
    └── display_label.py, hfid.py, computed_attribute.py

backend/tests/
├── unit/events/test_affected_nodes.py             # new
├── unit/graphql/test_mutation_report.py           # new
├── helpers/affected_nodes.py                      # new, event capture
└── component/graphql/mutations/report_changes/    # new

python_sdk/infrahub_sdk/node/
├── mutation_result.py                             # new
└── node.py                                        # parameter, overloads, result

schema/schema.graphql                              # regenerated
frontend/app/src/shared/api/graphql/generated/     # regenerated
docs/docs/                                         # user documentation
dev/knowledge/backend/events.md, mutations.md
changelog/                                         # fragment
```

**Structure Decision**: the existing backend, SDK submodule and docs layout. `AffectedNodesBuilder` sits in `backend/infrahub/events/` because it reads only event models. `MutationReporter` and the selection function sit in `backend/infrahub/graphql/mutations/report.py` because they read the GraphQL selection and serve only mutations.

## Complexity Tracking

No violation to justify. The E2E exception under Principle IV is explained in the Constitution Check.
