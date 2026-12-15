# Quickstart: Validate Background Flows in the Tasks View

**Feature**: [spec.md](spec.md) | **Contract**: [contracts/graphql.md](contracts/graphql.md)

## Prerequisites

- A local stack with a task worker: `uv run invoke dev.start`.
- Wait at least 3 minutes after startup, so that the every-minute flows (`git_repositories_sync`, `clean-up-deadlocks`, `merge-watcher`) have runs.
- Log in as any account that can open the Tasks view (no special permission is needed, FR-011).

## Automated checks

```bash
uv run pytest backend/tests/unit/task_manager/flow_run/ backend/tests/unit/graphql/queries/test_task.py
```

```bash
uv run pytest backend/tests/component/graphql/queries/test_task.py
```

```bash
cd frontend/app && pnpm test -- src/entities/tasks
```

## Scenario 1: the default list is unchanged (User Story 3)

1. Open `/tasks` with no filter.
2. Expected: no run of `git_repositories_sync`, `clean-up-deadlocks` or another scheduled flow appears. The count is the same as on `stable` with the same data.
3. GraphQL check: `InfrahubTask { count }` returns the same count before and after the change.

## Scenario 2: filter by workflow type (User Story 1)

1. Above the task list, select **Filter**, then **Type**, select "Internal" and select **Apply**.
2. Expected: runs of `git_repositories_sync` and `clean-up-deadlocks` appear, each with its state, update time and the type "Internal".
3. Also set the state filter to "Completed". Expected: only completed internal runs remain.
4. Open one run. Expected: the task details page shows its logs.
5. Select **Clear filters**. Expected: the list returns to the result of Scenario 1.

## Scenario 3: scheduled-flow summary (User Story 2)

1. Open the "Scheduled tasks" tab (`/tasks/scheduled`).
2. Expected: one row for each scheduled flow in the catalogue, each with its schedule in words next to its cron expression, the latest run state and time, and failed and cancelled counts. The daily flows (`anonymous_telemetry_send`, `webhook-configure`) may show "No run yet" on a new stack.
3. Select the `clean-up-deadlocks` row. Expected: the run list is filtered to that flow and to the last 24 hours.

## Scenario 4: failed and cancelled runs are visible (edge case on cancelled runs)

Only `git_repositories_sync`, `git-read-only-repositories-check-refs` and `merge-watcher` cancel a new run while one is still running (`concurrency_limit=1` with `CANCEL_NEW`). `clean-up-deadlocks` has no concurrency limit, so a hanging run of it does not produce cancelled runs.

1. Create runs in the states that a stalled flow produces, without a code change. Run this script in the server container (`docker exec <server container> python /tmp/seed_runs.py`, after `docker cp`). It creates runs of `git_repositories_sync` with a planned start in the last hour, then forces their state, so none of them starts:

   ```python
   import asyncio
   from datetime import UTC, datetime, timedelta

   from prefect.client.orchestration import get_client
   from prefect.client.schemas.filters import DeploymentFilter, DeploymentFilterName
   from prefect.states import Cancelled, Failed, Scheduled


   async def main() -> None:
       async with get_client() as client:
           name_filter = DeploymentFilterName(any_=["git_repositories_sync"])
           deployment = (await client.read_deployments(deployment_filter=DeploymentFilter(name=name_filter)))[0]
           now = datetime.now(tz=UTC)
           for final_state, minutes_ago in [(Cancelled, 10), (Cancelled, 20), (Cancelled, 30), (Failed, 40)]:
               run = await client.create_flow_run_from_deployment(
                   deployment.id, state=Scheduled(scheduled_time=now - timedelta(minutes=minutes_ago))
               )
               await client.set_flow_run_state(run.id, final_state(message="manual check"), force=True)


   asyncio.run(main())
   ```

2. Expected: in the summary, the `git_repositories_sync` row shows Failed 1 and Cancelled 3 in red badges, and its latest run stays `COMPLETED`.
3. Select the row, then add the state filter "Cancelled". Expected: the Workflow, Type and two Expected start tags stay, and the list shows the 3 cancelled runs, which never started.

## Scenario 5: GraphQL contract

Run the example query from [contracts/graphql.md](contracts/graphql.md) in the GraphQL sandbox (`/graphql`), with `$name` = `clean-up-deadlocks` `$since` = the `window_start` value and `$until` = the `window_end` value from `InfrahubTaskScheduledWorkflows`. Expected: `count` > 0, and every node has `workflow_type: INTERNAL`.
