# QA Checklist — Task History and Activity Log Retention

**Generated**: 2026-12-29 16:06
**Feature**: dev/specs/infp-507-task-history-retention
**Source**: speckit.opsmill.qa

## Scope

Check how long Infrahub keeps task runs and activities, how operators clean up a backlog during or after an upgrade, and whether users can find older activities. Long-term storage growth and the million-run Tasks benchmark are separate engineering checks.

## Prerequisites

- [ ] Use disposable PostgreSQL instances only. Cleanup permanently deletes data. Keep an untouched copy for each retry.
- [ ] Use the 1.13 release candidate's Compose file and set `VERSION` to its image tag. Have admin access and a second deployment with separate task manager background services.
- [ ] Obtain a prepared year of activities with known accounts, branches, parent and child events, and more than one page of results. Save example links and filter results before upgrading.
- [ ] Record IDs for runs finished 5, 10 and 20 days ago, their logs, artifacts and activities, and an unfinished run. For upgrade checks, obtain separate 1.12 copies with small and large backlogs (at least 100,000 expired runs for the latter).
- [ ] Use the same `infrahub-taskmanager` build with the migration warning for both versions. Verify the target is a disposable copy before each command.

## Setup

1. In a fresh shell in the disposable 1.13 Compose directory, remove any conflicting Prefect retention overrides. Set these values before starting the services.

   ```bash
   export INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY=12d
   export INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG=365d
   export INFRAHUB_TASK_MANAGER_RETENTION_PREFECT_OWN_EVENTS=2d
   ```

2. Start the prepared 1.13 instance and sign in at <http://localhost:8000>. Reserve the 1.12 upgrade copies for scenario 5.

   ```bash
   docker compose up -d --wait
   docker compose logs task-manager | grep 'Task manager retention:'
   ```

## Test Scenarios

### 1. Apply the same retention across services

**What this verifies**: Operators can set three periods once, including when background services run separately.

**Steps**:

- [ ] Compare the startup log with the three settings in the Tasks guide.
- [ ] On the split deployment, set the same values through Compose or Helm (`global.env`, or `infrahub.global.env` for Enterprise). Redeploy and compare the task manager and background service startup logs.
- [ ] On fresh empty instances of each edition, remove the overrides and check the defaults. Then set only the task history to `12d` and check the other periods again.

**Expected result**: Both services report 12 days for tasks, 365 for activities and 2 for internal events. Defaults are 30, 7 and 2 days in Community, and 30, 30 and 2 in Enterprise. Overriding one period leaves the others unchanged.

### 2. Find older activities and follow related changes

**What this verifies**: Users can search a year of history and continue scrolling as new events arrive.

**Steps**:

- [ ] Open **Activity → Activities** (`/activities`). Record initial and repeat load times. Try **Account**, **Branch** and **Primary Node** separately, then combine level, account, branch and event type. Compare results with the saved examples.
- [ ] Filter by **Has Children → True → Apply**. Open **View details → Sub activities** for an event older than 180 days and compare the children with the saved links.
- [ ] Record the last visible event. Make a change in a second tab, then load the next page in the first tab. Check the events on both sides of the page boundary.

**Expected result**: The same events appear without gaps or duplicates. Aim for up to 3 seconds initially and about 1 second on repeat for the default and single filters. Combined filters should take 3–6 seconds under typical load and never exceed 10 seconds. Sub-activities and lookups by branch name should take under 1 second.

### 3. Check what the hourly cleanup keeps

**What this verifies**: Task history and activity retention work independently.

**Steps**:

- [ ] Open **Tasks** (`/tasks`) and follow the saved run links after the next hourly cleanup. Check the run details, logs and artifacts.
- [ ] Confirm the 20-day-old activity is still visible. After scenario 2, run `export INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG=7d` and `docker compose up -d --wait`. Check Activities after the next hourly cleanup.

**Expected result**: The 20-day-old finished run, logs and artifacts disappear while the 5-day-old run and unfinished run remain. The 20-day-old activity disappears only after the shorter period takes effect. Recent activity remains available.

### 4. Check the maintenance tool and run native cleanup

**What this verifies**: The standalone tool honors the requested retention on 1.12. On 1.13, it directs the operator to Infrahub without deleting anything. The native command asks before shortening retention for one cleanup.

**Steps**:

- [ ] Use separate disposable 1.12 and 1.13 Compose copies with finished runs aged 5, 10 and 20 days. On 1.13, verify 12-day task retention and check that `infrahub tasks flush flow-runs --help` lists `--days-to-keep` and `--rewrite`. Run between hourly cleanups with no cleanup already in progress.
- [ ] On 1.12, run `infrahub-taskmanager flush flow-runs 7 100`. Check that it uses 7 days and batches of 100. Only the 5-day-old example should remain.
- [ ] On 1.13, run `infrahub-taskmanager flush flow-runs 7 100` and then `infrahub-taskmanager flush flow-runs`. Both calls should warn, name `INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY`, point to `infrahub tasks flush flow-runs` and exit successfully. Verify all three runs remain and neither call reports a completed cleanup.
- [ ] On the same 1.13 copy, run `docker compose exec infrahub-server infrahub tasks flush flow-runs`. Check the totals and repeat. Only the 20-day-old example should disappear.
- [ ] On a fresh 1.13 copy, run `docker compose exec infrahub-server infrahub tasks flush flow-runs --days-to-keep 7`. Check that the prompt shows the configured 12 days and the requested 7 days. Answer `n`. All three runs, their logs and artifacts must remain.
- [ ] Repeat the command and answer `y`. Only the 10- and 20-day-old finished runs and their logs and artifacts should disappear. The 5-day-old run, the unfinished run and the activities must remain.
- [ ] Without restarting, run `infrahub tasks flush flow-runs` in the same server container. Check that the reported UTC cutoff is 12 days ago and no more runs disappear.
- [ ] On another fresh 1.13 copy, run `docker compose exec infrahub-server infrahub tasks flush flow-runs --days-to-keep 30`. Expect no prompt, a cutoff 30 days ago and all three runs intact.
- [ ] On that same copy, immediately repeat without `--days-to-keep 30`. Check that the cutoff returns to 12 days ago. Only the 20-day-old run should disappear.
- [ ] Repeat the 1.13 warning and cleanup checks on a split Kubernetes deployment. For native cleanup, run `kubectl exec <server-pod> -- infrahub tasks flush flow-runs` with the server pod name. Use `kubectl exec -it` for the confirmation prompt.
- [ ] During a maintenance window with room for a copy of the largest table and its indexes, run `docker compose exec infrahub-server infrahub tasks flush flow-runs --rewrite` on 1.13. Record space reclaimed, skipped tables and any failures.

**Expected result**: On 1.13, only the native command starts manual cleanup. Declining leaves all data intact. An override applies once. The next cleanup uses the configured 12 days. Recent and unfinished runs survive. Repeated cleanup is safe. Only the native command offers `--rewrite` to reclaim disk space.

### 5. Upgrade with and without immediate cleanup

**What this verifies**: Operators can choose how much to keep before upgrading and defer the extra downtime.

**Steps**:

- [ ] Follow the upgrade guide on each 1.12 copy with the 1.13 task manager and `12d` task retention set before upgrade. At the upgrade step run `docker compose run --rm infrahub-server infrahub upgrade`. Record the reported size and expired count in step 5 and the outcome in step 7.
- [ ] On a fresh large copy with the same settings, use `docker compose run --rm infrahub-server infrahub upgrade --no-task-history-cleanup` instead. Check the reason shown, restart and verify that hourly cleanup still works.

**Expected result**: With deletion enabled, the upgrade starts cleanup when the reported count reaches 100,000. It explains a skip for a smaller backlog or explicit deferral. Check the cleanup summary even when the upgrade succeeds. Recent runs remain available.

## Edge Cases

- [ ] On an empty instance, try task retention `0d`, then `366d`, then internal events `8d` with activities `7d`. Each startup must fail and name the invalid settings.
- [ ] Open a saved deleted-branch filter. It shows historical events until the name is reused, then only the new branch's events.
- [ ] In the GraphQL sandbox, run `query { InfrahubEvent(branches: ["*"]) { count } }`. Expect a validation error. An exact branch name should work.
- [ ] Only on an isolated copy with no legitimate long-running work, run `docker compose exec infrahub-server infrahub tasks flush stale-runs`. A stuck run older than 2 days becomes crashed and follows normal retention.
- [ ] For a manual Helm upgrade, wait for `kubectl rollout status deployment/infrahub-task-manager`. If the pre-upgrade hook used an older task manager, check the skip reason and follow the documented manual cleanup steps.

## Teardown

Stop each disposable Compose project from its own directory. Close the test shell and restore the original settings on the split deployment. Save timings, cleanup summaries and any discrepancies with the guides in the QA ticket.

```bash
docker compose down
```

## Sign-off

- [ ] All scenarios above pass.
- [ ] No unexpected output, warnings, or errors observed.
- [ ] Tester: ______________________  Date: __________
