# QA Checklist — View Internal and Scheduled Background Flows in the Tasks View

**Generated**: 2026-12-09 10:30
**Feature**: dev/specs/infp-624-surface-background-flows
**Source**: speckit.opsmill.qa

## Scope

Verify that an operator can find Infrahub's internal and scheduled background flows in the Tasks
view: the **Type** filter of the task list, the **Scheduled tasks** tab, the drill-down from a
scheduled flow to its runs of the last 24 hours, and the visible failed and cancelled runs. Also
verify that the task list with no filter shows the same tasks as before, and that the new task
list (infinite scroll, column filters, filter tags) works. Out of scope: changing a schedule or a
concurrency setting, a "run now" action, and any new permission (none exists).

## Prerequisites

- [ ] Working copy on branch `dp-20261201-surface-background-flows-infp-624`, or the preview
  environment of pull request opsmill/infrahub#11823.
- [ ] `uv sync --all-groups` has completed.
- [ ] Docker is running, and no other Infrahub stack uses port 8000.
- [ ] Any account that can open the Tasks page. No special permission is needed.

## Setup

```bash
uv run invoke dev.build
uv run invoke dev.start --wait
```

Wait at least 3 minutes after startup, so that the every-minute flows (`git_repositories_sync`,
`clean-up-deadlocks`, `merge-watcher`) have runs. Then create one branch in the UI, so that the
default task list has a "Create branch" task.

## Test Scenarios

### 1. The task list with no filter is unchanged

**What this verifies**: scheduled flow runs do not fill the list that users already use.

**Steps**:

- [ ] Open `/tasks` with no filter.
- [ ] Observe: the "Create branch" task appears with the type "Core", and an info icon appears
  next to **Filter**. Its tooltip says that most internal runs are hidden and to set Type to
  Internal or All.
- [ ] Confirm: no run of `git_repositories_sync`, `clean-up-deadlocks` or another scheduled flow
  appears, and the count on the **Tasks** tab matches the number of rows.

**Expected result**: the list shows the same tasks as on `stable` with the same data, and no
scheduled flow run.

### 2. Filter the task list by type and state

**What this verifies**: an operator can list internal flow runs and combine that with the state
filter.

**Steps**:

- [ ] Select **Filter**, then **Type**, select **Internal**, and select **Apply**.
- [ ] Observe: a **Type is Internal** tag above the list, the note about hidden runs is gone, and
  runs of `git_repositories_sync` and `clean-up-deadlocks` appear with the type "Internal".
- [ ] Open the menu of the **State** column, select **Filter**, select **COMPLETED**, and apply.
- [ ] Observe: only completed internal runs remain, and both tags are shown.
- [ ] Scroll to the end of the list. Observe: more runs load; there are no page buttons.
- [ ] Select the title of one run. Observe: the task details page shows the run and its logs.
- [ ] Go back and select **Clear filters**. Confirm: the list returns to the result of scenario 1.

**Expected result**: internal runs appear only while Type is Internal, both ways to add a filter
work, and the details and logs of an internal run open.

### 3. Review the scheduled flows and drill down to one flow

**What this verifies**: one summary row per scheduled flow, and the runs of one flow from the last
24 hours.

**Steps**:

- [ ] Open the **Scheduled tasks** tab of the Tasks page.
- [ ] Observe: one row for each scheduled task, with **Task**, **Schedule** (its cron expression
  and the same schedule in words, such as "Every minute" or "Every day at 02:20 UTC"),
  **Latest run**, **Latest run time**, **Failed (24h)** and **Cancelled (24h)**. Daily tasks
  (`anonymous_telemetry_send`, `webhook-configure`) can show "No run yet" on a new stack.
- [ ] Select the `clean-up-deadlocks` row.
- [ ] Observe: the **Tasks** tab opens with the tags **Workflow is clean-up-deadlocks**,
  **Type is Internal** and two **Expected start** tags (the start and the end of the period).
  Every run in the list is `clean-up-deadlocks`, and none is planned in the future.
- [ ] Select the **Workflow** tag, change the value to `merge-watcher`, and apply.
- [ ] Confirm: the other three tags stay, and the list shows only `merge-watcher` runs.

**Expected result**: each scheduled flow appears once, and selecting a row lists only that flow's
runs of the last 24 hours, with tags that can be edited or removed one by one.

### 4. Failed and cancelled runs are visible

**What this verifies**: a stalled flow is visible in the summary and in its run list.

**Steps**:

- [ ] Create stalled runs: copy the script of quickstart Scenario 4
  (`dev/specs/infp-624-surface-background-flows/quickstart.md`) into the server container with
  `docker cp`, and run it with `docker exec <server container> python <script path>`. It creates
  3 cancelled runs and 1 failed run of `git_repositories_sync` in the last hour.
- [ ] Open, or refresh, the **Scheduled tasks** tab.
- [ ] Observe: the `git_repositories_sync` row shows **Failed (24h)** 1 and **Cancelled (24h)** 3
  in red badges. Its **Latest run** stays `COMPLETED`.
- [ ] Select the row, then add the **State** filter **CANCELLED** from **Filter**.
- [ ] Confirm: the Workflow, Type and two Expected start tags stay, and the list shows the 3
  cancelled runs, which never started.

**Expected result**: failed and cancelled runs stand out from completed ones in the summary and in
the list, and adding a state filter keeps the flow and period limits.

## Edge Cases

- [ ] Set **Type** to **All**: the "Create branch" task and the internal runs appear together,
  and the info icon next to **Filter** goes away.
- [ ] Select **Columns** and hide **Progress**: the column goes away and stays hidden after a
  reload. The **Task** column cannot be hidden.
- [ ] **Workflow** filter with part of a name (`clean-up`): no run matches, because the filter
  takes the exact workflow name.
- [ ] Type text in **Filter tasks...**: only tasks whose title contains it remain, and no tag
  appears for the search. **Clear filters** also clears the search text.
- [ ] A type with no runs (for example **User** on a new stack): "No tasks" with "No task matches
  the filters. Change or remove a filter.", not an error.
- [ ] Internal runs have no branch and no related node: those cells are empty, with no error.
- [ ] The **Tasks** tab of a proposed change uses the same list: it loads as you scroll, and only
  the task title opens a task.
- [ ] A Tasks page link saved before this feature (for example `/tasks` with a state filter)
  shows the same runs as before.

## Teardown

```bash
uv run invoke dev.destroy
```

## Sign-off

- [ ] All scenarios above pass.
- [ ] No unexpected output, warnings, or errors observed.
- [ ] Tester: ______________________  Date: __________
