---
description: "Task list for reporting what a mutation changed"
---

# Tasks: Report What a Mutation Changed

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/graphql.md](contracts/graphql.md), [contracts/sdk.md](contracts/sdk.md), [quickstart.md](quickstart.md). The spec and plan are reviewed; if a task seems to contradict them, stop and ask the user instead of working around it.

**Tests**: required. Each test task comes before the code it covers. Tests follow `dev/guidelines/backend/testing.md`: literal expected values, exact collections, the dataclass test case pattern for parametrized unit cases, no mocking of Infrahub code, exact error messages.

**Delivery**: one `/speckit-opsmill-implement` run, two pull requests:

- SDK pull request in [opsmill/infrahub-sdk-python](https://github.com/opsmill/infrahub-sdk-python), targeting `infrahub-develop`. It merges first.
- Infrahub pull request from the current branch, `feat-mutation-idempotency-markers-ifc-3721`. It holds all backend work and, as its last step, updates the `python_sdk` pointer to the merged SDK commit.

The three parts below set the order of work. They are not separate deliveries.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel with the other [P] tasks of the same group (different files, no dependency on an unfinished task).
- **[US1]**, **[US2]**, **[US3]**: the user story of the part: Part 1 is User Story 1, Part 2 is User Story 2, Part 3 is User Story 3.
- **Covers**: the requirements and success criteria a task implements or tests. These IDs stay in tasks.md: never put FR, SC, user story or ticket IDs in code, comments, docstrings or test names (`.agents/rules/code-doc-style.md`, `python_sdk/.agents/rules/code-comments.md`).
- Each phase has an **Infrahub repository** group and an **SDK repository** group. Paths under `python_sdk/` belong to the SDK pull request; all other paths belong to the Infrahub pull request.
- Component and functional test commands need `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 ...` locally, because direnv points the suite at a shared database.

---

## Phase 1: Setup

**Purpose**: a working environment in both repositories and the domain context read before any code changes.

### Infrahub repository

- [X] T001 Check the environment of the worktree: `git submodule update --init --recursive`, `uv sync --all-groups`, then check that `uv run python -c "import infrahub_sdk"` succeeds (a fresh worktree needs the editable reinstall of the submodule packages when it fails). Do not create or switch branches in the Infrahub repository.
- [X] T002 Read `dev/knowledge/backend/events.md`, `dev/knowledge/backend/mutations.md`, `dev/knowledge/backend/changelog-enrichment.md` and `dev/knowledge/backend/testing.md`, and the guidelines `dev/guidelines/backend/python.md`, `dev/guidelines/backend/component-design.md`, `dev/guidelines/backend/testing.md` and `dev/guidelines/code-doc-style.md` before changing backend code.

### SDK repository

- [X] T003 The `python_sdk` submodule is on a detached HEAD at a commit of `origin/infrahub-develop`. Ask the user for the name of the SDK branch to hold the SDK work, then create it in `python_sdk/` from `origin/infrahub-develop` (`git -C python_sdk fetch origin`, then `git -C python_sdk switch -c <name> origin/infrahub-develop`). Do not create the branch without the user's answer. Run `uv sync --all-groups --all-extras` in `python_sdk/`.

**Checkpoint**: both repositories are ready; the SDK work has its own branch.

---

## Phase 2: Part 1 - GraphQL contract, `action`, SDK `report_changes` and result types (User Story 1, Priority P1)

**Goal**: every payload in scope has its new fields; `action` reports CREATED, UPDATED or UNCHANGED for the requested node; both mutation paths return the events they build; the SDK sends the new fields only with `report_changes=True` and returns `SaveResult` or `DeleteResult`. On the working branch, `affected_nodes` resolves to null on every payload until Parts 2 and 3 fill it.

**Independent test**: send the same node upsert twice through GraphQL selecting `action`: the first response is CREATED and the second UNCHANGED (spec User Story 1, scenario 4).

### Infrahub repository: tests for Part 1 (write first, they fail before the code exists)

- [X] T004 [P] [US1] Create `backend/tests/unit/events/test_affected_nodes.py` with unit tests of `AffectedNodesBuilder.build`, built from constructed event objects and changelogs, no database. Use the dataclass test case pattern. Cases, each with a literal expected list of `AffectedNode`:
  - one `NodeCreatedEvent`, `NodeUpdatedEvent` and `NodeDeletedEvent` each give one entry with that event's action and its changelog's `display_label` and `hfid`;
  - a `GroupMemberAddedEvent` and a `GroupMemberRemovedEvent` give one UPDATED entry for the group and one for each member, with `display_label` and `hfid` null; a group membership event with `ancestors` gives no entry for the ancestors;
  - a node with a `NodeUpdatedEvent` followed by a `NodeCreatedEvent` keeps CREATED and the labels of the created event (strongest action: DELETED, then CREATED, then UPDATED);
  - a group with a `NodeDeletedEvent` and a `GroupMemberRemovedEvent` keeps DELETED;
  - a node named by a node event and by a group membership event keeps one entry, with the node event's labels;
  - a changelog whose `display_label` is the placeholder `n/a` gives `display_label` null;
  - a changelog with no HFID gives `hfid` null;
  - `known_changelogs` supplies `display_label` and `hfid` for a node named only by a group membership event, matched by node ID;
  - a proposed change thread event is ignored;
  - entries keep the order in which each node first appears in the events;
  - no events gives an empty list.
  Also create `backend/tests/unit/graphql/test_mutation_report.py`, no database, with:
  - unit tests of `selected_report_fields` (T010): each case parses a mutation document with `graphql.parse`, builds a value that satisfies `GraphQLFieldExtractionInfo` (`backend/infrahub/graphql/field_extractor.py`) from the first mutation field node and the document's fragment definitions, passes it to `extract_graphql_fields`, and asserts the literal `SelectedReportFields`: only `ok` selects neither field; `action` alone, `affected_nodes { id }` alone and both; `action` under an alias; `affected_nodes` inside an inline fragment; `affected_nodes` inside a named fragment;
  - unit tests of `MutationReporter.report` (T010) with a recording `AffectedNodesSource` double that returns a fixed list and records each call's arguments: neither field selected gives `MutationReport(action=None, affected_nodes=None)` and no call; only `action` selected gives the outcome and no call; only `affected_nodes` selected gives `action` null and one call with the exact events and known changelogs; both selected; `affected_nodes` selected with events `None` gives null and no call; a delete (outcome `None`) with both selected gives `action` null. Put the double in `backend/tests/unit/graphql/helpers.py` or the shared adapters package, per `dev/guidelines/backend/testing.md`.
  Covers: FR-003, FR-004, FR-005, FR-007; research R1, R3.
- [X] T005 [P] [US1] Create `backend/tests/component/graphql/mutations/report_changes/__init__.py` (empty) and `backend/tests/component/graphql/mutations/report_changes/test_action.py`. Run each mutation with `prepare_graphql_params` and `tests.helpers.graphql.graphql`, select `action`, and assert the literal value:
  - node create returns CREATED;
  - the same node upsert sent twice returns CREATED, then UNCHANGED (User Story 1, scenarios 2 and 4);
  - an upsert of an existing node with a new description returns UPDATED (User Story 1, scenario 3);
  - the same update sent twice returns UPDATED, then UNCHANGED;
  - `RelationshipAdd` of two new members to a group returns UPDATED, and the same `RelationshipAdd` sent again returns UNCHANGED;
  - `RelationshipRemove` of an attached peer returns UPDATED, and of a peer that is not attached returns UNCHANGED;
  - `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute` return UPDATED with a new value and UNCHANGED with the stored value; these mutations need an account session and, for the first two, the global permission to update HFIDs and display labels, so reuse the setup of `test_display_label.py`, `test_hfid.py` and `test_computed_attribute.py` in the same directory;
  - the delete payload has no `action` field: selecting it returns the GraphQL validation error, asserted with an exact message.
  For the second upsert and the second update, also capture the events with a new `MemoryInfrahubEvent` (`backend/tests/adapters/event.py`, as in `backend/tests/component/graphql/mutations/test_group_event_collection.py`) and assert that no node mutation event was captured. Run the update and upsert cases on a user branch as well as on the default branch. Reuse schemas from `backend/tests/helpers/schema/` and the schema fixtures in `backend/tests/conftest.py` and `backend/tests/component/conftest.py` before defining one. Covers: FR-001, FR-002; User Story 1 scenarios 1 to 4 (the `action` and event parts).
- [X] T006 [P] [US1] Create `backend/tests/component/graphql/mutations/report_changes/test_from_pool_upsert.py`: a kind with an HFID and a Number attribute allocated from a number pool; send the `Upsert` mutation exactly as the SDK sends it for a new node object with `allow_upsert=True` (no `hfid`, the attribute with `from_pool` and no value) twice, selecting `action` and `affected_nodes`. Assert the first returns CREATED, the second returns UNCHANGED, the attribute value is the same after both, and the number of values the pool has allocated is the same after the second run as after the first. Add the same case for a kind without an HFID but with a `default_filter`. Reuse the helpers in `backend/tests/helpers/number_pool.py`. In Part 1 assert only `action`, the value and the pool count; T034 adds the assertion that `affected_nodes` is empty. If the test fails, stop and report to the user: the spec says the fix is either small and in this feature, or a documented limitation and a separate bug, and the user decides which. Covers: FR-008; research R4.
- [X] T007 [P] [US1] Create `backend/tests/component/graphql/mutations/report_changes/test_type_names.py`: load a schema that defines node kinds named `AffectedNode` (namespace `Affected`, name `Node`) and `NodeMutationAction` (namespace `Node`, name `MutationAction`), build the GraphQL schema for the branch, and assert that it builds and that the payload of `AffectedNodeCreate` exposes `action` of type `InfrahubNodeMutationAction` and `affected_nodes` of type `[InfrahubAffectedNode!]`. Covers: FR-006.
- [X] T008 [P] [US1] Create `backend/tests/component/graphql/mutations/report_changes/test_query_counts.py`: for node create, update, upsert as create, upsert as update, delete with cascade delete, `RelationshipAdd` and `RelationshipRemove`, build `prepare_graphql_params` on `CountingInfrahubDatabase.from_db(db)` (`backend/tests/helpers/db_query_counter.py`) with an `account_session` and a service built on `MemoryInfrahubEvent` (without them no events are built and the counters are equal for the wrong reason), run one warm-up mutation of the same kind first so caches filled on first use do not lower the second count, then run the mutation once without the new fields and once with `action` (where the payload has it) and `affected_nodes`, each on its own identical new data set, await `gql_params.context.background()` with a `MemoryInfrahubEvent` service before reading the counts, and assert the two `query_counts` counters are equal and hold more than zero queries. Write the test body without the new fields as a function the T051 measurement can copy to the parent commit unchanged. Covers: FR-007, SC-004.

### Infrahub repository: implementation for Part 1

- [X] T009 [US1] Create `backend/infrahub/events/affected_nodes.py` with `AffectedNode`, the `AffectedNodesSource` protocol (`build(events, known_changelogs) -> list[AffectedNode]`) and `AffectedNodesBuilder`, which implements it, as defined in [data-model.md](data-model.md):
  - `AffectedNode` is a frozen dataclass with `id: str`, `kind: str`, `action: MutationAction` ("CREATED, UPDATED or DELETED; never UNDEFINED"), `display_label: str | None` ("null when it is `n/a`, or when only group membership events name the node and no known changelog supplies it"), `hfid: tuple[str, ...] | None` ("null when the changelog holds none, or when only group membership events name the node and no known changelog supplies it"; a tuple, so the frozen dataclass can be hashed and the tests can compare entries as sets). An empty `display_label` (`""`) is passed through as `""`, the value the events carry.
  - `AffectedNodesBuilder.build(events: Sequence[InfrahubEvent], known_changelogs: Sequence[NodeChangelog]) -> list[AffectedNode]`, pure, no database. Rules: "One entry per `id` in a list"; "The action is the strongest among the node's events: DELETED, then CREATED, then UPDATED"; labels from a node event of the action kept; group membership events give UPDATED for the group and each member, without labels, and nothing for their `ancestors`; other events are ignored; `known_changelogs` supplies labels by node ID for an entry that has none; order of first appearance.
  Make T004 pass. Covers: FR-003, FR-004, FR-005.
- [X] T010 [US1] Create `backend/infrahub/graphql/types/mutation_report.py` with the graphene enum `InfrahubNodeMutationAction` (CREATED, UPDATED, DELETED, UNCHANGED), the graphene type `InfrahubAffectedNode` (`id: String!`, `kind: String!`, `action: InfrahubNodeMutationAction!`, `display_label: String`, `hfid: [String!]`), and the mapping from `AffectedNode` and from the internal `MutationAction` (`backend/infrahub/core/constants/__init__.py`, lowercase values) to these types, as in [contracts/graphql.md](contracts/graphql.md). Define both once at module level; graphene adds them to each branch schema through the payload fields that reference them. Add the mapping from `MutationReport` to the payload values of `action` and `affected_nodes`.
  Also create `backend/infrahub/graphql/mutations/report.py`, as defined in [data-model.md](data-model.md):
  - the frozen dataclass `SelectedReportFields` (`action: bool`, `affected_nodes: bool`) and the pure function `selected_report_fields(fields: Mapping[str, Any]) -> SelectedReportFields`, which reads the payload fields that `extract_graphql_fields(info)` (`backend/infrahub/graphql/field_extractor.py`) returns. Do not use `infrahub_sdk.utils.extract_fields_first_node`: it ignores named fragments (research R1);
  - the enum `RequestedNodeOutcome` (CREATED, UPDATED, UNCHANGED) and the frozen dataclass `MutationReport` (`action: RequestedNodeOutcome | None`, `affected_nodes: list[AffectedNode] | None`);
  - `MutationReporter`, which takes `affected_nodes_source: AffectedNodesSource` as a required `__init__` parameter and has one entry method, `report(selected, outcome, events, known_changelogs) -> MutationReport`: `action` is `outcome` only when `selected.action`; the source is called only when `selected.affected_nodes` and `events` is not `None`; otherwise `affected_nodes` is null.
  Make the selection and reporter cases of T004 pass. Covers: FR-001, FR-004, FR-006, FR-007; research R1.
- [X] T011 [US1] In `backend/infrahub/graphql/manager.py`, `GraphQLSchemaManager.generate_graphql_mutation_create` (also used for Upsert) and `generate_graphql_mutation_update` add `action: InfrahubNodeMutationAction` and `affected_nodes: [InfrahubAffectedNode!]` to the payload attributes; `generate_graphql_mutation_delete` adds `affected_nodes` only. Both fields are nullable. Update the two assertions in `backend/tests/component/graphql/test_manager.py` (`test_generate_graphql_mutation_create` and `test_generate_graphql_mutation_update`) from `["object", "ok"]` to `["action", "affected_nodes", "object", "ok"]`: these are the only existing assertions SC-003 allows to change. Covers: FR-001, FR-003, FR-006; SC-003.
- [X] T012 [US1] In `backend/infrahub/graphql/mutations/main.py`:
  - move the building logic of `emit_node_mutation_events` (both early returns, the trace span, the call to `generate_node_mutation_events`) into a new function `build_node_mutation_events` with the same parameters, which returns `list[InfrahubEvent] | None`: `None` only when the context has no `background`, `account_session` or `service`; `[]` when neither the requested node nor a recorded node has changes, because an update or upsert that changes nothing must report `affected_nodes` `[]` (contract "Null and empty"); otherwise the events built. Event building and order stay as they are.
  - `emit_node_mutation_events` keeps its signature and `None` return and becomes `build_node_mutation_events`, then one background task per event, so `resource_manager/ip_pools.py` does not change.
  - `InfrahubMutationMixin.mutate` builds one `MutationReporter(affected_nodes_source=AffectedNodesBuilder())` at the top, reads the selection once with `selected_report_fields` (T010) from the fields that `extract_graphql_fields(info)` returns, calls `build_node_mutation_events`, adds one background task per event, and derives the outcome: create is CREATED; update is UPDATED when `obj.node_changelog.has_changes`, else UNCHANGED; upsert is CREATED when `UpsertResult.created`, else as update; delete passes `None`.
  - In Part 1 it calls `reporter.report(selected, outcome, events=None, known_changelogs=[])`, so `affected_nodes` stays null, and copies `action` onto the create, update and upsert payload instance through the mapping in `backend/infrahub/graphql/types/mutation_report.py`.
  - Leave `build_graphql_response` and its callers in `ipam.py`, `repository.py` and `number_pools/pool.py` as they are.
  Make the create, update and upsert cases of T005 pass. Covers: FR-001, FR-002, FR-007.
- [X] T013 [US1] Check that `backend/infrahub/graphql/mutations/resource_manager/ip_pools.py` needs no change: it still calls `emit_node_mutation_events`, whose signature and `None` return T012 kept, and its existing tests under `backend/tests/component/graphql/` pass without changes to their assertions. IP pool allocation gets no new field. Covers: spec edge case "IP pool allocation gets neither field".
- [X] T014 [US1] In `backend/infrahub/graphql/mutations/relationship.py`:
  - add `action = Field(InfrahubNodeMutationAction)` and `affected_nodes = List(NonNull(InfrahubAffectedNode))` to the `RelationshipAdd` and `RelationshipRemove` classes, next to `ok = Boolean()`: these payloads are declared in this module, not generated by `manager.py`, so T011 does not reach them;
  - move the event building of `RelationshipAdd.mutate` (today `_emit_relationship_add_events`) and of `RelationshipRemove.mutate` (today an inline block) into one function per mutation that returns `list[InfrahubEvent] | None` with the same building logic and event order: `None` only when the context has no `background`, `account_session` or `service`, and `[]` when the source changelog has no changes;
  - the mutation builds one `MutationReporter(affected_nodes_source=AffectedNodesBuilder())` at the top of `mutate`, reads the selection with `extract_graphql_fields(info)` and `selected_report_fields` (T010), calls the new function, sends each event, and copies `action` from `reporter.report(selected, outcome, events=None, known_changelogs=[])`, with outcome UPDATED when the source changelog has changes, else UNCHANGED. Derive the outcome from the source changelog, not from a variable reused inside the event building: today `RelationshipRemove.mutate` reuses the name `node_changelog` as a loop variable over the peer changelogs, which moving the block into its own function removes. `affected_nodes` stays null in Part 1. Make the relationship cases of T005 pass, and check that `backend/tests/component/graphql/mutations/test_group_event_collection.py` and the tests under `backend/tests/component/graphql/mutations/relationship/` pass without changes to their assertions. Covers: FR-001, FR-002, FR-007, SC-003.
- [X] T015 [P] [US1] In `backend/infrahub/graphql/mutations/display_label.py`, `backend/infrahub/graphql/mutations/hfid.py` and `backend/infrahub/graphql/mutations/computed_attribute.py`, add `action` to the payloads of `UpdateDisplayLabel`, `UpdateHFID` and `UpdateComputedAttribute`. Each `mutate` builds one `MutationReporter(affected_nodes_source=AffectedNodesBuilder())`, reads the selection with `extract_graphql_fields(info)` and `selected_report_fields` (T010), and copies `action` from `reporter.report(selected, outcome, events=None, known_changelogs=[])`, with outcome UPDATED when the new value differs from the stored one (the same condition under which each sends its `NodeUpdatedEvent`), else UNCHANGED. No `affected_nodes` field. `RecomputeComputedAttribute` gets no field. Make the override cases of T005 pass. Covers: FR-001, FR-002.
- [X] T016 [US1] Run T006, T007 and T008 and make them pass. Then run `backend/tests/component/graphql/mutations/`, `backend/tests/component/graphql/test_manager.py` and `backend/tests/unit/graphql/` and check they pass without changes to existing assertions other than the two in `test_manager.py` that T011 updates. Covers: FR-006, FR-007, FR-008, SC-003, SC-004.
- [X] T017 [US1] Regenerate `schema/schema.graphql` with `uv run invoke schema.generate-graphqlschema`, then the frontend GraphQL types in `frontend/app/src/shared/api/graphql/generated/` with `cd frontend/app && pnpm codegen && pnpm codegen:graphql`: the first writes `types.ts`, the second writes `graphql-env.d.ts` and `graphql-cache.d.ts`, which CI checks separately. Check that `schema/schema.graphql` holds `InfrahubNodeMutationAction`, `InfrahubAffectedNode`, `action` on the payloads listed in [contracts/graphql.md](contracts/graphql.md) and `affected_nodes` on the create, update, upsert, delete, `RelationshipAdd` and `RelationshipRemove` payloads. Do not edit generated files by hand. Covers: constitution I and III; spec assumption on generated files.

### SDK repository: tests for Part 1 (write first)

- [X] T018 [P] [US1] Create `python_sdk/tests/unit/sdk/test_node_report_changes.py` with `httpx_mock` (the SDK's existing pattern for the server boundary), for both `InfrahubNode` and `InfrahubNodeSync`:
  - without `report_changes`, `save`, `create`, `update` and `delete` send the same GraphQL document as today (pin the literal document) and return `None`;
  - with `report_changes=True`, `save`, `create` and `update` add `action` and `affected_nodes { id kind action display_label hfid }` to today's selection, and `delete` selects `ok` and `affected_nodes { ... }`;
  - a response with `action` and `affected_nodes` returns a `SaveResult` with `outcome` equal to the payload's `action` and the literal list of `AffectedNode`, and a delete returns a `DeleteResult`;
  - `save` with `report_changes=True` still updates the group context and the client store;
  - a response with `affected_nodes` null and `report_changes=True` raises an error whose message says the mutation was applied, asserted with `pytest.raises(..., match=...)`; after the error, a node that was new has its `id` set from the response and is in the client store, so a second `save` sends an update, not a create;
  - a GraphQL validation error in the response raises the same GraphQL error the SDK raises today, and the SDK sends no request to read the server version.
  Covers: FR-010, FR-011, FR-012; SC-003.
- [X] T019 [P] [US1] Create `python_sdk/tests/unit/sdk/test_node_report_changes_typing.py` with `typing.assert_type` checks for each overload of `save`, `create`, `update` and `delete`: `report_changes` omitted or `Literal[False]` gives `None`, `Literal[True]` gives `SaveResult` (or `DeleteResult` for `delete`), a `bool` variable gives `SaveResult | None` (or `DeleteResult | None`). Cover `InfrahubNode`, `InfrahubNodeSync`, and a node typed through a protocol from `infrahub_sdk/protocols_base.py`. The file must pass `uv run ty check tests/unit/sdk/test_node_report_changes_typing.py` and `uv run mypy tests/unit/sdk/test_node_report_changes_typing.py`, run from `python_sdk/`. Covers: FR-009.
- [X] T020 [P] [US1] Create `python_sdk/tests/integration/test_node_report_changes_older_server.py` with a test class based on `TestInfrahubDockerClient` that overrides the `infrahub_version` fixture to the latest Infrahub release older than 1.13.0 (look up the latest released 1.12 tag). It saves a new node with `report_changes=True`, asserts the GraphQL validation error the SDK raises (exact message), and reads that no node of that kind exists afterwards. Repeat for `delete` on an existing node and read that the node still exists. Covers: FR-012, SC-005.

### SDK repository: implementation for Part 1

- [X] T021 [US1] Create `python_sdk/infrahub_sdk/node/mutation_result.py` with `NodeMutationAction` (`str` enum: CREATED, UPDATED, DELETED, UNCHANGED, values equal to the GraphQL enum), and the Pydantic models `AffectedNode` (`id: str`, `kind: str`, `action: NodeMutationAction`, `display_label: str | None`, `hfid: list[str] | None`), `MutationResult` (`affected_nodes: list[AffectedNode]`), `SaveResult(MutationResult)` (`outcome: NodeMutationAction`, "CREATED, UPDATED or UNCHANGED") and `DeleteResult(MutationResult)`, as in [contracts/sdk.md](contracts/sdk.md). Export them by name from `python_sdk/infrahub_sdk/node/__init__.py` (no star import). Covers: FR-011.
- [X] T022 [US1] In `python_sdk/infrahub_sdk/node/node.py`, for `InfrahubNode` and `InfrahubNodeSync`:
  - add the keyword-only parameter `report_changes: bool = False` (after `*,`, existing parameters keep their positions) and the three `@overload` signatures from [contracts/sdk.md](contracts/sdk.md) to `save`, `create`, `update` and `delete`;
  - `_generate_mutation_query` adds `action` and `affected_nodes { id kind action display_label hfid }` only when `report_changes` is `True`; `delete` adds `affected_nodes { ... }` to `{"ok": None}` only when it is `True`;
  - `_process_mutation_result` builds `SaveResult` for `create` and `update` when `report_changes` is `True`. `delete` builds `DeleteResult` itself from `response[f"{kind}Delete"]["affected_nodes"]`: the delete payload has no `object` field, and `delete` does not call `_process_mutation_result`;
  - when `affected_nodes` is null, the SDK first applies the response as today (the node's `id`, the client store, the group context in `save`), then raises an error whose message says that the mutation was applied, instead of reading null as an empty list;
  - `save` keeps its steps after the mutation (group context, client store) and then returns the result;
  - no client setting and no server version check.
  Make T018 pass. Covers: FR-009, FR-010, FR-011, FR-012.
- [X] T023 [US1] In `python_sdk/infrahub_sdk/protocols_base.py`, declare the same overloads of `save`, `create`, `update` and `delete` on `CoreNode` and `CoreNodeSync`, the bases of the generated node protocols, with `report_changes` keyword-only (`*,`) as in [contracts/sdk.md](contracts/sdk.md), and the implementation signature with the body `...`: they are plain classes, not `Protocol` classes, so the type checkers require it. Make T019 pass. Covers: FR-009.
- [X] T024 [US1] In `python_sdk/`, run `uv run invoke format lint-code` and `uv run pytest tests/unit/`; fix every finding. The existing unit tests pass without changes to their assertions. Covers: SC-003.

**Checkpoint**: `action` works on every payload in scope; the SDK sends the new fields only on request; `affected_nodes` is null everywhere until Parts 2 and 3.

---

## Phase 3: Part 2 - `affected_nodes` on delete (User Story 2, Priority P2)

**Goal**: a node delete returns one entry for each node that the node mutation events and group membership events it emits name.

**Independent test**: delete a node whose peers are removed by cascade delete and that has a peer whose schema declares the relationship back; compare the list with the captured events (spec User Story 2).

### Infrahub repository: tests for Part 2 (write first)

- [X] T025 [US2] Create `backend/tests/helpers/affected_nodes.py` with:
  - `run_mutation_and_capture`: runs one mutation with a new `MemoryInfrahubEvent` service through `prepare_graphql_params`, awaits `gql_params.context.background()`, and returns the response data and the captured events;
  - `expected_entries_from_events`: reduces captured events to a set of `(node_id, action)` pairs with its own implementation of the FR-003 rules, independent of `AffectedNodesBuilder`: a node event gives its action; a group membership event gives UPDATED for the group and each member; one pair per node by the precedence DELETED, then CREATED, then UPDATED.
  Covers: SC-002; research R6.
- [X] T026 [US2] Create `backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_delete.py`, each case using `run_mutation_and_capture`, asserting that the set of `(id, action)` pairs in the response equals `expected_entries_from_events`, and pinning the literal expected set:
  - a node whose peers are removed by cascade delete (for example a person and their cars), and a peer whose schema declares the relationship back: the deleted node and each cascaded node with DELETED, the peer with UPDATED (User Story 2, scenario 1);
  - each cascaded node's `display_label` is its stored label; `hfid` is its stored HFID for a cascaded kind that defines an HFID, and null for a cascaded kind without one;
  - a peer whose schema does not declare the relationship back is not listed;
  - peers of cascaded nodes are not listed;
  - deleting a group lists the group with DELETED and each member with UPDATED; each member has the `display_label` and `hfid` of its own `NodeUpdatedEvent`, because the members of the requested node get secondary changelogs (research R3 describes null labels only for the members of a group removed by cascade delete);
  - deleting a member of a group lists the group with UPDATED;  - a delete of a node that does not exist returns today's node-not-found error, asserted with an exact message, and no list.
  Run one case on a user branch as well. Covers: FR-003, FR-004, FR-005, SC-002; User Story 2; research R2 and R3.

### Infrahub repository: implementation for Part 2

- [X] T027 [US2] In `backend/infrahub/graphql/mutations/main.py`, `InfrahubMutationMixin.mutate` passes the events returned by `build_node_mutation_events` to `reporter.report` for delete (outcome `None`, `known_changelogs=[]`) and copies `affected_nodes` onto the delete payload instance through `backend/infrahub/graphql/types/mutation_report.py`. The reporter calls the builder only when `affected_nodes` is selected and the events were built (T010). Make T026 pass. Covers: FR-003, FR-004, FR-005, FR-007.
- [X] T028 [US2] Run `backend/tests/component/graphql/mutations/report_changes/test_query_counts.py` again and check that the delete case still has equal counters. Covers: FR-007, SC-004.

**Checkpoint**: delete reports its list; the other payloads still return null for `affected_nodes`.

---

## Phase 4: Part 3 - `affected_nodes` on create, update, upsert, `RelationshipAdd` and `RelationshipRemove` (User Story 3, Priority P3)

**Goal**: every mutation in scope returns its list, so the SDK result is complete.

**Independent test**: run each scenario of spec User Story 3 and compare the list with the captured events.

### Infrahub repository: tests for Part 3 (write first)

- [X] T029 [P] [US3] Create `backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_save.py`, each case using `run_mutation_and_capture` from `backend/tests/helpers/affected_nodes.py`, asserting set equality with `expected_entries_from_events` and pinning the literal expected set:
  - upsert of a new node from an object template with components: the node and each component with CREATED, each peer whose reciprocal relationship changed with UPDATED (User Story 3, scenario 1);
  - create with `member_of_groups`: the node with CREATED and the group with UPDATED, one entry each;
  - update that sets a relationship to a peer whose schema declares it back: the node and the peer with UPDATED;
  - a created node that also gets an update event from a link in the same request keeps CREATED (the scenario of `backend/tests/component/events/test_node_mutation_events.py::test_a_created_node_saved_before_its_link_keeps_the_update_derived_from_that_link`);
  - upsert of an existing node with the same data: `action` UNCHANGED, `affected_nodes` `[]` and no node mutation event captured (User Story 1, scenario 1);
  - update with values the node already holds: `[]`;
  - one GraphQL document with two mutations: each mutation's list holds only its own entries;
  - the requested node's entry has its `display_label` and `hfid`;
  - a create run without an account session (so no events are built): `action` CREATED and `affected_nodes` null;
  - `IpamIPAddressCreate` of an address that no prefix contains: `action` CREATED and `affected_nodes` `[]`, and no event captured. This pins the known limitation of research R10, so the test changes when the separate IPAM event bug is fixed; reuse the setup of `backend/tests/component/graphql/mutations/test_ipam.py::test_ipaddress_create`.
  Run one case on a user branch as well. Covers: FR-002, FR-003, FR-004, FR-005, SC-002; User Story 1 scenario 1; User Story 3 scenario 1; research R10.
- [X] T030 [P] [US3] Create `backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_relationship.py`, each case with the same helpers and assertions as T029:
  - `RelationshipAdd` of two tags the node already has: `action` UNCHANGED and `[]` (User Story 3, scenario 2);
  - `RelationshipAdd` of two devices to a group's `members`: `action` UPDATED, the group and both devices with UPDATED; the group has its `display_label` and `hfid`, the devices have both null (User Story 3, scenario 3);
  - `RelationshipAdd` on a node's `member_of_groups`: the node with its `display_label` and `hfid`, each group with UPDATED and null labels;
  - `RelationshipRemove` on `members` and on `member_of_groups`: the same shape with the removed memberships;
  - `RelationshipAdd` and `RelationshipRemove` on a relationship whose peer schema declares it back: the source and each peer with UPDATED;
  - `RelationshipAdd` on the `profiles` relationship with all profiles already attached and no profile-sourced value that differs: UNCHANGED;
  - `RelationshipAdd` on the `profiles` relationship with a profile not yet attached: `action` UPDATED and the node listed with UPDATED. Assert this case only against `expected_entries_from_events`, not a literal set, because the profile can get its own UPDATED entry through its reciprocal relationship.
  Covers: FR-002, FR-003, FR-004, SC-002; User Story 3 scenarios 2 and 3; spec edge cases on group membership labels.

### Infrahub repository: implementation for Part 3

- [X] T031 [US3] In `backend/infrahub/graphql/mutations/main.py`, `InfrahubMutationMixin.mutate` sets `affected_nodes` on the create, update and upsert payload instances the same way as for delete (T027): it passes the returned events instead of `None` to `reporter.report`. Make T029 pass. Covers: FR-003, FR-007.
- [X] T032 [US3] In `backend/infrahub/graphql/mutations/relationship.py`:
  - for `members` and `member_of_groups` (`GroupUpdateType.MEMBERS`, `GroupUpdateType.MEMBER_OF_GROUPS`), and only when `selected.affected_nodes` (the selection read in T014), set the source changelog's `hfid` from `source.get_materialized_hfid()` (no database read);
  - pass the returned events and `known_changelogs=[source changelog]` to `reporter.report`, instead of `None` and `[]`, and copy `affected_nodes` onto the `RelationshipAdd` and `RelationshipRemove` payloads. The reporter calls the builder only when `affected_nodes` is selected and the events were built.
  Make T030 pass. Covers: FR-003, FR-004, FR-007; research R1, R3.
- [X] T033 [US3] Run `backend/tests/component/graphql/mutations/report_changes/test_query_counts.py` again and check that every case has equal counters now that all lists are built. Covers: FR-007, SC-004.
- [X] T034 [US3] In `backend/tests/component/graphql/mutations/report_changes/test_from_pool_upsert.py`, add the assertion that the second upsert returns `affected_nodes` `[]`. Covers: FR-008.
- [ ] T035 [US3] Run `backend/tests/component/graphql/mutations/`, `backend/tests/component/graphql/test_manager.py`, `backend/tests/component/core/`, `backend/tests/unit/events/` and `backend/tests/unit/graphql/`; they pass without changes to existing assertions. Covers: SC-003.

### Infrahub repository: SDK tests against this branch's server

The SDK integration suite starts a released Infrahub image, so SDK integration tests that need the new fields can only run there after Infrahub 1.13.0 ships. In this run, the same scenarios run in the Infrahub repository with the in-process SDK client, which uses the `python_sdk` submodule against this branch's server and runs in Infrahub CI.

- [ ] T036 [US3] Create `backend/tests/functional/graphql/test_sdk_report_changes.py`, a test class on `TestInfrahubApp` (`backend/tests/helpers/test_app.py`) using its `client` fixture. `TestInfrahubApp` has no synchronous client fixture, so for the synchronous cases build an `InfrahubClientSync` in the test from a `Config` with `sync_requester=test_client.sync_request`, as the `client` fixture does for its own `Config`:
  - upsert the same node twice with `report_changes=True`: CREATED, then UNCHANGED with `affected_nodes` `[]`; an upsert with a new description returns UPDATED (User Story 1, scenarios 1 to 3);
  - delete a node with cascaded peers and `report_changes=True`: a `DeleteResult` whose `(id, action)` set is the literal expected set (User Story 2);
  - a sync of N new nodes of a kind with no relationship allocated from a pool, then a re-run over the same N nodes from new node objects with `report_changes=True`: the re-run reports 0 CREATED, 0 UPDATED and 0 affected nodes, and sends exactly N GraphQL requests. Count the requests with a client whose `Config.requester` records each call and then delegates to `test_client.async_request`, after the schema is loaded; do not mock SDK code;
  - a batch of N saves added with `InfrahubBatch.add(task=node.save, node=node, report_changes=True)`: `execute()` yields N `(node, SaveResult)` pairs.
  Covers: FR-011, FR-013, SC-001.
- [ ] T037 [US3] Run `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/functional/graphql/test_sdk_report_changes.py` and, in `python_sdk/`, `uv run pytest tests/integration/test_node_report_changes_older_server.py` (T020, which pins an older released image and needs no version skip) and `uv run invoke format lint-code`. Covers: SC-001, SC-005, FR-013.

**Checkpoint**: every mutation in scope reports its list; the SDK returns complete results.

---

## Phase 5: Documentation, knowledge and changelog

### SDK repository

- [X] T038 [P] Update `python_sdk/docs/docs/python-sdk/guides/create_update_delete.mdx`: `report_changes` on `save`, `create`, `update` and `delete`, `SaveResult`, `DeleteResult`, `outcome` and `affected_nodes`, with the FR-014 points: minimum server version Infrahub 1.13.0; no size limit on the list; no guaranteed order; changes made later by asynchronous work are not reported (computed attributes, display labels and HFIDs recalculated on related nodes, profile refreshes); a save of a node with no local changes still sends the node to the server; the known limitations in [spec.md](spec.md). Covers: FR-014.
- [X] T039 [P] Update `python_sdk/docs/docs/python-sdk/guides/batch.mdx`: pass `report_changes=True` through `InfrahubBatch.add` and read each `(node, SaveResult)` from `execute()`. Covers: FR-013, FR-014.
- [X] T040 Regenerate the SDK reference, including `python_sdk/docs/docs/python-sdk/sdk_ref/infrahub_sdk/node/node.mdx`, with `uv run invoke docs-generate` in `python_sdk/`; then run `uv run invoke lint-docs` and `uv run invoke docs-validate`. Covers: FR-014.
- [X] T041 [P] Add a towncrier fragment `python_sdk/changelog/+report-changes.added.md` that says, in plain words for SDK users, that `save`, `create`, `update` and `delete` accept `report_changes=True` and then return what the mutation changed, and that this needs Infrahub 1.13.0 or later.

### Infrahub repository

- [ ] T042 [P] Update `docs/docs/development-resources/graphql/queries-and-mutations.mdx` with the `action` and `affected_nodes` fields: which payloads have them ([contracts/graphql.md](contracts/graphql.md)), the values of `InfrahubNodeMutationAction`, what null and `[]` mean, and the FR-014 points (minimum version Infrahub 1.13.0, no size limit, no guaranteed order, asynchronous changes not reported, an unchanged save still sends the node, the known limitations in [spec.md](spec.md)). Write it with the `opsmill-docs-writing-infrahub-docs` skill, then run `uv run invoke docs.lint`. Covers: FR-014.
- [ ] T043 [P] Update `dev/knowledge/backend/events.md`, section "Events a mutation sends": the node and relationship mutations build their events, send them, and pass them to `MutationReporter`, which calls `AffectedNodesBuilder` only when `affected_nodes` is selected; the precedence DELETED, then CREATED, then UPDATED; group membership events are derived in node mutations too, not only in `RelationshipAdd` and `RelationshipRemove`; add `backend/infrahub/events/affected_nodes.py` and `backend/infrahub/graphql/mutations/report.py` to "Key Locations". Follow `dev/guidelines/documentation.md`.
- [ ] T044 [P] Update `dev/knowledge/backend/mutations.md`: how `action` is decided for each mutation (table in [data-model.md](data-model.md)), that the upsert of an existing node with no change reports UNCHANGED, the new behavior in the section "RelationshipAdd and RelationshipRemove" (events returned, source HFID for group cases), and that the list of an IP prefix or IP address mutation is only as complete as its events (research R10). Follow `dev/guidelines/documentation.md`.
- [ ] T045 [P] Add a towncrier fragment `changelog/+infp-717-report-mutation-changes.added.md` with the `creating-changelog-entries` skill: in plain words, mutations can return what they changed (`action` and `affected_nodes`) and the Python SDK can request it with `report_changes=True`. No error codes and no internal names.

---

## Phase 6: Measurement, checks and pull requests

- [ ] T046 Grep the diffs of both repositories for every claim in the documentation, knowledge pages and changelog fragments (field names, payloads, minimum version, null and empty meanings) and correct any statement the code does not support.
- [ ] T047 In the Infrahub repository, run `uv run invoke format`, `uv run invoke lint`, `uv run invoke docs.lint` and `uv run invoke docs.validate`; regenerate any stale generated file with its command from `AGENTS.md`; fix every finding. Check that no file in either diff holds an em dash or an en dash.
- [ ] T048 Run the checks of [quickstart.md](quickstart.md) for Parts 1 to 3 and record the result of each command.
- [ ] T049 Write the SDK pull request description: what `report_changes` does, the result types, the minimum server version, the tests added, that the end-to-end scenarios run in the Infrahub repository until Infrahub 1.13.0 ships, and that the SDK integration test pins a released image older than 1.13.0. Show the description to the user and wait for approval before pushing the SDK branch or opening the pull request against `infrahub-develop`. Do not open a pull request in the Infrahub repository from the SDK side.
- [ ] T050 After the user approves, push the SDK branch and open the SDK pull request against `infrahub-develop`, then pass its URL to the `reviewing-pull-requests` skill.
- [ ] T051 One-time SC-004 measurement on the parent commit: create a detached worktree of the last commit on this branch before the feature's code (find it with `git log` when the measurement runs; it is the newest commit that changes only `dev/specs/`) in the scratchpad directory, without creating a branch, copy only the without-new-fields body of `test_query_counts.py` (T008) into it, run it for each mutation in scope with `INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0`, and record each mutation's `query_counts` counter. Compare with the counters of the same body on the feature branch; they must be equal. Record both counters per mutation for the Infrahub pull request description, then remove the worktree. Covers: SC-004.
- [ ] T052 Write the Infrahub pull request description: the GraphQL contract, `action` and `affected_nodes`, the SC-004 measurement from T051, the reason there is no E2E test (the web interface does not change; component tests, functional tests through the in-process SDK client and the SDK tests cover the API and SDK), the link to the SDK pull request, and that the `python_sdk` pointer is updated after the SDK pull request merges. Show it to the user and wait for approval before pushing. Then remind the user to run `/pre-ci`.
- [ ] T053 Last step, after the SDK pull request has merged: in `python_sdk/`, `git fetch origin` and check out the merge commit on `origin/infrahub-develop`; run `uv run invoke backend.test-unit` and the `report_changes` component tests against it; commit the pointer update in the Infrahub repository. Until the SDK pull request merges, do not push a `python_sdk` pointer to an unpushed or unmerged SDK commit.

---

## Dependencies and Execution Order

### Phase dependencies

- Phase 1 (Setup) comes first. T003 waits for the user's answer.
- Phase 2 (Part 1) depends on Phase 1. Its Infrahub group and SDK group can run in parallel: the SDK unit tests use recorded responses and do not need the server change.
- Phase 3 (Part 2) depends on the Infrahub group of Phase 2 (T009 to T015).
- Phase 4 (Part 3) depends on Phase 3 for the helper T025 and the shared code in `main.py`. T036 depends on T029 to T032 (the server side) and on the SDK group of Phase 2 (the SDK side, through the `python_sdk` submodule).
- Phase 5 depends on Phase 4.
- Phase 6 depends on Phase 5. T053 depends on the SDK pull request merging and is the last task.

### Within a phase

- Tests before the code they cover: T004 before T009 and T010; T005 before T012, T014 and T015; T018 and T019 before T022 and T023; T026 before T027; T029 and T030 before T031 and T032.
- `main.py` is changed by T012, T027 and T031 in that order; `relationship.py` by T014 and then T032.
- T017 (generated files) after T011, T014 and T015, because they change the GraphQL schema.

### Parallel opportunities

- Phase 2, Infrahub tests: T004, T005, T006, T007 and T008 are separate files.
- Phase 2, implementation: T010 follows T009, because `report.py` imports `AffectedNode` and `AffectedNodesSource`; T012, T014 and T015 follow T010; T015 can run beside T012 and T014; T013 follows T012.
- Phase 2, SDK tests: T018, T019 and T020 are separate files, and the SDK group can run beside the whole Infrahub group.
- Phase 4: T029 and T030.
- Phase 5: T038, T039, T041, T042, T043, T044 and T045.

### Parallel example: Part 1

```text
Task: "Unit tests of AffectedNodesBuilder in backend/tests/unit/events/test_affected_nodes.py" (T004)
Task: "action tests in backend/tests/component/graphql/mutations/report_changes/test_action.py" (T005)
Task: "Query count tests in backend/tests/component/graphql/mutations/report_changes/test_query_counts.py" (T008)
Task: "SDK request and result tests in python_sdk/tests/unit/sdk/test_node_report_changes.py" (T018)
Task: "SDK overload typing tests in python_sdk/tests/unit/sdk/test_node_report_changes_typing.py" (T019)
```

---

## Implementation Strategy

- One `/speckit-opsmill-implement` run implements Parts 1, 2 and 3 in that order. No part is delivered on its own: the GraphQL fields and the SDK results reach users together, in the two pull requests.
- Stop after each part's checkpoint and run that part's tests before the next part.
- On the working branch, between parts, `affected_nodes` is null on payloads whose part has not landed; the SDK end-to-end tests that read the list (T036) run after Part 3.
- The SDK pull request merges first. The Infrahub pull request updates the `python_sdk` pointer to the merged SDK commit as its last step (T053).
- Not in this run: SDK integration tests in `python_sdk/tests/integration/` for the scenarios of T036. They can run only once Infrahub 1.13.0 has shipped and the SDK integration suite starts a 1.13.0 or later image.
- Nothing is committed until the user has reviewed tasks.md. Nothing is pushed, and no pull request is opened, without the user's approval (T049, T052).
