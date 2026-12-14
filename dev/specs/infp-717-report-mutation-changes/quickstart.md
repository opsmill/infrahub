# Quickstart: Validate the Mutation Report

Runs the checks that show each part works. The parts are stages of one implementation run, which ends in one SDK pull request and one Infrahub pull request. Contracts: [contracts/graphql.md](contracts/graphql.md), [contracts/sdk.md](contracts/sdk.md). Test helpers and measurement method: [research.md](research.md) R6 and R7.

Run every command from the root of the Infrahub repository. Commands that work in another directory run in a subshell, `( cd ... && ... )`, so the next command starts from the root again.

## Prerequisites

```bash
git submodule update --init --recursive
uv sync --all-groups
```

Component and functional tests start Neo4j through testcontainers, so Docker must run. Locally, direnv points the tests at a shared database; override it:

```bash
INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/
```

## Part 1: `action` and the SDK parameter

1. Regenerate and check the generated files:

   ```bash
   uv run invoke schema.generate-graphqlschema
   ( cd frontend/app && pnpm codegen && pnpm codegen:graphql )
   ```

   Expected: `schema/schema.graphql` holds `InfrahubNodeMutationAction`, `InfrahubAffectedNode`, `action` on the payloads listed in the contract and `affected_nodes` on the six payloads.

2. Run the backend tests for `action`:

   ```bash
   INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_action.py
   ```

   Expected: the same upsert twice returns CREATED then UNCHANGED; the same update twice returns UPDATED then UNCHANGED; `RelationshipAdd` of two members returns UPDATED; the override mutations return UNCHANGED when the value is the same.

3. Run the FR-008 test (pool-backed attribute, two upserts from new SDK node objects):

   ```bash
   INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_from_pool_upsert.py
   ```

   Expected: the second upsert returns UNCHANGED, the value is the same, and the pool has allocated one number.

4. Run the prefix test (FR-006), the query count tests (SC-004) and the payload field tests that gain the new fields:

   ```bash
   INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_type_names.py backend/tests/component/graphql/mutations/report_changes/test_query_counts.py backend/tests/component/graphql/test_manager.py
   ```

   Expected: a schema with kinds `AffectedNode` and `NodeMutationAction` builds; each mutation runs the same queries, by name and count, with and without the new fields; the create and update payloads list the new fields.

5. Run the SDK tests in the submodule:

   ```bash
   ( cd python_sdk && uv run pytest tests/unit/sdk/test_node_report_changes.py && uv run invoke lint-code )
   ( cd python_sdk && uv run ty check tests/unit/sdk/test_node_report_changes_typing.py && uv run mypy tests/unit/sdk/test_node_report_changes_typing.py )
   ```

   Expected: without `report_changes` the rendered mutation equals today's; with it, the selection adds the new fields; a null `affected_nodes` raises after the node's ID is set; the overload test passes the type checkers.

## Part 2: list on delete

```bash
INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_delete.py
```

Expected for a person whose cars are removed by cascade delete, and a peer whose schema declares the relationship back:

- the person and each car with action DELETED, the peer with action UPDATED;
- each car's `display_label` is its stored label; `hfid` is its stored HFID for a kind with an HFID and null for a kind without one (research R2);
- a delete of a group lists the group with DELETED and each member with UPDATED and the labels of its own update event;
- the set of `(id, action)` pairs equals the set derived from the captured events (SC-002).

## Part 3: list on create, update, upsert and relationship mutations

```bash
INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_save.py backend/tests/component/graphql/mutations/report_changes/test_affected_nodes_relationship.py
```

Expected:

- an upsert from an object template lists the node and each component with CREATED, and each peer whose reciprocal relationship changed with UPDATED;
- a create with `member_of_groups` lists the node with CREATED and the group with UPDATED, once each;
- a create of an IP address that no prefix contains returns `action` CREATED and `[]`, the known limitation of research R10;
- `RelationshipAdd` of two existing tags returns UNCHANGED and `[]`;
- `RelationshipAdd` of two members lists the group and both members with UPDATED;
- in every scenario the set of `(id, action)` pairs equals the set derived from the captured events.

SDK through the in-process client, once Part 3 is done:

```bash
INFRAHUB_USE_TEST_CONTAINERS=true uv run pytest -n 0 backend/tests/functional/graphql/test_sdk_report_changes.py
```

Expected: a re-run over N unchanged nodes reports 0 created, 0 updated and 0 affected nodes, using N API calls (SC-001); a batch of N saves yields N results.

## Before pushing

```bash
uv run invoke format
uv run invoke lint
uv run invoke docs.lint
uv run invoke docs.validate
```

Then run `/pre-ci`.
