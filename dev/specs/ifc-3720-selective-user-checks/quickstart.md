# Quickstart: validate selective user checks

**Spec**: [spec.md](./spec.md) | **Contracts**: [contracts/](./contracts/) | **Data model**: [data-model.md](./data-model.md)

## Prerequisites

- A development stack from this branch: `uv run invoke dev.build` and `uv run invoke dev.start`.
- A Git repository with:
  - a group `devices` of 400 `InfraDevice` nodes;
  - a check definition `check_device` with `targets: devices`, a query whose root node is the device,
    and a `watch` block;
  - a global check definition `check_global` with no `targets`.
- The repository added on the default branch and in sync.

## Automated tests

```bash
uv run pytest backend/tests/unit/core/regeneration/ backend/tests/unit/core/merge/ backend/tests/unit/git/writeback/ backend/tests/unit/git/fingerprint/
uv run pytest backend/tests/component/proposed_change/ backend/tests/component/checks/ backend/tests/component/core/merge/ backend/tests/component/core/diff/merge/ backend/tests/component/git/ backend/tests/component/graphql/test_mutation_check_definition_run.py
uv run pytest backend/tests/functional/checks/ backend/tests/integration/git/test_fingerprint_check_definition.py
uv run pytest -c tests/e2e/pytest.ini tests/e2e/proposed-changes -s --pdb
```

After the frontend tasks:

```bash
cd frontend/app && pnpm test -- entities/checks
uv run pytest -c tests/e2e/pytest.ini tests/e2e/checks -s --pdb
```

## Scenario 1: baseline on the default branch (User Story 2, FR-017)

1. Reimport the repository on the default branch after the upgrade.
2. Expected: the import task log names `check_device` and `check_global` with "first fingerprint",
   and two `request-check-definition-run` tasks start, one per definition: one runs the 400 members of
   `check_device`, the other runs `check_global`.
3. Query `CoreCheckInstance` on the default branch: 401 check instances, each with a conclusion and
   `last_run_at`.

## Scenario 2: a proposed change runs one member (User Story 1, SC-001, SC-004)

1. Create branch `feat-x`, change the description of one device, open a proposed change.
2. Expected in the Checks tab: one User validator for `check_device` with one result.
   No validator for `check_global` unless its query reads `InfraDevice`.
3. Expected in the task log:
   - the `run_user_check` task of the device: "runs because of: impacted";
   - the definition task: "1 member ran: impacted by the change. 399 did not run: not impacted";
   - the pipeline task: one line for each check definition that did not run, with the reason.

## Scenario 3: a full run deletes stale results (User Story 1 scenario 3, FR-006)

1. On `feat-x`, make `check_device` fail for the changed device, run the pipeline.
2. Revert the change on the branch and retry the User checks.
3. Expected: the result is deleted, the validator is deleted, and the merge is not blocked.

## Scenario 3b: a member added to the target group keeps blocking (FR-003, FR-006)

1. On a branch, add an existing device to the `devices` group, so that `check_device` fails for it,
   and run the pipeline.
2. Retry the User checks without changing anything else.
3. Expected: the device runs again with the reason "joined the target group on this branch", its
   failed result stays, and the merge stays blocked.
4. Remove another device from the group on the branch and retry: its result is deleted.

## Scenario 4: run from the API (User Story 3, FR-020 to FR-022)

1. With an account that has create and update permission on `CoreCheckInstance` on other branches,
   run the mutation in [check-definition-run.graphql](./contracts/check-definition-run.graphql) on
   `feat-x` with two device IDs in `nodes` and `wait_until_completion: true`.
2. Expected: the call returns after both members ran; their check instances on `feat-x` hold the new
   results; the Checks tab of the proposed change does not change.
3. With an account without that permission: the mutation returns a permission error and no task
   starts.
4. Run the same mutation with the definition name `check_device` as `id`: it runs as with the ID.

## Scenario 5: run from the UI (User Story 3)

Available once the frontend tasks land.

1. Open the `check_device` check definition page on `feat-x`, select **Run**, then
   **Selected members**, select two devices and run.
2. Expected: a toast links to the task; the task runs two members.

## Scenario 5b: run a global check (research R9)

1. Run `check_global` on `feat-x` through the mutation in
   [check-definition-run.graphql](./contracts/check-definition-run.graphql), or, once the frontend
   tasks land, select **Run** on its check definition page.
2. Expected: the run starts at once, with no choice of members; one check instance on `feat-x` holds
   the result, and the definition task logs "check_global on feat-x: 1 ran: 1 every member".
3. Change `check_global` in the repository so that it has `targets`, and import it on the default
   branch. Expected: every member runs, and the former global check instance is deleted.

## Scenario 6: post-merge run (User Story 2, FR-015)

1. Merge the proposed change of scenario 2.
2. Expected: a `request-check-definition-run` task on the default branch runs the changed device only,
   and its check instance on the default branch is updated.

## Scenario 7: separate retries (User Story 4, SC-007)

1. In a proposed change, retry **User** checks: no `git-repository-trigger-internal-checks` task starts.
2. Retry **Repository** checks: no `proposed-changed-user-checks` task starts.
3. On a branch where a repository has merge conflicts, retry **User** checks: no task starts, and the
   pipeline task log says that user checks cannot run while a repository has merge conflicts.

## Scenario 8: upgrade (FR-025, SC-006)

1. Start from a database of the previous release with an open proposed change that has user check
   results.
2. Upgrade, let the first import on the default branch finish, rebase the branch of the proposed
   change, and retry the User checks.
3. Expected: the database loads without errors, and the retry updates the existing results (found by
   display label) instead of creating duplicates; each updated result now has `check_instance_id`.

## Scenario 9: a branch that is not rebased after the upgrade (research R19)

1. Upgrade with an open branch, do not rebase it, and retry the User checks of its proposed change.
2. Expected: every check definition runs every member as before the upgrade, no check instance is
   written, and the pipeline task log says that the branch must be rebased for selective checks.
3. Push a commit to that branch: the import succeeds and does not write the new check definition
   attributes.
4. Run `CoreCheckDefinitionRun` on that branch: the mutation returns an error that asks for a rebase.

## Scenario 10: a merge does not copy check instances (research R1)

1. Run `check_device` on `feat-x` and on the default branch for the same member, so both branches
   update its check instance.
2. Merge `feat-x`.
3. Expected: the merge reports no conflict on the check instance, and the default branch keeps its own
   check instance, updated by the post-merge run if the merge affected the member.
