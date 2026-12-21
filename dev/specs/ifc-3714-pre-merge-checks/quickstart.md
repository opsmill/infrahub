# Quickstart: validate the pre-merge result

**Feature**: `ifc-3714-pre-merge-checks` | **Contract**: [contracts/graphql.md](contracts/graphql.md) | **Data model**: [data-model.md](data-model.md)

## Prerequisites

- A running Docker daemon (the component and functional tests start their database with
  testcontainers).
- `uv sync --all-groups`.
- Run one Docker-backed suite at a time: they share a database.

## Automated validation

Run only the tests of the part that changed. The paths are the ones the plan creates.

```bash
# Rules of the record, the calculator and the state reader (no database)
uv run pytest backend/tests/unit/core/schema_change/before_merge

# Statements of the result, the selection hash, the graph migration
uv run pytest backend/tests/component/core/schema_change/before_merge
uv run pytest backend/tests/component/core/migrations/graph/test_087_delete_schema_validators.py

# Query and mutation
uv run pytest backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py
uv run pytest backend/tests/component/graphql/mutations/test_schema_change_before_merge_result_calculate.py

# Acceptance scenarios, and the SC-001 and count checks inside the merge tests
uv run pytest backend/tests/component/core/merge/test_before_merge_result.py
uv run pytest backend/tests/component/core/merge/test_merge_migration_scope.py

# The one test through the API
uv run pytest backend/tests/functional/schema_change/test_before_merge_result.py
```

Expected: every test passes; the SC-001 check inside the merge tests reports no merge where the
result and the merge disagree, apart from the cases the specification excludes.

## Manual scenario 1: a validation that would fail (User Story 1, scenario 1)

1. Start the stack (`uv run invoke dev.build`, `uv run invoke dev.start`) and load a schema with
   `DcimDevice.serial` optional.
2. Create the branch `serial-mandatory`, and on it load the schema with `serial` mandatory.
3. On `main`, create a device with no serial.
4. Create a proposed change from `serial-mandatory` to `main` and wait for its checks.
5. Send, on the branch `serial-mandatory`:

   ```graphql
   query {
     InfrahubSchemaChangeBeforeMergeResult {
       status stage out_of_date refusals
       steps { edges { node { status summary validations { edges { node {
         constraint_name result failing_nodes { total hidden_count edges { node { id kind } } }
       } } } } } }
       data_validations { count }
     }
   }
   ```

Expected: `status: DONE`, one step `WOULD_FAIL`, one validation `FAILED` with `total: 1` and the ID
of the device. No `CoreSchemaValidator` exists for the proposed change.

6. Merge the proposed change.

Expected: the merge is refused before any write, and names the same validation.

7. Send the query as an account with no `view` permission on `DcimDevice`.

Expected: `total: 1`, `hidden_count: 1`, no edge.

## Manual scenario 2: a data-diff constraint (User Story 1, scenario 2)

1. With `name` unique on `DcimDevice` and no schema change on the branch, create `edge-01` on
   `main` and on the branch.
2. Run the checks of the proposed change, then send the query with
   `data_validations { edges { node { constraint_name result failing_nodes { total } } } }`.

Expected: `status: DONE`, no step, one data validation `FAILED`. The merge is refused the same way.

## Manual scenario 3: out of date, stage and a stopped worker (User Story 3)

1. After a `DONE` result, load a schema change on `main`. Expected: `out_of_date: true`, and no
   new calculation task for the branch.
2. Request a calculation on `serial-mandatory` and immediately run the query from scenario 1.

   ```graphql
   mutation { SchemaChangeBeforeMergeResultCalculate { ok started task { id } } }
   ```

   Expected: `started: true`; the query returns `status: RUNNING` and a `stage`, first "Waiting for
   a worker to start the calculation"; a second request returns `started: false` with the same task.
3. Stop the task worker while a calculation runs, and wait 60 seconds. Expected: the query returns
   `status: FAILED` with the error that the calculation stopped; a request returns `started: true`.

## Manual scenario 4: the upgrade (SC-004)

1. On a database of the previous graph version with a failing Schema Integrity validator on an open
   proposed change, run `infrahub upgrade`.
2. Count the remaining records with `MATCH (n) WHERE n:CoreSchemaValidator OR n:CoreSchemaCheck RETURN count(n)`.
3. Query both deprecated kinds as an administrator.

   ```graphql
   query {
     CoreSchemaValidator { count }
     CoreSchemaCheck { count }
   }
   ```

The database count and both GraphQL counts should be zero. The upgrade deletes the records
and keeps both kinds available. On a branch with no saved result,
`InfrahubSchemaChangeBeforeMergeResult` returns `null`.

## Before pushing

```bash
uv run invoke format
uv run invoke lint
uv run invoke backend.generate
uv run invoke schema.generate-graphqlschema
(cd frontend/app && pnpm codegen && pnpm codegen:graphql)
uv run invoke docs.generate && uv run invoke docs.validate
```
