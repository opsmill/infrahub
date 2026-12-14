# Quickstart: validating retention

Validation scenarios for each part. Settings and commands are defined in [contracts/](contracts/); record shapes in [data-model.md](data-model.md).

## Prerequisites

- A local stack: `uv run invoke dev.build` then `uv run invoke dev.start` (Compose, task manager on Postgres).
- For unit and component tests: `uv run invoke backend.test-unit`, and the component suite with a running Docker daemon.

## Part 1: task history retention

1. Set `INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY=1d` on the task manager and restart it. Expect it to start and log the derived Prefect settings.
2. Set `INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY=0d` and restart. Expect the task manager to refuse to start, naming `task_history`.
3. Seed finished runs with end times older than 1 day, recent runs, and one RUNNING run (component test fixtures do this). Run `infrahub tasks flush flow-runs`. Expect only the old finished runs, their logs and artifacts gone, and the RUNNING run kept.
4. On the Compose stack (Postgres), seed finished runs older than the retention that are more than half of the runs in the task history tables, then run `infrahub tasks flush flow-runs --rewrite`. Expect the reported size after to be smaller than before, and every one of the eight tables named once in the rewrite lines.
5. Run `infrahub upgrade` on a Compose stack with old runs, in three cases. The count can be lower than the runs seeded, because the task manager's own cleanup starts deleting them when it starts.
   - Fewer than 100,000 old runs: expect `Task history takes <size>, with <count> older than the retention.` in `Step 5/7: Task manager`, then in `Step 7/7: Task history cleanup` the line `Task history cleanup skipped, because fewer than 100,000 runs are older than the retention, which the task manager's hourly cleanup deletes. To get the disk space of old task history back, run: infrahub tasks flush flow-runs --rewrite`.
   - At least 100,000 old runs: expect `with more than 100,000 runs older than the retention.` in step 5 (`100,000 runs` at exactly that count), then in step 7 `Deleting the finished runs older than the task history retention, because at least 100,000 runs are that old, then rewriting the tables that are mostly free space`, progress lines such as `Deleting the runs that ended on <day>, <n> runs deleted so far`, the summary lines of `infrahub tasks flush flow-runs --rewrite`, and `Upgrade complete`.
   - With `--no-task-history-cleanup`: expect step 7 to print `Task history cleanup skipped, because --no-task-history-cleanup was given. To get the disk space of old task history back, run: infrahub tasks flush flow-runs --rewrite`.
6. Run `infrahub tasks flush flow-runs --rewrite` after that upgrade, with the instance running. Expect the old runs deleted (few or none when the task manager's own cleanup ran first), then one line naming the tables rewritten and one naming the tables left as they are because their live rows hold at least half of their disk space.
7. Point `infrahub tasks flush flow-runs` at a task manager from the previous release. Expect the "does not provide the task history cleanup" error and exit code 1. Point `infrahub upgrade` at it too: expect `Could not read the task history size from the task manager (<error type>).` in step 5, `Task history cleanup skipped, because the task manager did not report its task history.` with the command in step 7, and `Upgrade complete`.
8. Start the background services through `infrahub tasks background-services` with the test compose file and confirm the derived settings in its log.
9. Lower `INFRAHUB_TASK_MANAGER_RETENTION_TASK_HISTORY`, restart the task manager and let its hourly cleanup delete the older runs, then run `infrahub tasks flush flow-runs --rewrite`. Expect few or no runs deleted, the freed task history tables rewritten, and the reported size after smaller than before.

Automated: the cleanup equivalence component test (new cleanup and Prefect's `vacuum_old_flow_runs` leave the same runs, logs and artifacts), and the unit test `test_prefect_reads_the_derived_values` in `backend/tests/unit/prefect_server/test_retention.py` (Prefect's own settings turn on the task run cleanup and use the `task_history` retention). The task history retention test that T021 adds to opsmill/infrahub-private-tests (`tests/performance/test_task_history_retention.py`) checks the hourly cleanup itself: it deletes finished runs older than the retention with their logs and artifacts, keeps newer and stuck runs, and also runs when the background services run in their own container.

## Part 2: Activities page

1. Run the filter equivalence component test: every new filter returns the same events as today's label filter on seeded events (account, branch, deleted branch, recreated branch name, node with both ID forms, parent, merged, rebased and migrated by name).
2. In the UI, open Activities, scroll with "load more" while creating new changes in another tab. Expect no repeated events.
3. Query `InfrahubEvent` without `count`; check in the task-manager logs or with a breakpoint that no count query runs.

Speed with a year of activity log is validated by the private performance tests (opsmill/infrahub-private-tests, `TestActivityLog` and the concurrency test), dispatched through the `test-dataset` workflow with `test_filter=TestActivityLog`.

## Part 3: activity log retention

1. Set `INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG=365d` and restart. Expect `PREFECT_SERVER_EVENTS_RETENTION_PERIOD` of 365 days and the per-type overrides at 2 days in the startup log.
2. Set `INFRAHUB_TASK_MANAGER_RETENTION_PREFECT_OWN_EVENTS=30d` with the activity log at 7 days. Expect the task manager to refuse to start with an error that names `prefect_own_events` and `activity_log`.
3. Run the event-type list tests: the unit tests (every event name, status, lifecycle record kind and state name in Prefect's source listed, and no unknown name pattern) and the integration-docker guard (a workload on the full stack stores no Prefect event type missing from the list).
4. Set `INFRAHUB_TASK_MANAGER_RETENTION_ACTIVITY_LOG=365d` as in step 1, store an event whose type starts with `prefect.` and is missing from the list, then restart the task manager. Expect a warning in its log naming that type and `P365D`, the activity log retention that keeps it. With the default retentions expect the same warning with `P7D`: listed internal events are kept for 2 days, while the unlisted type follows the 7-day activity log retention. Set both event retentions to the same value to verify that the check makes no read and emits no warning.

## Part 4: documentation

1. `uv run invoke docs.generate` then `uv run invoke docs.validate`: the configuration reference lists the three settings, and the CLI reference includes `infrahub tasks`.
2. Read the upgrade guides and the task history release notes for the upgrade's cleanup of a backlog of at least 100,000 old runs and the time it adds to a Docker Compose upgrade, `--no-task-history-cleanup`, waiting for the task manager's rollout before the manual upgrade on Helm, the command for old runs on Helm, after an upgrade that skipped the cleanup and after lowering a retention, the retention to set before upgrading and the free disk needed. Read the activity log page for the sizing impact of a 30-day retention.
