# Contract: Task manager routes

Infrahub's routes on the task manager (`/api/infrahub/...` on the task-manager service), next to the existing `POST /infrahub/events/filter`. Same trust model as the existing route and Prefect's own API (internal network, no extra authentication).

## `POST /infrahub/task-history/cleanup`

Request:

```json
{"rewrite": "never"}
```

`rewrite` is `never` (default) or `if_freed`.

Response `202`:

```json
{"id": "<job id>", "state": "running", "rewrite": "never", "cutoff": "2026-09-04T00:00:00Z", "deleted_runs": 0, "current_day": null, "size_before": null, "size_after": null, "rewritten": [], "mostly_live": [], "not_rewritten": [], "timed_out": [], "failed": [], "error": null}
```

- Starts a cleanup job in the task manager, or returns the running job if this replica runs one with the same retention period. A request whose `rewrite` is stronger than the running job's (`never` < `if_freed`) raises the job's to it; a weaker or equal one changes nothing. The response shows the job's `rewrite` after the request.
- Response `409` `{"detail": "another cleanup holds the lock"}` when another replica holds the cleanup lock or the local job uses a different retention period.
- Response `403` `{"detail": "Old task runs are not deleted, because PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs"}` when the vacuum switch, as Prefect parses it, does not turn on `flow_runs`, so Prefect's own cleanup deletes no old task runs. For a vacuum type that Prefect does not accept, the detail is `Old task runs are not deleted, because PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED is not valid: <Prefect's error>`. No job starts and no lock is taken.
- Optional `days_to_keep` (1 to 365 whole days) replaces the effective retention for this job only. The task manager subtracts the period from its current time. Invalid values and unknown fields return `422`.
- A shorter period returns `428` with a confirmation prompt before taking the lock, unless this replica already runs a job with that period, which it returns instead. The CLI resubmits the same request with `confirm_shorter_retention: true` only after confirmation.
- No authentication, like Infrahub's existing task-manager route and Prefect's own API; this is a recorded constitution deviation (see plan.md).

## `GET /infrahub/task-history/cleanup/{id}`

Response `200`: the job, same shape as above, with `state` `running`, `completed` or `failed`. `404` `{"detail": "the cleanup is unknown to this task manager"}` when the job is unknown. A process keeps its 100 most recent jobs, including the running job. A restart, a request to another process or eviction of an older job can result in `404`.

- `rewrite` is the job's mode: the one it was started with, raised by a request for `if_freed` while it runs. On Postgres, with `if_freed`, the job rewrites each of `flow_run`, `flow_run_state`, `task_run`, `task_run_state`, `log`, `artifact`, `events` and `event_resources` whose live rows hold less than half of its disk space, whoever deleted its rows and when: rows that Prefect's own cleanup deleted before the job started count too. A table's disk space is its main data and TOAST without indexes, and its live size the sum of `pg_column_size` per column plus 28 bytes a row, measured on a random sample of its pages above 10,000 pages. With `never`, and on SQLite, nothing is rewritten.
- The job decides about the rewrite with the mode it holds once its deletes end. When `if_freed` arrives after a decision with `never`, the job decides again before it completes. A job rewrites at most once.
- `rewritten` lists the tables rewritten, `mostly_live` the tables left because their live rows hold at least half of their disk space, `not_rewritten` the tables whose rewrite still hit the lock timeout after its retries, `timed_out` the tables whose rewrite was stopped at its statement timeout, which leaves them as they were, and `failed` the tables whose rewrite failed with a database error, such as no free disk for the copy, which leaves them as they were; after each table in the last three lists the job goes on with the next table, and a lost database connection or an error that did not come from the database server fails the job; each table joins its list as soon as its rewrite ends, so a failed job lists the tables its rewrite finished; all five are empty with `never` and on SQLite.
- `size_before` (before the deletes) and `size_after` (at the end) are the total size of the eight tables the job may rewrite, and `null` on SQLite.
- `current_day` is the day of end times being deleted, and once the deletes end the last such day; `null` before the first.
- `error` names the exception type and points to the task manager log, which holds the details. Two cases differ: a job that could not confirm it still holds the cleanup lock, which it checks every 30 s, stops its current step, waiting at most 30 s for that step to end, and its `error` is "The cleanup stopped, because it could not confirm that it holds the cleanup lock; start it again"; a job whose delete transaction waited more than 60 s for a lock that another session holds rolls that transaction back, and its `error` is "The runs that ended on <day> stayed locked by another session for more than 60 seconds, so the cleanup stopped".

## `GET /infrahub/task-history/size`

Response `200`:

```json
{"size": 23400000000, "old_runs": 1234, "old_runs_limit_reached": false, "deletion_off_reason": null}
```

- `size` is the disk space in bytes of the six task-history tables with their indexes, from `pg_total_relation_size`, which reads no table data; `null` on SQLite.
- `old_runs` is the number of finished top-level runs older than the task history retention, the runs a cleanup would delete now, counted up to 100,000; `old_runs_limit_reached` is `true` when there are more. The count works on SQLite too.
- `deletion_off_reason` is `null` when the vacuum switch, as Prefect parses it, turns on `flow_runs`. Otherwise it says why old task runs are not deleted, as the `403` of the cleanup start does after `because`, for example `PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED does not turn on flow_runs`. The count of old runs does not change with it.
- On PostgreSQL, the upgrade prints the size and the count in its "Task manager" step, with the reason when `deletion_off_reason` is set. Its "Task history cleanup" step then starts a cleanup with `{"rewrite": "if_freed"}` only when `old_runs` reaches 100,000, which is also the count limit, and `deletion_off_reason` is `null`; otherwise it prints why it skipped (see [cli.md](cli.md)). A task manager without this route answers `404`, and the upgrade then skips its cleanup.

## `POST /infrahub/events/filter` (changed)

Request gains:

| Field | Type | Default | Meaning |
|---|---|---|---|
| `include_total` | bool | `true` | Compute `total`; otherwise `total` is `null` (field first proposed in PR #10379, which is still an open draft; [opsmill/infrahub#11649](https://github.com/opsmill/infrahub/pull/11649) adds it under the same name and default) |

Behaviour changes:

- Events are read newest first, one window at a time: the 2,000 newest events that have one of the filter's event types at or before the filter's `occurred.until` (now when unset), then the next 48,000, then the rest of the range back to the retention. The read stops at the first window that fills the page, or when the range holds no more events of those types; each wider window reads only the events older than the window before it, and the page keeps the events found so far.
- A filter whose event types have no event in its range returns an empty page without reading a window.
- Events of the same time are ordered by their ID, in the direction of the filter's order, so an `offset` skips the same events in every request. A filter that keeps one event per resource is ordered by time only.
- With `offset`, each window is read from `occurred.until` until one returns events, and the wider windows then read only older events, so position paging returns the same events as reading the whole range.
- A filter that keeps one event per resource (`resource.distinct`) reads every window from `occurred.until`, so each resource keeps its newest event of the whole range.
- A filter that sets `occurred.since` is read from that start instead of the retention; the Infrahub server leaves `since` out of the request when the caller did not set it.
- A retention that reaches before 0001-01-01T00:00:00 UTC starts at that time, so the request returns the events up to `occurred.until` instead of failing.
- A filter in ascending order is read in one query over the whole range.
- Every query runs with a plan per query (first proposed in PR #10379, which is still an open draft; carried in [opsmill/infrahub#11649](https://github.com/opsmill/infrahub/pull/11649)).
- Response `total` becomes nullable.

## GraphQL `InfrahubEvent` (no new or changed arguments)

- `count` is computed only when selected.
- A query without `since` reads back the activity log retention from `until`, and at least 180 days, Prefect's own default, whether or not the task manager deletes old events; the `since` description says so. A query by `ids` or `parent__ids` without `since` has no default start: the Infrahub server sends the earliest time as the start, so that an event a list reaches by paging is also found by its ID or its parent's ID.
- `branches`, `account__ids`, `primary_node__ids`, `parent__ids` and the branch-name `event_type_filter` keep their arguments and results, except for the combination in the next item; their matching changes as described in data-model.md. `account__ids`, `parent__ids` and `branches` match exact values, so a `*` or `?` in them, or an account or parent ID that starts with `!`, returns an error; a label match read these characters as a pattern. A negative `offset` returns an error.
- `primary_node__ids` combined with branch names, identity providers or protocols in `event_type_filter` returns only the events that match both; before, the primary node conditions replaced the others (data-model.md, Activities filters).
- `primary_node__ids` is read as up to two requests to the task manager (data-model.md, Activities filters): each returns its events up to the end of the page, the Infrahub server merges them by time and then ID and applies `offset`, and `count` is the sum of both counts. A page whose `offset` plus `limit` is above 1,000 is read as one request that matches the `infrahub.node.id` label, which the task manager pages with the offset (added on 16 Nov). Arguments and results are unchanged.
- The Activities page passes `until` instead of `offset` for "load more"; it already does not select `count`.
