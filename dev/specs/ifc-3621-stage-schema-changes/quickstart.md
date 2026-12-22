# Quickstart: validate staging, the impact, the apply and the refusals

How to prove the feature works end to end. The request and response shapes are in
[contracts/rest-api.md](contracts/rest-api.md) and
[contracts/staged-schema-change.graphql](contracts/staged-schema-change.graphql); the records are
in [data-model.md](data-model.md).

## Prerequisites

- A running development stack: `uv run invoke dev.start`, with the API on `http://localhost:8000`.
- An API token of an account with `manage_schema` and `edit_default_branch`, in `INFRAHUB_API_TOKEN`
  (the development stack's admin token is `06438eb2-8019-4776-878c-0941b1f1d1ec`).
- A second token of an account without `manage_schema`, in `INFRAHUB_READER_TOKEN`. An account
  created with `CoreAccountCreate` and added to no group has no permission; its token is the
  `access_token` of `POST /api/auth/login`, sent as `Authorization: Bearer`.
- A device schema loaded on `main`. `models/base/` defines no `DcimDevice` and no `serial` (its
  device is `InfraDevice`, without a serial), so load this `device.yml` with
  `uv run infrahubctl schema load device.yml`. `DcimVendor` is the kind that section 3, step 6
  removes.

  ```yaml
  ---
  version: "1.0"
  nodes:
    - name: Device
      namespace: Dcim
      human_friendly_id: ["name__value"]
      attributes:
        - name: name
          kind: Text
          unique: true
        - name: serial
          kind: Text
          label: Serial
          optional: true
    - name: Vendor
      namespace: Dcim
      attributes:
        - name: name
          kind: Text
          unique: true
  ```

The sections run in order on the same stack: a later section starts from the branch that the
earlier sections left. `SchemaChangeStagedApply` and `SchemaChangeStagedDiscard` take the `id` of the
staged change as `schema_change_id`; `SchemaChangeStagedImpactCalculate` takes no argument.

Run the automated tests of each scenario with:

```bash
uv run pytest backend/tests/unit/core/schema_change/staging/
uv run pytest backend/tests/component/core/schema_change/ backend/tests/component/graphql/ -k staged
uv run pytest backend/tests/functional/schema_change/test_staged_schema_change.py
```

Run Docker-backed suites one at a time when they share a database.

## 1. Stage a change and read its impact (User Story 1)

1. Create the branch `add-serial` and 12 `DcimDevice` nodes on it with no `serial`.
2. Write `serial-mandatory.yml`, a schema file that sets `optional: false` on `serial` of `DcimDevice`.
3. Stage it:

   ```bash
   curl -s -X POST "http://localhost:8000/api/schema/stage?branch=add-serial" \
     -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" -H "Content-Type: application/json" \
     -d "{\"schemas\": [$(yq -o=json serial-mandatory.yml)]}"
   ```

   Expected: `202` with a `schema_change_id` and a `task_id`.
4. Before and after step 3, read `GET /api/schema/summary?branch=add-serial` and the count of
   `DcimDevice` nodes. Expected: both unchanged.
5. When the task ends, query the staged change on the branch:

   ```graphql
   query {
     InfrahubSchemaChange(status: [STAGED]) {
       edges { node {
         id expected_version
         operations { edges { node { position operation_type kind element_name property_name } } }
         impact {
           status out_of_date invalid_operations { position reason } schema_error
           data_changed
           steps { edges { node {
             status
             migrations { edges { node { migration_name kind_counts { kind node_count deleted_count } } } }
             validations { edges { node { constraint_name result
               failing_nodes { total hidden_count edges { node { id } } } } } }
           } } }
         }
       } }
     }
   }
   ```

   Send it to `http://localhost:8000/graphql/add-serial`. Expected: `status: DONE`, `out_of_date: false`,
   the step `WOULD_FAIL`, every constraint checked (passed ones with a total of 0), and
   `attribute.optional.update` with 12 failing nodes.
6. Query again with `INFRAHUB_READER_TOKEN`, which lacks the view permission on `DcimDevice`.
   Expected: the same totals, `hidden_count: 12`, and no node ID.
7. Query without a token while anonymous read access is on. Expected: refused.

## 2. Replace, ignore, recalculate and discard (User Story 1)

1. Stage a second file. Expected: one staged change with a new ID, and its own impact.
2. Stage a file equal to the branch's current schema. Expected: `schema_change_id: null`, and the
   staged change of step 1 and its impact unchanged.
3. Run `SchemaChangeStagedImpactCalculate`. Expected: a task ID, and a new impact `WAITING`, then
   `RUNNING`, then `DONE`. The `task_id` of the impact stays `null` until the worker starts the calculation.
4. Stage again while that calculation runs. Expected: only the new change's impact is stored.
5. `main` holds no device, because section 1 created them on `add-serial`: create 30 `DcimDevice`
   nodes on `main` and set a serial on each. Expected: `data_changed` stays false. Then set a serial
   on 4 devices on `add-serial`. Expected: `data_changed: true`, and `out_of_date` stays false.
6. Load another schema on `add-serial` without `force`. Expected: `422` with "A schema change is
   staged on branch 'add-serial'. ...". Load it again with `force=true`. Expected: `200`, and
   `out_of_date: true`.
7. Run `SchemaChangeStagedDiscard`. Expected: no staged change, no impact, and the branch's schema
   unchanged.

## 3. Invalid operations (FR-009)

1. Stage a change that sets the label of `serial` from "Serial" to "Serial number".
2. Load a schema with `force=true` that sets the label to "S/N", then recalculate. Expected:
   `invalid_operations` holds one entry with the position of the label operation,
   `VALUE_CHANGED` and "S/N".
3. Run `SchemaChangeStagedApply`. Expected: the mutation returns a task, and the task fails. The
   schema change stays `STAGED`, and its `steps` list an `APPLY` application `REFUSED` with the
   error "The operation at position 0 of the staged schema change no longer fits the schema of the
   branch: the property that it changes no longer has the previous value stored in the operation.",
   then "Stage the schema change again.".
4. Call `GET /api/schema?branch=add-serial&staged=true`. Expected: `422` with one error that names
   the operation at position 0 and `value_changed`, and holds `position`, `reason` and
   `current_value: "S/N"` in its `extensions`.
5. Discard, stage a change that adds the attribute `asset_tag` to `DcimDevice`, load a schema with
   `force=true` that adds `asset_tag` too, and recalculate. Expected: one entry `ELEMENT_EXISTS`
   whose current value is the branch's definition of `asset_tag`.
6. Discard, stage a change that adds a relationship from `DcimDevice` to a kind, load a schema with
   `force=true` that removes that kind (`DcimVendor` with `state: absent`), and recalculate.
   Expected: `invalid_operations` empty and `schema_error` "Unable to find the schema 'DcimVendor' in
   the registry"; the task of `SchemaChangeStagedApply` fails, with an `APPLY` application
   `REFUSED` whose error starts with "The schema that the staged schema change produces is not
   valid:"; `staged=true` returns `422` with "The schema change staged on branch 'add-serial' would
   produce a schema that is not valid: ...".

## 4. Apply (User Story 2)

1. Discard the change of section 3, and stage "make `serial` mandatory" on `add-serial`. Expected:
   the devices without a serial fail it: 8, because section 2, step 5 set a serial on 4 of the 12.
   After section 3 the file also changes the label of `serial`, so the change has two operations.
2. Run `SchemaChangeStagedApply`. Expected: the task ends, the schema change is still `STAGED`, and
   its `steps` list an `APPLY` application `REFUSED` whose error names the failing validation and
   its 8 objects.
3. Set a serial on the devices that fail it and apply again. Expected: the schema change is
   `APPLIED` with the version that `expected_version` returned, its impact is `null`, the branch
   holds no staged change, and the branch's schema has `serial` mandatory.
4. Compare the migration counts of the impact read before step 3 with the nodes and values that the
   apply changed, read from the data of the branch. Expected: the same nodes per kind and values
   deleted (SC-002). The migration records of the apply hold no counts: their `kind_counts` is
   `[]` for every migration that ran ("Empty for a migration that ran" in the GraphQL schema), so
   compare with the data. `attribute.optional.update` changes no node and its impact lists `[]`;
   to compare non-empty counts, stage a file that adds an attribute with a `default_value`: the
   impact lists `node.attribute.add` with `node_count: 12` for `DcimDevice`, and after the apply the
   12 devices hold the default value.

## 5. Refusals while a change is staged (User Story 2)

On a branch with a staged change. The three merge actions take no `force` argument; GraphQL
refuses an unknown argument before the mutation runs:

| Action | Without `force` | With `force` |
| --- | --- | --- |
| `BranchMerge` of the branch | refused with "... before you merge the branch." | — |
| `CoreProposedChangeMerge` of a proposed change of the branch | refused with "... before you merge the proposed change."; the proposed change stays `open` | — |
| `CoreProposedChangeUpdate` with the state `merged` (the merge button of the web interface) | refused with "... before you merge the proposed change."; the proposed change stays `open` | — |
| `POST /api/schema/load` on the branch | refused (`422`) | accepted; the impact reads `out_of_date` |
| `SchemaDropdownAdd`, `SchemaDropdownRemove`, `SchemaEnumAdd`, `SchemaEnumRemove` on the branch | refused | accepted |
| A merge of another branch into `main` while a change is staged on `main` | accepted | — |
| A rebase of the branch | accepted | — |

Also check:

- A Git repository sync on the branch loads its schema, and the impact reads `out_of_date` (FR-016;
  needs the SDK pull request).
- An account without `manage_schema` is refused for stage, recalculate, apply and discard.
- Stage, recalculate and apply are refused on a merged branch, a branch that needs a rebase, and
  during a merge; discard is refused on a merged branch, during an apply and after an apply stopped
  (section 8) only.
- Deleting the branch deletes the staged change and its impact (FR-019).
- Last, on the branch of the merge rows: discard the staged change and run `BranchMerge` again.
  Expected: the merge is accepted.

## 6. The staged schema view (User Story 3)

1. Section 4 made `serial` mandatory on `add-serial`, so stage a change that the branch does not
   have yet, for example the label "Serial number" on `serial`. Call
   `GET /api/schema?branch=add-serial&staged=true`,
   `GET /api/schema/summary?branch=add-serial&staged=true` and
   `GET /api/schema/DcimDevice?branch=add-serial&staged=true`. Expected: the schema with the new
   label, in the format of the calls without `staged`. Before the staging, the same calls return
   `404` with "No schema change is staged on branch 'add-serial'. Stage schema files on the branch
   with POST /api/schema/stage, or read the schema without staged=true.".
2. Apply the change and call `GET /api/schema?branch=add-serial` and
   `GET /api/schema/summary?branch=add-serial`. Expected: the same hashes as step 1, and the same
   schema apart from the order of `attributes` and `relationships`, which a process that reads the
   kind from the database again does not keep. This holds for a change of properties only: for a change that adds an attribute, the added attribute
   has `"id": null` in step 1, the hashes of the kind and `main` differ, and the order of the
   `attributes` list can differ (the added attribute is last in step 1).
3. With two API workers, stage again through one and read `staged=true` through the other. Expected:
   the new staged schema on the first call.
4. Read `staged=true` as an anonymous session with anonymous read access on. Expected: accepted.

## 7. Benchmarks (SC-001, SC-003)

```bash
uv run pytest backend/tests/benchmark/intensive/test_staged_schema_impact.py backend/tests/benchmark/intensive/test_staged_schema_reads.py -s
```

Expected: the times of `POST /api/schema/check` on the commit before this work and of the
calculation, by part, with no threshold; the time of the first `staged=true` call on a worker, which processes the schema once, and a
repeated call that takes the same time as a call without it. Each benchmark also runs on the large schema it generates. Put the SC-001 numbers in
pull request 2 of the stack and the SC-003 numbers in pull request 4 ([plan.md](plan.md),
"Delivery order").

## 8. A worker that stops during an apply (FR-021)

This test is manual (owner, 2026-12-12): no Integration Docker test covers it. Run it on the local
stack of the prerequisites, with one task worker so the apply and its migrations run on it.

1. On `add-serial`, create enough `DcimDevice` nodes that the migrations of the staged change take
   several seconds, and stage a change whose migrations change them, for example removing an
   attribute that each device sets.
2. Read the branch's schema hash (`GET /api/schema/summary?branch=add-serial`) and the number of
   devices that still have the attribute.
3. Run `SchemaChangeStagedApply`. While the migration task runs, stop the worker:
   `docker compose -p <project> kill task-worker`.
4. Start the worker again. Expected: stage, `SchemaChangeStagedImpactCalculate`,
   `SchemaChangeStagedApply` and `SchemaChangeStagedDiscard` on `add-serial` are refused. Until
   `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS` (180 seconds by default) have passed since the apply
   started, the refusal reads "An apply of the schema change staged on branch 'add-serial' is
   running." and names no command. Wait for the end of the grace period: the refusal then names
   `infrahub recover apply add-serial`. A schema load on another branch waits, because the stopped
   apply still holds the global schema lock. While the apply is stopped,
   `GET /api/schema/summary?branch=add-serial` on the API server can return the hash of step 2,
   because the API server did not receive the schema update event of the apply; the hash stored on
   the branch is then the hash after the update.
5. Run `uv run infrahub recover apply add-serial` in the server container.
   - When the worker was stopped during a migration, expected: the run refuses the recovery, prints
     "The stopped apply on branch 'add-serial' was not recovered. A migration of the apply is
     recorded as waiting or running. Wait in the task list until every task 'Apply schema
     migrations' of the branch is COMPLETED, FAILED, CANCELLED or CRASHED, then run the recovery
     again with --force.",
     asks for no confirmation, and exits with status 1. In the task list, the task
     `Apply schema migrations` of `add-serial` stays `RUNNING` until the task manager sets it to
     `CRASHED`, a few minutes after the worker stopped. Then run
     `uv run infrahub recover apply add-serial --force`.
   - Expected from the run that recovers: a preview of the apply to roll back, a confirmation
     prompt, then one line that reports the recovery.
6. Expected after the recovery:
   - the schema hash of step 2, in `GET /api/schema/summary?branch=add-serial` and on the branch,
     and the attribute values of step 2;
   - the schema change `STAGED`, and in its `steps` an `APPLY` application `FAILED` with the error
     "The worker that ran the apply stopped before the apply ended.";
   - stage, recalculate, apply and discard accepted again, and a schema load on another branch
     accepted.
7. Run `uv run infrahub recover apply add-serial` again. Expected: nothing to recover, and no change.
8. Repeat steps 3 to 6, stopping the worker after the migrations end but before the apply returns
   (for example with a breakpoint in the final step). Expected: the same result, except that the
   first run of step 5 recovers the apply without `--force`.
