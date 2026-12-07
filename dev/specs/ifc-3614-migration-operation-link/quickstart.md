# Quickstart: validate the link from an operation to its migrations and validations

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Contracts**: [contracts/](contracts/)

This guide lists the scenarios that prove the feature, the command that runs each, and the result
to expect. The contracts hold the exact shapes.

## Prerequisites

- `uv sync --all-groups` has run.
- A Docker daemon runs, for the component and functional tests (testcontainers).
- The component and functional suites share one database. Run them one after another, not at the
  same time.

## 1. A step of schema processing returns its records

```bash
uv run pytest backend/tests/unit/core/schema/test_schema_branch_derivations.py
```

Expect: each test calls one step on a schema built in memory and gets the records of
[contracts/derivation-records.md](contracts/derivation-records.md). A step that changes nothing
returns an empty list.

## 2. The linker finds the stated and the derived causes

```bash
uv run pytest backend/tests/unit/core/schema_change/test_cause_linker.py
```

Expect, among the cases:

- an operation on `unique` of `serial` is the stated cause of `attribute.unique.update` and the
  derived cause of `node.uniqueness_constraints.update` (User Story 1, scenario 1);
- in a load that changes `label` and `human_friendly_id`, `attribute.unique.update` has one cause,
  the `human_friendly_id` operation (scenario 2);
- a load that sets `uniqueness_constraints` to `[name]` and `unique: true` on `role` gives
  `node.uniqueness_constraints.update` one stated and one derived cause (scenario 3);
- an item with no operation and no record has no cause (FR-004).

## 3. The test matrix leaves no item without a cause

```bash
uv run pytest backend/tests/unit/core/schema_change/test_cause_matrix.py
```

Expect:

- every scenario passes: `find_items_without_cause` returns no item (SC-001);
- for every validation of every scenario, the line of the refusal names an operation (SC-002,
  first part);
- the test of SC-003 passes: with the derivation records left out, the function returns the
  derived item by its name and its schema path;
- the guard on derived values passes for every pair: each item of the changes that processing
  makes after the operations matches a record of the run;
- the tests of the exact causes of the scenarios of User Story 1 and of the edge cases pass.

```bash
uv run pytest backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py
```

Expect: every step that the three phases of processing call returns `list[SchemaDerivation]` or is
in the list of steps that derive nothing, every call to a step that returns records adds them to
the records of its phase, and every step of the list is a step of processing that returns no
record.

To view the matrix fail as SC-003 describes, remove the record from one step, for example in
`sync_uniqueness_constraints_and_unique_attributes`, and run the command again. The failure names
`node.uniqueness_constraints.update` and its schema path. Put the record back.

## 4. The refusal text has one line for each failed validation

```bash
uv run pytest backend/tests/unit/core/schema_change/test_validation_refusal.py
uv run pytest backend/tests/component/api/test_40_schema.py -k "refusal_names_the_change or constraints_not_valid or absent_choice"
uv run pytest backend/tests/integration/schema_lifecycle/test_schema_validator_stored_data.py
uv run pytest backend/tests/integration/schema_lifecycle/test_migration_attribute_kind.py
uv run pytest backend/tests/integration/schema_lifecycle/test_number_pool_scope_schema.py
```

Expect:

- the unit tests give each form of [contracts/refusal-text.md](contracts/refusal-text.md): one
  cause, several causes, a derived cause, no cause, each operation type, the names after the load;
- the component test checks a file that sets `unique: true` on an attribute whose value two nodes
  share, and the refusal holds the two lines of the contract's first example (SC-002, second part,
  and User Story 2, scenarios 2 and 4). The functional test of section 6 asserts the same two
  lines for a load of such a file (scenario 1);
- the three integration files pass with the expected text of
  [contracts/refusal-text.md](contracts/refusal-text.md). They hold ten of the thirteen tests that
  asserted the text before this work.

## 5. The links are stored, read and deleted

```bash
uv run pytest backend/tests/component/core/schema_change/
uv run pytest backend/tests/component/graphql/queries/test_schema_change.py
```

Expect:

- `create_migration_records` writes one edge for each cause, with its `cause` property;
- a cause whose operation is not stored leaves the migration record without that link;
- the page of an operation holds its count and its migrations in order, and a second page with an
  offset holds the rest (User Story 1, scenario 4);
- after the deletion of a branch, no edge of the new type is left;
- the GraphQL field returns the shape of
  [contracts/graphql-operation-migrations.md](contracts/graphql-operation-migrations.md).

## 6. A load stores the links through the migration flow

```bash
uv run pytest backend/tests/functional/schema_change/test_schema_change_history.py
```

Expect: after a load that sets `unique: true` on an attribute, the operation lists
`attribute.unique.update` as `STATED` and `node.uniqueness_constraints.update` as `DERIVED`
(User Story 1, scenario 1). In this tier the migration flow runs in the process of the test, so
the causes do not travel in the payload of the flow. Section 7 covers the payload that a task
worker receives. In the same file,
`test_step05_load_refused_for_a_constraint_the_nodes_fail_stores_nothing` loads a file that makes
an attribute unique while two nodes share its value, and asserts the two lines of the refusal and
that the schema change history is unchanged.

## 7. The causes reach a task worker

```bash
uv run pytest backend/tests/integration_docker/test_schema_migration.py
```

Expect: after the load of the test, the `migrations` of an operation hold the migrations that the
task worker ran, with the cause of each. In the functional tier the migration flow runs in the
process of the test, so only this test carries the causes in the payload of the flow.

## 8. The time of schema processing and of a load

```bash
uv run pytest backend/tests/benchmark/test_schemabranch_process.py backend/tests/benchmark/test_schema_candidate_builder.py --benchmark-only
```

Run it on the commit before the first change and on the last commit, on the same machine. The two
files hold three benchmarks. Report the six results in the pull request (SC-004).

## 9. By hand, on a development stack

1. Load a schema with a kind that has the attribute `serial`, and create two nodes with the same
   serial.
2. Check a file that sets `unique: true` on `serial`:
   `infrahubctl schema check <file>`. Expect the two lines of the refusal contract before the
   messages.
3. Change the serial of one node, load the file, and run the query of the GraphQL contract. Expect
   the two migrations under the operation, one `STATED` and one `DERIVED`.

## Generated files and documents to refresh before the pull request

```bash
uv run invoke schema.generate-graphqlschema
cd frontend/app && pnpm codegen && pnpm codegen:graphql
uv run invoke format
uv run invoke lint
uv run invoke docs.validate
```

- `dev/knowledge/backend/schema-changes.md` describes the new edge and the reads, and
  `dev/knowledge/backend/schema-change-causes.md` the causes and the derivation records.
- `dev/guidelines/backend/checklist.md` and `backend/AGENTS.md` state the rule of
  [contracts/derivation-records.md](contracts/derivation-records.md) for a step of schema
  processing.
- `docs/docs/schema/create-and-load.mdx` shows the line of a refusal that names the cause. Run
  `uv run invoke docs.lint` after the change.
- A changelog fragment, made with the `creating-changelog-entries` skill, for the changed refusal
  text. The new GraphQL field gets none while the schema change history has no fragment
  (`pr-notes.md`, "Changelog"; decision of the owner, [research.md](research.md), R10).
