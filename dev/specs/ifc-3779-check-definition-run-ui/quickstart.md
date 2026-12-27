# Quickstart: validate the run actions

## Prerequisites

- This branch, which is stacked on #12068.
- A development stack with the demo data: `uv run invoke dev.start` and the demo repository import
  (`uv run invoke dev.infra-git-import`), which loads `infrahub-demo-edge` with the global check
  `backbone_link_redundancy` and the targeted check `check_device` (group `core_router`).
- Front end: `cd frontend/app && pnpm install`.

## Automated checks

```bash
cd frontend/app && pnpm test entities/groups entities/generators entities/checks entities/diff entities/tasks shared/components/aria
cd frontend && pnpm biome:fix
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_check_definition_run.py tests/e2e/objects/test_object_details_checks.py tests/e2e/objects/test_object_details_generators.py tests/e2e/proposed-changes/test_proposed_changes_checks.py -s --pdb
```

## Manual scenarios

1. **Definition page, all targets** (US1): on a new branch, open the check definition `check_device`, choose Run,
   then All targets. Expected: a notification with "View task details"; the task runs one check per member of
   `core_router`; each member's check instance has a new `last_run_at`. Follow the notification's link: each
   member's result ("The check passed", or the failures) must be reachable from the task it opens. If it is not,
   change the link target as research R9 says before the pull request.
2. **Definition page, selected targets** (US1): choose Run, then Selected targets, pick two members, choose Run
   check. Expected: only those two check instances change.
3. **Global check** (US1): open `backbone_link_redundancy` and choose Run. Expected: the run starts at once, with no
   popover.
4. **Permission** (US1, FR-005): sign in as a read-only account. Expected: Run is disabled and its tooltip gives the
   reason. On main, an account without `edit_default_branch` sees the same.
5. **Node page** (US2): open a member of `core_router`, open Actions. Expected: a Checks section after Generators
   with "Run check_device"; hovering it, or moving to it with the keyboard, shows "Runs check_device for {device}
   only, not for every member of core_router"; choosing it starts a run for that device only. `backbone_link_redundancy`
   is not listed. On a device that is not in `core_router`, the item is disabled with the not-member tooltip. With
   VoiceOver on, moving to "Run check_device" with the arrow keys announces the scope text.
6. **Generator scope tooltip** (FR-012): on a node targeted by a generator, hover its Run item. Expected: the same
   kind of scope tooltip.
7. **CI Pipeline tab** (US3): open a proposed change, run the user-defined checks. Expected: the System checks group
   menu stays available; the menu of a user-defined check lists "Run all user-defined checks", "Run again" and
   "Retry N failed"; a check card shows "Retry" when it failed and "Run again" when it passed; every group action
   names its group.
8. **Task names** (US4): open the task list after scenarios 1 and 5. Expected: the tasks are named "Checks".
