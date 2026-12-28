# Backend test plan: stage, apply and discard a schema change, and the pre-merge schema checks (IFC-3590)

Draft of 2026-12-28. Epic: [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590). Product idea: [INFP-719](https://opsmill.atlassian.net/browse/INFP-719).

The commands and the expected results in this draft come from the customer guides, the knowledge documents, the code and the automated tests on `develop` at `7c9cf1706e`. Nobody has run the steps on a running instance yet. The first run corrects the expected results where Infrahub answers differently, and each difference is either a correction of this plan or a bug.

## Summary

- Problem: the backend of the epic is merged into `develop`, and the only QA plans are for the web interface ([ENG-213](https://opsmill.atlassian.net/browse/ENG-213), [ENG-214](https://opsmill.atlassian.net/browse/ENG-214)). They do not check what `infrahubctl`, the Python SDK, the REST API and the GraphQL API return, and they use one kind of schema change.
- What is needed: a tester stages, views, recalculates, applies and discards a schema change through the API, and requests the pre-merge schema checks of a branch with and without a proposed change. The tester compares each answer with the expected result below, and compares each pre-merge result with what the merge then does.
- Decided on 2026-12-28 by Aaron McCarty:
  - The plan is kept in the repository, in this directory. It is not published to Notion or Jira.
  - An agent runs the plan. It reads the linked guides for the steps that this plan does not spell out, such as the creation of an account.
  - The test of a large branch is a second run, in "Scale testing".
  - The upgrade scenarios are saved for later, with or without open branches.
- Not decided yet: whether the changes of the epic that this plan does not cover need a manual test plan of their own. See "Scope".

## Scope

### Covered by this plan

- Stage a schema change on a branch with `infrahubctl`, the Python SDK and the REST API ([IFC-3621](https://opsmill.atlassian.net/browse/IFC-3621), [#12193](https://github.com/opsmill/infrahub/pull/12193)).
- View the impact of a staged schema change, recalculate it, and view the schema that it would produce.
- Apply a staged schema change, and read what the apply recorded.
- Discard a staged schema change.
- The actions that Infrahub refuses on a branch that holds a staged schema change.
- The pre-merge schema checks of a branch, which replace the Schema Integrity check of a proposed change ([IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714), [IFC-3693](https://opsmill.atlassian.net/browse/IFC-3693), [IFC-3624](https://opsmill.atlassian.net/browse/IFC-3624)).
- Agreement between a pre-merge result and the merge of the same branch.

### Covered by ENG-213 and ENG-214, and not repeated here

- The Staged Schema page, the banner, the dialogs to apply and discard, and keyboard and layout checks.
- The Schema Migrations page and the links between revisions.
- The Pre-merge schema checks item of the CI Pipeline tab, the Check again button, and the display of a result that is out of date.
- The rebase from the proposed change (ENG-214, blocked by [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692)).

Scenarios 4 and 9 of this plan use the same kind of schema change as ENG-213 (an attribute that becomes mandatory). They check the API answers and the stored records, which ENG-213 does not read.

### Changes of the epic that this plan does not cover

These changes are merged. The plan uses them to verify results, and has no scenario of its own for them.

- The schema change history of a plain `schema load`, of a failed load, and of a dropdown or enum mutation ([IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614)). Automated tests: `backend/tests/functional/schema_change/test_schema_change_history.py`.
- The order of the schema changes in a merge, and the rollback and recovery of a failed merge ([IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623), [IFC-3631](https://opsmill.atlassian.net/browse/IFC-3631)). Automated tests: `backend/tests/functional/schema_change/test_merge_ordered_schema_changes.py`, `backend/tests/component/core/merge/`.
- The fixed phases of the migrations of one load ([IFC-3616](https://opsmill.atlassian.net/browse/IFC-3616)), and the refusal of a load that frees a name and gives it to another attribute or kind ([IFC-3597](https://opsmill.atlassian.net/browse/IFC-3597)).
- The schema change that `infrahub upgrade` stores for a core schema update ([IFC-3620](https://opsmill.atlassian.net/browse/IFC-3620)).

Whether these need a manual test plan of their own is not decided.

## Environment

- Build: `develop` at `7c9cf1706e` or later. The build must contain [#12193](https://github.com/opsmill/infrahub/pull/12193) (`infrahubctl schema load --stage`) and [#12201](https://github.com/opsmill/infrahub/pull/12201) (the field `target_branch` of a schema change application).
- Instance: new and disposable. The steps change the schema of the default branch. Never use a shared demo or a production instance.
- Tools: Docker, `uv`, `curl`, `jq`, and the checkout of the build with its submodules, for `infrahubctl`.
- Accounts and their tokens. [Manage accounts and permissions](https://github.com/opsmill/infrahub/blob/develop/docs/docs/deploy-manage/user-management/permissions-roles/manage-accounts-and-permissions.mdx) gives the steps to create an account, a group, a role and a permission. [Permissions](https://github.com/opsmill/infrahub/blob/develop/docs/docs/reference/permissions.mdx) lists the permissions and the default groups and roles. [Managing API tokens](https://github.com/opsmill/infrahub/blob/develop/docs/docs/deploy-manage/user-management/managing-api-tokens.mdx) gives the steps to create a token.
  - The default administrator, for all scenarios.
  - `qa-user`: a new account in the default group Infrahub Users. Its role General Access holds `manage_schema` and does not hold `edit_default_branch`.
  - `qa-reader`: an account in a new group, whose role holds `object:*:*:view:allow_all` and no global permission. It can view `LabDevice` nodes and cannot manage the schema.
  - `qa-noview`: an account in a new group, whose role holds no `view` permission on `LabDevice`.
- Record for each difference: the request, the complete answer, the branch, and the ID of the task when there is one.

## Setup

1. Start the instance, unless Engineering supplied one.

    ```bash
    uv sync --all-groups
    uv run invoke dev.build
    uv run invoke dev.start --wait
    ```

2. Set the address and a token of the administrator, and define the helper that sends a GraphQL request to the endpoint of a branch.

    ```bash
    export INFRAHUB_ADDRESS=http://localhost:8000
    export INFRAHUB_API_TOKEN=<token of the administrator>
    export QA="$HOME/infp-719-backend-qa"
    mkdir -p "$QA"

    gql() {
      curl -s "$INFRAHUB_ADDRESS/graphql/$1" \
        -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" -H "Content-Type: application/json" \
        -d "$(jq -n --arg q "$2" '{query: $q}')" | jq
    }
    ```

3. Write the schema files in `$QA`. Each file after `base.yml` holds only the kind and the attribute that it changes.

    `base.yml`:

    ```yaml
    ---
    version: "1.0"
    nodes:
      - name: Device
        namespace: Lab
        human_friendly_id: ["name__value"]
        attributes:
          - name: name
            kind: Text
            unique: true
          - name: serial
            kind: Text
            optional: true
          - name: role
            kind: Text
            optional: true
          - name: status
            kind: Dropdown
            optional: true
            choices:
              - name: active
              - name: planned
    ```

    The other files have this form, with the attribute of the list below:

    ```yaml
    ---
    version: "1.0"
    nodes:
      - name: Device
        namespace: Lab
        attributes:
          - name: serial
            kind: Text
            optional: false
    ```

    - `require-serial.yml`: `serial`, `kind: Text`, `optional: false` (the example above)
    - `relabel-serial.yml`: `serial`, `kind: Text`, `label: "Serial number"`
    - `relabel-role.yml`: `role`, `kind: Text`, `label: "Device role"`
    - `remove-serial.yml`: `serial`, `kind: Text`, `state: absent`
    - `remove-role.yml`: `role`, `kind: Text`, `state: absent`
    - `add-asset-tag.yml`: `asset_tag`, `kind: Text`, `optional: true`
    - `add-support-tier.yml`: `support_tier`, `kind: Text`, `optional: true`
    - `add-owner-team.yml`: `owner_team`, `kind: Text`, `optional: true`
    - `add-notes.yml`: `notes`, `kind: Text`, `optional: true`

4. Load the base schema on the default branch, create two devices on it, then create the branches of scenarios 1 to 8.

    ```bash
    uv run infrahubctl schema load --branch main "$QA/base.yml"
    gql main 'mutation { a: LabDeviceCreate(data: {name: {value: "core-1"}, serial: {value: "C-1"}, role: {value: "core"}}) { ok } b: LabDeviceCreate(data: {name: {value: "core-2"}, serial: {value: "C-2"}, role: {value: "core"}}) { ok } }'
    for b in qa-stage qa-discard qa-guard qa-invalid qa-other; do uv run infrahubctl branch create "$b"; done
    ```

5. On `qa-stage`, create three devices: two with the same serial and one with no serial.

    ```bash
    gql qa-stage 'mutation { a: LabDeviceCreate(data: {name: {value: "dev-1"}, serial: {value: "SN-1"}, role: {value: "leaf"}}) { ok } b: LabDeviceCreate(data: {name: {value: "dev-2"}, serial: {value: "SN-1"}, role: {value: "spine"}}) { ok } c: LabDeviceCreate(data: {name: {value: "dev-3"}}) { ok } }'
    ```

### Queries used in several scenarios

`STAGED`, the staged schema change of a branch and its impact:

```graphql
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node {
      id status expected_version
      operations { edges { node { position operation_type kind element_name property_name value previous_value } } }
      impact {
        id status stage error task_id calculated_at out_of_date data_changed schema_error
        invalid_operations { position reason current_value }
        steps { edges { node {
          status
          migrations { edges { node { migration_name path kind_counts { kind node_count deleted_count } kind_counts_unknown_reason } } }
          validations { edges { node { constraint_name path result error failing_nodes { total count hidden_count edges { node { id kind display_label } } } } } }
        } } }
      }
    } }
  }
}
```

`RECORD`, one schema change with the record of each apply. Replace `<id>`:

```graphql
query {
  InfrahubSchemaChange(ids: ["<id>"]) {
    edges { node {
      id name version status applied_at expected_version impact { status }
      steps { edges { node {
        status error
        application { type status target_branch at error }
        migrations { edges { node { migration_name path status } } }
      } } }
    } }
  }
}
```

`PREMERGE`, the pre-merge result of a branch:

```graphql
query {
  InfrahubSchemaChangeBeforeMergeResult {
    id status stage error task_id calculated_at calculated_by out_of_date data_changed refusals
    steps { count edges { node {
      position direction status summary error target_version
      schema_change { name branch version }
      migrations { edges { node { migration_name path kind_counts { kind node_count deleted_count } kind_counts_unknown_reason } } }
      validations { edges { node { constraint_name result failing_nodes { total count hidden_count edges { node { id kind display_label } } } } } }
    } } }
    data_validations { count edges { node { constraint_name path result failing_nodes { total count hidden_count edges { node { id kind display_label } } } } } }
  }
}
```

Send a query with `gql <branch> '<query>'`, or in the GraphQL sandbox of the web interface with the branch selected.

## Scenarios for a staged schema change

Guide for the documentation check of scenarios 1 to 8: [Stage a schema change](https://github.com/opsmill/infrahub/blob/develop/docs/docs/schema/stage-a-schema-change.mdx) and [Staged schema changes](https://github.com/opsmill/infrahub/blob/develop/docs/docs/schema/staged-schema-changes.mdx).

### 1. Stage a schema file with infrahubctl, the REST API and the Python SDK

What this checks: the three ways to stage give the same staged schema change, the branch does not change, and a second staging replaces the first.

Steps:

- [ ] Record the schema hash of the branch: `curl -s "$INFRAHUB_ADDRESS/api/schema/summary?branch=qa-stage" | jq .main`.
- [ ] Run `uv run infrahubctl schema load --stage --branch qa-stage "$QA/require-serial.yml"`. Record the task ID that the command prints.
- [ ] Send `STAGED` to `qa-stage` until `impact.status` is `DONE`. Record the `id` of the schema change.
- [ ] Read the schema hash again, and read `dev-3` with `gql qa-stage 'query { LabDevice { edges { node { name { value } serial { value } } } } }'`.
- [ ] Read the event: `gql qa-stage 'query { InfrahubEvent(event_type: ["infrahub.schema_change.staged"], branches: ["qa-stage"]) { edges { node { event branch occurred_at ... on SchemaChangeEvent { schema_change_id } } } } }'`.
- [ ] Stage the same file with the REST API:

    ```bash
    uv run python -c 'import json,sys,yaml; print(json.dumps({"schemas": [yaml.safe_load(open(f)) for f in sys.argv[1:]]}))' "$QA/require-serial.yml" > "$QA/stage.json"
    curl -s -X POST "$INFRAHUB_ADDRESS/api/schema/stage?branch=qa-stage" -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" -H "Content-Type: application/json" -d @"$QA/stage.json" | jq
    ```

- [ ] Stage two files in one request with the Python SDK. Use the script of the guide, with `schemas=[require_serial, add_asset_tag]` and `branch="qa-stage"`. Print `response.schema_change_id` and `response.task_id`.
- [ ] Send `STAGED` again until the impact is `DONE`.
- [ ] Stage a file that changes nothing: `uv run infrahubctl schema load --stage --branch qa-stage "$QA/base.yml"`.
- [ ] Run `uv run infrahubctl schema load --stage --wait 5 --branch qa-stage "$QA/require-serial.yml"` and read the exit code with `echo $?`.

Expected result:

- After the first staging: one schema change with the status `STAGED`, one operation on the property `optional` of the attribute `serial`, and an impact with one step whose status is `WOULD_FAIL`. The validation `attribute.optional.update` has the result `FAILED`, and `failing_nodes.total` is 1 (`dev-3`).
- The schema hash and the devices of the branch are the same before and after each staging.
- The task list holds one task "Calculate the impact of the staged schema change" for each staging that stored a schema change.
- The event names the `id` of the staged schema change.
- The REST API answers with HTTP 202, a `schema_change_id` that differs from the first one, a `task_id`, and a `diff`. `STAGED` then returns one schema change, with the new ID.
- After the staging of two files: two operations, and a migration `node.attribute.add` on `schema/LabDevice/asset_tag` with `node_count` 5 for `LabDevice` (three devices of the branch and two of the default branch).
- The staging of `base.yml` stores nothing: `infrahubctl` prints that nothing was staged, and `STAGED` returns the schema change of the previous step, with the same `id`.
- `--stage` with `--wait` exits with code 2 and sends nothing.

### 2. View the schema that the staged schema change would produce

What this checks: a script can read the schema of the branch as it would be after the apply, before anything changes.

Steps:

- [ ] Run `curl -s "$INFRAHUB_ADDRESS/api/schema/LabDevice?branch=qa-stage&staged=true" -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" | jq '.attributes[] | {name, optional}'`.
- [ ] Run the same request without `staged=true`.
- [ ] Run the request with `staged=true` on `qa-other`, which holds no staged schema change.

Expected result:

- With `staged=true`: `asset_tag` is in the list, and `serial` has `optional: false`.
- Without it: no `asset_tag`, and `serial` has `optional: true`.
- On `qa-other`: HTTP 404, "No schema change is staged on branch 'qa-other'. Stage schema files on the branch with POST /api/schema/stage, or read the schema without staged=true."

### 3. Find out that an impact is no longer current, and recalculate it

What this checks: `data_changed` and `out_of_date` tell the schema owner when the numbers are old, and a recalculation replaces the impact.

Steps:

- [ ] On `qa-stage`, create a fourth device with no serial: `gql qa-stage 'mutation { LabDeviceCreate(data: {name: {value: "dev-4"}}) { ok } }'`.
- [ ] Send `STAGED`. Record `impact.id`, `data_changed` and the total of failing nodes.
- [ ] Recalculate: `gql qa-stage 'mutation { SchemaChangeStagedImpactCalculate { ok task { id } } }'`. Send `STAGED` until the impact is `DONE`.
- [ ] Load a schema file on the branch without `--force`: `uv run infrahubctl schema load --branch qa-stage "$QA/relabel-serial.yml"`.
- [ ] Load it with `--force`, then send `STAGED`.
- [ ] Recalculate again, and send `STAGED` until the impact is `DONE`.

Expected result:

- After the new device: `data_changed` is `true`, `out_of_date` is `false`, and the total of failing nodes is still 1.
- After the recalculation: the impact has a new `id`, the total of failing nodes is 2, and `data_changed` is `false`. The `id` of the schema change is the same.
- The load without `--force` is refused: "A schema change is staged on branch 'qa-stage'. Apply it with SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard, or retry with force set to true."
- The load with `--force` is accepted, the schema change stays staged, and `out_of_date` is `true`.
- After the second recalculation, `out_of_date` is `false`.

### 4. Apply is refused while nodes fail, then succeeds after the fix without a recalculation

What this checks: an apply calculates the impact again, refuses when a node fails, changes nothing when it refuses, and records each attempt.

Steps:

- [ ] Read the `id` and the `expected_version` of the staged schema change with `STAGED`.
- [ ] Apply: `gql qa-stage 'mutation { SchemaChangeStagedApply(schema_change_id: "<id>") { ok task { id } } }'`.
- [ ] Wait until the task "Apply the staged schema change" ends in the task list. Read its error.
- [ ] Send `RECORD` to `qa-stage`.
- [ ] Give a serial to both devices: `gql qa-stage 'mutation { a: LabDeviceUpdate(data: {hfid: ["dev-3"], serial: {value: "SN-3"}}) { ok } b: LabDeviceUpdate(data: {hfid: ["dev-4"], serial: {value: "SN-4"}}) { ok } }'`.
- [ ] Do not recalculate. Apply again with the same `id`, and wait until the task ends.
- [ ] Send `RECORD`, then `STAGED`.
- [ ] Read the attributes of `LabDevice` on `qa-stage`, on `qa-other` and on `main` with `GET /api/schema/LabDevice?branch=<branch>`.
- [ ] On `qa-stage`, create a device with no serial.
- [ ] Read the events `infrahub.schema_change.applied` and `infrahub.schema.updated` of the branch with the `InfrahubEvent` query of scenario 1.

Expected result:

- First apply: the mutation returns `ok: true` and a task. The task fails with "The validation attribute.optional.update of the attribute 'serial' of 'LabDevice' failed for 2 objects. Cause: the change of 'optional' on the attribute 'serial' of 'LabDevice'." and "Fix the objects that fail these validations, and apply again."
- `RECORD` after the first apply: the schema change is still `STAGED`. It has one step with the status `NOT_REACHED`, whose application has the type `APPLY`, the status `REFUSED`, the `target_branch` `qa-stage`, and the same text in `error`. The schema hash of the branch has not changed.
- Second apply: the task completes. `RECORD` returns the status `APPLIED`, a `version` equal to the `expected_version` read before, an `applied_at`, and `impact: null`. The steps hold the refused apply and an applied one, whose migration `node.attribute.add` has the status `APPLIED`.
- `STAGED` returns no schema change.
- `LabDevice` on `qa-stage` has `asset_tag` and a mandatory `serial`. On `qa-other` and on `main` it has neither.
- The creation of a device with no serial on `qa-stage` is refused.
- The branch has one event `infrahub.schema_change.applied` and one `infrahub.schema.updated`. No such event exists for the refused apply.

### 5. Discard a staged schema change

What this checks: a discard deletes the staged schema change and its impact, and changes neither the schema nor the data.

Steps:

- [ ] On `qa-discard`, create a device with a role: `gql qa-discard 'mutation { LabDeviceCreate(data: {name: {value: "keep-1"}, role: {value: "leaf"}}) { ok } }'`.
- [ ] Stage the removal: `uv run infrahubctl schema load --stage --branch qa-discard "$QA/remove-role.yml"`. Send `STAGED` until the impact is `DONE`, and record the `id`.
- [ ] Discard with an ID that is not the staged one: `gql qa-discard 'mutation { SchemaChangeStagedDiscard(schema_change_id: "00000000-0000-0000-0000-000000000000") { ok } }'`.
- [ ] Discard with the recorded `id`.
- [ ] Send `STAGED`, send `gql qa-discard 'query { InfrahubSchemaChange { count edges { node { id name status } } } }'`, and read the role of `keep-1`.
- [ ] Read the event `infrahub.schema_change.discarded` of the branch.
- [ ] Discard again with the same `id`.
- [ ] Stage the file again, and discard at once, before the impact is `DONE`. Wait until the calculation task ends, then send `STAGED`.

Expected result:

- The impact of the removal lists a migration `node.attribute.remove` with `kind_counts` for `LabDevice`. The operation of the removal returns an empty `value` and an empty `previous_value` (known gap, [IFC-3740](https://opsmill.atlassian.net/browse/IFC-3740)).
- The discard with the wrong ID deletes nothing: "The schema change '00000000-0000-0000-0000-000000000000' is not the one staged on branch 'qa-discard'. Read the staged schema change of the branch again, and review it before you apply or discard it."
- The discard with the right ID returns `ok: true`. `STAGED` returns no schema change, the history of the branch holds no schema change with that `id`, and `keep-1` still has the role `leaf`.
- The event names the `id` of the discarded schema change.
- The second discard returns "No schema change is staged on branch 'qa-discard'."
- After a discard during the calculation, `STAGED` returns no schema change and no impact.

### 6. Actions that Infrahub refuses on a branch that holds a staged schema change

What this checks: a merge and a schema change of the branch are refused while a schema change is staged, and `force` overrides only the schema changes.

Steps:

- [ ] Stage on `qa-guard`: `uv run infrahubctl schema load --stage --branch qa-guard "$QA/add-asset-tag.yml"`. Wait until the impact is `DONE`.
- [ ] Add a dropdown choice without `force`: `gql qa-guard 'mutation { SchemaDropdownAdd(data: {kind: "LabDevice", attribute: "status", dropdown: "retired"}) { ok } }'`.
- [ ] Add it with `force: true` as an argument of the mutation, next to `data`. Send `STAGED`.
- [ ] Load a file that changes the schema of the branch, without `--force`: `uv run infrahubctl schema load --branch qa-guard "$QA/add-notes.yml"`.
- [ ] Merge the branch: `gql main 'mutation { BranchMerge(data: {name: "qa-guard"}) { ok } }'`.
- [ ] Create a proposed change from `qa-guard` into `main`, and wait until its pipeline ends. Send `PREMERGE` to `qa-guard`.
- [ ] Merge the proposed change: `gql main 'mutation { CoreProposedChangeMerge(data: {id: "<proposed change id>"}) { ok } }'`. Then read its state.
- [ ] Delete the branch: `gql main 'mutation { BranchDelete(data: {name: "qa-guard"}) { ok } }'`.

Expected result:

- The dropdown mutation without `force` returns the same refusal text as the schema load of scenario 3. With `force: true` it is accepted, the schema change stays staged, and `out_of_date` is `true`.
- The load without `--force` is refused with the same text.
- `BranchMerge` is refused: "A schema change is staged on branch 'qa-guard'. Apply it with SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard before you merge the branch." The branch stays open.
- The proposed change is created. The pre-merge result is `DONE`, and `refusals` holds the text of the `BranchMerge` refusal.
- `CoreProposedChangeMerge` is refused with a text that ends with "before you merge the proposed change.", and the proposed change stays `open`.
- The deletion of the branch is accepted.

### 7. A staged schema change whose operations no longer fit the schema of the branch

What this checks: when the schema of the branch changes under a staged schema change, the impact names the operation that no longer fits, and the apply refuses.

Steps:

- [ ] Stage on `qa-invalid`: `uv run infrahubctl schema load --stage --branch qa-invalid "$QA/require-serial.yml"`. Wait until the impact is `DONE`.
- [ ] Remove the attribute with a forced load: `uv run infrahubctl schema load --force --branch qa-invalid "$QA/remove-serial.yml"`.
- [ ] Recalculate, and send `STAGED` until the impact is `DONE`.
- [ ] Read the staged schema: `GET /api/schema/LabDevice?branch=qa-invalid&staged=true`.
- [ ] Apply, wait until the task ends, and send `RECORD`.
- [ ] Discard the staged schema change.

Expected result:

- The impact is `DONE` with no step. `invalid_operations` holds one entry with the position of the operation and the reason `ELEMENT_REMOVED`.
- The staged schema request answers with HTTP 422, with a message that names the position of the operation and says to stage the file again or to discard.
- The apply task fails with a text that names the operation and ends with "Stage the schema change again." The application has the status `REFUSED`, and the schema change stays `STAGED`.
- The discard is accepted.

### 8. Permissions, and other answers to check through the API

- [ ] No `manage_schema`: as `qa-reader`, `POST /api/schema/stage` on `qa-other` answers with HTTP 403, "You are not allowed to manage the schema". The mutations to recalculate, apply and discard are refused.
- [ ] Reading without `manage_schema`: with a schema change staged on a branch by the administrator, `qa-reader` reads it with `STAGED`, with its operations and its impact.
- [ ] Failing nodes of a kind the viewer cannot view: with a failing validation on a branch, `qa-noview` gets the `total` of failing nodes, no node in `edges`, and a `hidden_count` equal to the number of stored failing nodes.
- [ ] No token: `STAGED` without the `X-INFRAHUB-KEY` header is refused with "Authentication is required to perform this operation", also when anonymous read access is on.
- [ ] Default branch: `qa-user` stages on `main` and gets HTTP 403, "You are not allowed to change data in the default branch". The administrator stages `add-notes.yml` on `main`, reads the impact, and discards it.
- [ ] An ID from another branch: `RECORD` sent to `qa-other` with the `id` of the schema change applied on `qa-stage` returns no schema change.
- [ ] Page limits: `InfrahubSchemaChange(limit: 51)` is refused with "limit must be <= 50".
- [ ] Not valid file: a staging of a file with `kind: Nope` on an attribute answers with HTTP 422 and the error of a schema load. `infrahubctl` exits with code 1. A staged schema change that the branch holds stays.
- [ ] GraphQL error codes: record `extensions.code` and `extensions.http_status` of each refusal of scenarios 4 to 7. The reading of the code is that they return `UNDEFINED_ERROR` with the status 404, 409 or 422. Nobody has confirmed it on a running instance.

## Scenarios for the pre-merge schema checks

Guide for the documentation check of scenarios 9 to 14: [Pre-merge schema checks](https://github.com/opsmill/infrahub/blob/develop/docs/docs/proposed-changes/overview.mdx#pre-merge-schema-checks).

What changed in the calculation, from [IFC-3693](https://opsmill.atlassian.net/browse/IFC-3693) and the [pre-merge specification](https://github.com/opsmill/infrahub/blob/develop/dev/specs/ifc-3714-pre-merge-checks/spec.md):

- The check uses the plan of the merge: each stored schema change of both branches, as an ordered step. The Schema Integrity check used one combined schema.
- The validations of a step read the data of the branch and the current data of the default branch. The Schema Integrity check read the default branch as it was when the branch was created.
- The check runs for a branch with no data change. The Schema Integrity check did not run for such a branch.
- Infrahub stores one result for each branch. It creates no `CoreSchemaValidator` and no `CoreSchemaCheck` node.

### 9. Request the checks of a branch without a proposed change, and read the steps of both branches

What this checks: the result lists the schema changes of both branches in the order of the merge, counts the nodes each migration would change, and finds a failing node that exists only on the default branch.

Setup:

```bash
uv run infrahubctl branch create qa-merge
uv run infrahubctl schema load --branch qa-merge "$QA/add-asset-tag.yml"
uv run infrahubctl schema load --branch qa-merge "$QA/require-serial.yml"
gql qa-merge 'mutation { LabDeviceUpdate(data: {hfid: ["core-1"], role: {value: "edge"}}) { ok } }'
uv run infrahubctl schema load --branch main "$QA/add-support-tier.yml"
gql main 'mutation { LabDeviceCreate(data: {name: {value: "core-3"}}) { ok } }'
```

Steps:

- [ ] Send `PREMERGE` to `qa-merge` before any request.
- [ ] Request the checks: `gql qa-merge 'mutation { SchemaChangeBeforeMergeResultCalculate { ok started task { id } } }'`.
- [ ] Send `PREMERGE` until `status` is `DONE`. Record `id` and `calculated_at`.
- [ ] Query `gql qa-merge 'query { CoreSchemaValidator { count } }'`.

Expected result:

- Before the request, the query returns `null`.
- The mutation returns `started: true` and a task. The task list names it "Run the pre-merge schema checks".
- The result has three steps:
  - position 0, direction `DEFAULT_ON_BRANCH`, the addition of `support_tier`, status `PASSES`, with a migration `node.attribute.add` whose `node_count` for `LabDevice` is 1 (`core-1`, the node that the branch changed);
  - position 1, direction `BRANCH_ON_DEFAULT`, the addition of `asset_tag`, status `PASSES`, with a migration `node.attribute.add` whose `node_count` is 1 (`core-3`, the node created on the default branch after the branch);
  - position 2, direction `BRANCH_ON_DEFAULT`, the mandatory `serial`, status `WOULD_FAIL`, with a validation `attribute.optional.update` that failed for `core-3`.
- Each `BRANCH_ON_DEFAULT` step has a `target_version`, and the second is the first plus 1.
- `refusals` is empty, `out_of_date` is `false` and `data_changed` is `false`.
- `CoreSchemaValidator` returns a count of 0.

### 10. The merge refuses for the same reason as the result, and a passing result predicts the merge

What this checks: the pre-merge result and the merge agree, before and after the fix.

Steps:

- [ ] Merge the branch while the result is `WOULD_FAIL`: `gql main 'mutation { BranchMerge(data: {name: "qa-merge"}) { ok } }'`.
- [ ] Read the record of the merge: `gql main 'query { InfrahubSchemaChangeMergeApplication(source_branch: "qa-merge") { type status error steps { count } } }'`.
- [ ] Send `PREMERGE` to `qa-merge`.
- [ ] Give a serial to `core-3` on `main`, then send `PREMERGE`.
- [ ] Request the checks again, and send `PREMERGE` until the result is `DONE`. Record the `node_count` of each migration.
- [ ] Merge the branch.
- [ ] Send the query of the merge record again, with `steps { edges { node { direction status migrations { edges { node { migration_name status } } } } } }`.
- [ ] Read the history of the default branch: `gql main 'query { InfrahubSchemaChange { edges { node { name version status } } } }'`.
- [ ] Read `core-1` and the attributes of `LabDevice` on `main`.

Expected result:

- The first merge is refused before any write. Its text starts with the summary and the version of the schema change, names the validation `attribute.optional.update` of the attribute 'serial' of 'LabDevice', and ends with "Fix the objects that fail these validations, and merge again." The branch stays open.
- The merge record has the type `MERGE`, the status `REFUSED`, and the same text in `error`.
- The pre-merge result has a new `id`, and `calculated_by` is the account that merged.
- After the serial of `core-3`: `data_changed` is `true`, and the result still lists `core-3` as failing. Infrahub starts no calculation on its own.
- After the new request: a new `id`, and three steps with the status `PASSES`.
- The second merge completes. The merge record is `APPLIED` with three steps, and their migrations have the status `APPLIED`.
- The history of the default branch holds a copy of each of the two schema changes of the branch, with the next two versions of the default branch and names of the form `<version>_<summary>`.
- On `main`, `LabDevice` has `support_tier`, `asset_tag` and a mandatory `serial`, and `core-1` has the role `edge`.

### 11. A data change that breaks a constraint, with no schema change on either branch

What this checks: the result holds the constraints that the data changes of the branch require, apart from the steps.

Steps:

- [ ] Create `qa-data` from the default branch. Create a device `edge-1` with the serial `E-1` on `qa-data`, and a device `edge-1` with the serial `E-2` on `main`.
- [ ] Request the checks on `qa-data`, and send `PREMERGE` until the result is `DONE`.
- [ ] Merge the branch with `BranchMerge`.

Expected result:

- `steps.count` is 0.
- `data_validations` holds a uniqueness validation of `LabDevice` with the result `FAILED` and a failing node.
- The merge is refused: "Cannot merge because data constraints failed. See the pre-merge results on the source branch for details you have permission to view."

### 12. Both branches add the same attribute

What this checks: a schema change that Infrahub cannot apply is a `CONFLICT` step with a reason, and the steps after it are not checked.

Steps:

- [ ] Create `qa-conflict`. Load `add-owner-team.yml`, then `add-notes.yml`, on `qa-conflict`. Load `add-owner-team.yml` on `main`.
- [ ] Request the checks on `qa-conflict`, and send `PREMERGE` until the result is `DONE`.
- [ ] Merge the branch with `BranchMerge`, then delete the branch.

Expected result:

- One step has the status `CONFLICT`, with the `error` "Both branches added the attribute 'owner_team' of 'LabDevice'. Remove it on the branch, or rename it on the branch."
- Each step after it has the status `NOT_CHECKED`.
- `data_validations` is empty.
- The merge is refused with the same reason, and the default branch does not get `notes`.

### 13. Changes that make a result out of date

What this checks: `out_of_date` and `data_changed` follow each kind of change, and only a request replaces the result.

Setup: create `qa-stale`, load `add-notes.yml` on it, request the checks and wait for `DONE`. The result has one `BRANCH_ON_DEFAULT` step.

After each change of the list, send `PREMERGE` and record `id`, `out_of_date` and `data_changed`. Then request the checks again, and wait for a `DONE` result with a new `id` before the next change.

- [ ] Create a device on `main`. Expected: `data_changed` is `true`, and `out_of_date` is `false`.
- [ ] Change a device on `qa-stale`. Expected: `data_changed` is `true`, and `out_of_date` is `false`.
- [ ] Load `relabel-serial.yml` on `main`. Expected: `out_of_date` is `true`, and `data_changed` is `true`.
- [ ] Load `relabel-role.yml` on `qa-stale`. Expected: `out_of_date` is `true`.
- [ ] Stage `remove-role.yml` on `qa-stale`. Expected: `out_of_date` is `true`. After the new request, `refusals` holds the text of the staged schema change, and the steps are still validated.
- [ ] Discard the staged schema change. Expected: `out_of_date` is `true`. After the new request, `refusals` is empty.

Expected result for every item: the `id` stays the same until the request. Infrahub starts no calculation after a change.

### 14. Requests at the same time, and the checks of a proposed change

What this checks: Infrahub runs one calculation for a branch at a time, and a proposed change uses the result of its branch.

Steps:

- [ ] On `qa-stale`, send the mutation `SchemaChangeBeforeMergeResultCalculate` twice, one request directly after the other.
- [ ] Create a proposed change from `qa-stale` into `main`. Wait until the pipeline ends. Send `PREMERGE`, and read the tasks of the proposed change.
- [ ] Run only the schema checks: `gql main 'mutation { CoreProposedChangeRunCheck(data: {id: "<proposed change id>", check_type: SCHEMA}) { ok } }'`. Send `PREMERGE` until a result with a new `id` is `DONE`.
- [ ] Close the proposed change, and create a second one from the same branch. Send `PREMERGE`.
- [ ] Create a branch `qa-empty` with no change, and create a proposed change from it. Send `PREMERGE` to `qa-empty`.
- [ ] Stage `remove-role.yml` on `qa-stale`, and run the schema checks of its open proposed change again, so that the result holds a refusal. Then read the actions of the proposed change: `gql main 'query { CoreProposedChangeAvailableActions(proposed_change_id: "<proposed change id>") { edges { node { action available unavailability_reason } } } }'`. Discard the staged schema change afterwards.

Expected result:

- The second request returns `started: false`, with the task of the first.
- The creation of the proposed change requests the checks: a task "Run the pre-merge schema checks" is related to the proposed change, and no `CoreSchemaValidator` exists.
- `check_type: SCHEMA` gives a new result, and starts no generator, artifact or user check.
- The second proposed change reads the same result: the branch has one result, whatever the number of its proposed changes.
- `qa-empty` gets a `DONE` result with no step.
- The merge action is returned with `available: true` while the result holds a refusal (known gap, [IFC-3741](https://opsmill.atlassian.net/browse/IFC-3741)). A merge then refuses, as in scenario 6.

### Other answers of the pre-merge checks to verify

- [ ] Default branch: the mutation sent to `main` is refused with "The default branch has no before-merge result.", and the query returns `null`.
- [ ] No token: the query and the mutation are refused with "Authentication is required to perform this operation".
- [ ] An account without `manage_schema`: `qa-reader` requests the checks of a branch, and the request is accepted.
- [ ] Failing nodes: `qa-noview` gets the `total` and a `hidden_count`, and no node. A viewer gets a node only with the `view` permission on its kind on both branches.
- [ ] Merged branch: the mutation sent to `qa-merge` after its merge is refused with "Branch 'qa-merge' has been merged and is read-only. No modifications are allowed."
- [ ] Events: no event and no webhook exists for a pre-merge calculation. Record it if one appears.

## Scale testing, for a second run

Run this section after scenarios 1 to 14 pass, on its own branch `qa-large`. It needs more setup than the other scenarios together: 20,000 nodes, and a task worker that is stopped during an apply.

### A large branch: more than 1,000 failing nodes, a long apply, and a stopped task worker

What this checks: the impact, the apply and the recovery of a stopped apply on a branch with many nodes. No automated test runs these cases against real task workers.

Setup: create 20,000 `LabDevice` nodes with no serial on `qa-large`, with the batch of the Python SDK (`client.create(kind="LabDevice", branch="qa-large", name=f"bulk-{i}")` and `client.create_batch()`).

Steps:

- [ ] Stage `require-serial.yml` and `add-asset-tag.yml` in one request. Record how long the impact stays `WAITING` and `RUNNING`, and read `impact.stage` several times during the calculation.
- [ ] Read the failing nodes with `failing_nodes(limit: 100, offset: 900)` and with `offset: 1000`.
- [ ] Discard. Stage `add-asset-tag.yml` alone, and apply it.
- [ ] While the apply task runs:
  - stage a file on `qa-other`;
  - discard the staged schema change of `qa-large`;
  - create a device on `qa-large`.
- [ ] Stage `add-notes.yml` on `qa-large`, apply it, and stop the task worker that runs the apply before the task ends. Then follow [Recover an apply whose worker stopped](https://github.com/opsmill/infrahub/blob/develop/docs/docs/schema/stage-a-schema-change.mdx#recover-an-apply-whose-worker-stopped) with `infrahub recover apply qa-large`.

Expected result:

- `impact.stage` reads one of these texts during the calculation: "Reading the branch and its schema", "Checking the operations", "Planning the schema change", "Running the validations", "Counting the migrations", "Storing the impact".
- The validation has `failing_nodes.total` 20,000. The pages return at most 1,000 nodes in total: the page at `offset: 1000` is empty.
- During the apply: the staging on `qa-other` waits and completes after the apply. The discard on `qa-large` is refused with "An apply of the schema change staged on branch 'qa-large' is running. Wait until the apply task ends, then retry." The creation of a device on `qa-large` is accepted (known gap, [IFC-3742](https://opsmill.atlassian.net/browse/IFC-3742)).
- After the task worker stops: for 180 seconds the refusals read "is running". After that they name `infrahub recover apply qa-large`. The recovery sets the application to `FAILED` with "The worker that ran the apply stopped before the apply ended.", the schema of the branch is the one before the apply, and the schema change is still `STAGED`. A second apply completes.

## Work that is not ready to test

| Work | What a tester cannot do today | Effect on this plan |
| --- | --- | --- |
| Rebase applies the stored schema changes in order ([IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692), In Progress) | Rebase a branch so that the schema changes of the default branch, then those of the branch, are applied in order. The rebase still uses one combined calculation, and writes no record in the history. | No scenario rebases a branch. Not tested: a rebase of a branch that holds a staged schema change, a pre-merge result after a rebase, and the advice "Rebase the branch" of a merge refusal. ENG-214 stays blocked. |
| Upgrade with open branches (remaining part of [IFC-3620](https://opsmill.atlassian.net/browse/IFC-3620), done by IFC-3692) | Upgrade an instance that has open branches and get the core schema update applied to each of them. The upgrade sets each open branch to `NEED_UPGRADE_REBASE`, and such a branch cannot merge until its rebase. | No upgrade scenario. The upgrade of an instance with no open branch does not depend on the rebase: it deletes the Schema Integrity validators of merged and closed proposed changes. Both upgrade cases are saved for later, so that the upgrade is tested once. |
| View, apply and discard with `infrahubctl` and the Python SDK ([IFC-3807](https://opsmill.atlassian.net/browse/IFC-3807), Draft) | View the impact of a staged schema change, apply it or discard it with a command or an SDK method. Only the staging has them. | The scenarios use GraphQL for these three actions. |
| Merge returned as unavailable while a check is not passing ([IFC-3741](https://opsmill.atlassian.net/browse/IFC-3741), In Progress) | Read from `CoreProposedChangeAvailableActions` that a merge would be refused by the pre-merge checks. | Scenario 14 records the current answer. |
| Block writes on a branch during the apply of its staged schema change ([IFC-3742](https://opsmill.atlassian.net/browse/IFC-3742), Draft) | Rely on the apply to validate every node. A node written after the validation read is not validated. | The scale test records that a write is accepted. Do not test the validity of nodes written during an apply. |
| Progress of a running load or apply ([IFC-3619](https://opsmill.atlassian.net/browse/IFC-3619), [IFC-3622](https://opsmill.atlassian.net/browse/IFC-3622), Draft) | Read the count of migrations by status, or the completed node count of a running migration. | No scenario reads a progress value. |
| Account of each schema change and application ([IFC-3775](https://opsmill.atlassian.net/browse/IFC-3775), Draft) | View which account staged, loaded or applied a schema change. Only `calculated_by` of an impact and the events hold an account. | No scenario checks an account, apart from `calculated_by`. |
| Recover a failed merge through GraphQL ([IFC-3617](https://opsmill.atlassian.net/browse/IFC-3617), Draft) | Roll back a `MERGE_FAILED` merge without access to the server. | Merge recovery is not in this plan. |
| Error code of a refused schema load ([IFC-3643](https://opsmill.atlassian.net/browse/IFC-3643), Draft) | Read a dedicated error code in the SDK and `infrahubctl`. Whether this applies to `POST /api/schema/stage` is not stated in the issue. | Scenario 8 records the codes that Infrahub returns today. |

## Known issues

The epic has 31 open bugs. These are the ones a tester of this plan is most likely to reach, or that make a result misleading. Do not report them again. The scenarios of this plan avoid the schema changes that trigger them: renames, generics and inheritance, and names that are removed and added again.

Results of the pre-merge checks that can be wrong:

- [IFC-3788](https://opsmill.atlassian.net/browse/IFC-3788): a branch adds an attribute in one load and renames it in a second load. The checks report an addition and a removal. The merge runs one rename and keeps the value.
- [IFC-3806](https://opsmill.atlassian.net/browse/IFC-3806): after a change of only the owners of a relationship, `data_changed` stays `false`.
- [IFC-3786](https://opsmill.atlassian.net/browse/IFC-3786) and [IFC-3787](https://opsmill.atlassian.net/browse/IFC-3787): a result can pass on a diff that is out of date or incomplete, when the checks are requested during a diff update, or when a task worker holds an old schema. Neither is reproduced on a running instance.
- [IFC-3733](https://opsmill.atlassian.net/browse/IFC-3733): a branch renames an attribute by its ID and clears a value with `null`. The checks keep the value of the default branch, and can refuse a merge that would succeed.

Results of a staged impact that can be wrong:

- [IFC-3756](https://opsmill.atlassian.net/browse/IFC-3756): a migration that follows a rename in the same schema change has a count that is not known, with a reason. This is the current behavior.
- [IFC-3773](https://opsmill.atlassian.net/browse/IFC-3773): one load renames an attribute onto a name that another rename frees. The values are stored under the wrong names, and the impact gives its count as reliable. Do not stage this pattern on a branch that other scenarios use.
- [IFC-3678](https://opsmill.atlassian.net/browse/IFC-3678): a rename and a new constraint on the same attribute in one load. The stored values are not checked. The issue states it for a load, and does not state it for a staged impact.
- [IFC-3792](https://opsmill.atlassian.net/browse/IFC-3792): Infrahub reads every failing node and stores 1,000 of them. Nobody has measured the time and the memory for a large number of failing nodes. The scale test gives a first measure.

Merges that are refused on purpose, or that lose data:

- [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711), [IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712), [IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632): one branch renames a field or a kind, and the other branch changes its values or its nodes. The merge is refused before any write, and the pre-merge result lists the refusal. This is the decided behavior. The way out of IFC-3711 has not been tested.
- [IFC-3814](https://opsmill.atlassian.net/browse/IFC-3814): the default branch removes or renames an attribute, then adds an attribute with the same name. The merge of a branch that changed the node empties the attribute on the default branch, with no error.
- [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697): after the default branch renames an attribute, the rebase of any earlier branch fails with HTTP 500.

After an apply, and in permission tests:

- [IFC-3506](https://opsmill.atlassian.net/browse/IFC-3506): after a schema change removes an attribute, a search with an empty value returns no node of the kind, and relationship dropdowns of the web interface are empty.
- [IFC-3785](https://opsmill.atlassian.net/browse/IFC-3785): the error text of an apply, a merge or a rebase can name nodes to an account without the `view` permission. The list of failing nodes does not.

## Clean up

- Close the proposed changes of the test, and delete the `qa-*` branches.
- For a local instance: `uv run invoke dev.stop`. Use a new instance for another run, because the scenarios change the schema of the default branch.

## Sign-off

- [ ] Scenarios 1 to 14 are recorded as passed, failed or blocked, each item of scenario 8 and of "Other answers" on its own.
- [ ] The scale test is recorded in a second run, or recorded as not run with the reason.
- [ ] Each expected result that the instance contradicts is recorded as a correction of the plan or as a bug under [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590).
- [ ] The documentation result, the build, the tester and the date are recorded.

## Sources

- Jira: [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590) and its child issues, [ENG-213](https://opsmill.atlassian.net/browse/ENG-213), [ENG-214](https://opsmill.atlassian.net/browse/ENG-214), read on 2026-12-28.
- Pull requests: staging [#12019](https://github.com/opsmill/infrahub/pull/12019), [#12037](https://github.com/opsmill/infrahub/pull/12037), [#12022](https://github.com/opsmill/infrahub/pull/12022), [#12059](https://github.com/opsmill/infrahub/pull/12059), [#12060](https://github.com/opsmill/infrahub/pull/12060), [#12062](https://github.com/opsmill/infrahub/pull/12062); staging with `infrahubctl` and the SDK [#12193](https://github.com/opsmill/infrahub/pull/12193); pre-merge checks [#12098](https://github.com/opsmill/infrahub/pull/12098), [#12099](https://github.com/opsmill/infrahub/pull/12099), [#12100](https://github.com/opsmill/infrahub/pull/12100); web interface [#12004](https://github.com/opsmill/infrahub/pull/12004); `target_branch` [#12201](https://github.com/opsmill/infrahub/pull/12201).
- Customer guides: [Stage a schema change](https://github.com/opsmill/infrahub/blob/develop/docs/docs/schema/stage-a-schema-change.mdx), [Staged schema changes](https://github.com/opsmill/infrahub/blob/develop/docs/docs/schema/staged-schema-changes.mdx), [Pre-merge schema checks](https://github.com/opsmill/infrahub/blob/develop/docs/docs/proposed-changes/overview.mdx#pre-merge-schema-checks), [Merge a branch](https://github.com/opsmill/infrahub/blob/develop/docs/docs/branches/merge.mdx).
- Specifications: [staging](https://github.com/opsmill/infrahub/blob/develop/dev/specs/ifc-3621-stage-schema-changes/spec.md), [pre-merge checks](https://github.com/opsmill/infrahub/blob/develop/dev/specs/ifc-3714-pre-merge-checks/spec.md), [ordered merge](https://github.com/opsmill/infrahub/blob/develop/dev/specs/ifc-3623-replay-migrations-on-merge/spec.md).
- Knowledge documents in `dev/knowledge/backend/`: `schema-change-staging.md`, `schema-change-apply.md`, `schema-change-staged-view.md`, `schema-change-data-changed.md`, `merge-schema-checks.md`, `schema-change-merge.md`, `schema-change-recording.md`.
- Testing agreement: [Engineering<>SA Testing & QA Agreements](https://app.notion.com/p/249228b8302582f3a266018f37cee645).
