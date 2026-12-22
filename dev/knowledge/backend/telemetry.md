# Telemetry

> Part of: `dev/knowledge/backend/` | Related: [Events System](events.md), [Asynchronous Tasks](async-tasks.md), [Licensing](licensing.md)

Infrahub gathers an anonymous usage snapshot once a day. The snapshot is always stored locally
(so air-gapped and opted-out deployments still retain their own history) and, unless the
operator opts out, is also sent to the OpsMill telemetry endpoint. It exists to understand
adoption and scale, never to capture customer data.

## Collection flow

A daily Prefect flow (`anonymous_telemetry_send`, cron ~02:00 UTC with a per-deployment random
minute) gathers the payload, stores it as a `TelemetrySnapshot`, then conditionally sends it:

```text
anonymous_telemetry_send (daily)
  └─ build_anonymous_telemetry_gatherer(database) → AnonymousTelemetryGatherer.gather() → TelemetryData
       └─ TelemetrySnapshot.save()        ← ALWAYS stored locally first
            └─ opted out?  → mark "skipped"
               opted in?   → POST to endpoint → mark "sent" / "failed"
```

Each run opens a database session of its own and gives it to the gatherer. Runs can start at
the same time, for example the overdue runs a task worker finds after a restore of the task
manager database, and a session serves one coroutine at a time.

The random cron minute spreads load across deployments; it is why the windowing below is
anchored to a calendar boundary rather than to the moment the flow happens to run.

## What is collected — by category

The payload groups metrics into categories. Fields are documented in the payload contract; the
distinction that matters operationally is each category's **temporal model** (below).

| Category | What it covers |
|----------|----------------|
| Deployment | anonymous deployment id, Infrahub version/type, Python/platform |
| Workers | worker pool size and active count |
| Server | API server process count and active count, one API server container's CPU and memory, and how many processes share it |
| Task workers | task-worker process count and active count, and one task worker container's CPU and memory |
| Branches | total and open (non-system) branch counts |
| Accounts | active accounts, account groups |
| Schema | node/generic kind counts, last schema change |
| Features | how many objects of adoption-signalling kinds exist (artifacts, repos, generators, …), counted in two ways (below) |
| Database | database type, node/relationship counts, objects that have an artifact or a generator instance, server versions, the CPU and memory Neo4j can use |
| Prefect | event tally, automation counts, work-pool state, task manager database type and version |
| Activity (24h) | logins, checks, started validators per kind, artifacts, branch actions, webhook deliveries, runs of the workflows that execute generators, artifact generations, checks, Transformations and the proposed change pipeline |
| License | license status, the kind of situation the edition names, and the start and end of the current evaluation or license; the key is absent when no license is required |

### Activity (24h) field semantics

| Field | Counts |
|-------|--------|
| `logins` / `unique_logins` | Interactive sign-ins only — password, OIDC, OAuth2. Per-request API-key/token authentication is stateless and never emits a login event, so token-authenticated SDK/CI traffic is **not** included. |
| `checks_started` / `_passed` / `_failed` | Validator lifecycle events (see the checks caveat under Graceful degradation). |
| `artifacts_created` / `_updated` | Artifact lifecycle events. |
| `branches_created` / `_merged` / `_deleted` | Branch lifecycle events. |
| `webhooks_fired_success` / `_failure` | Terminal `webhook-process` flow-run states. |
| `validators_started` | The validators that `checks_started` counts, split by kind: one key per kind that inherits from `CoreValidator`, `0` for a kind with no started validator. `CoreDataValidator` and `CoreSchemaValidator` are always `0` (see the checks caveat under Graceful degradation). |
| `workflow_runs` | One row per workflow and end state (`COMPLETED`, `FAILED`, `CRASHED`, `CANCELLED`) with the number of runs and their summed run time in whole seconds. Only the workflows in `REPORTED_WORKFLOW_NAMES` are read. A workflow with no ended run has no row. The end state is the state of the run, not the result of the work: the three workflows that run inside a proposed change (`run-generator-as-check`, `git-repository-check-artifact-create`, `git-repository-run-user-check`) record a failed generator, artifact generation or check as a failed check and end in `COMPLETED`. Inside a proposed change, `run-generator-as-check` and `git-repository-check-artifact-create` run for the targets that the change affects and for every target that has no generator instance or no artifact of the definition yet. They run for every target when the change touches the query, the definition or its file in the repository, or when the affected targets cannot be determined. A proposed change with no such target adds no run of either. |

Rows are keyed by workflow name, never by run name: a run name can contain a name the customer chose.

### Two ways of counting in `features` and `database.node_count`

- `features.CoreArtifactDefinition`, `CoreCheckDefinition` and `CoreGeneratorDefinition` count the
  objects that exist on the default branch. The other `features` keys count graph vertices with the
  label, on every branch and with deleted objects included, so they do not go down when an object
  is deleted. They go down when a branch is deleted and the vertices that only it used go with it.
- `database.node_count.artifact_target`, `with_artifact`, `with_generated_artifact`,
  `generated_artifact` and `with_generator_instance` also count on the default branch only.
  Artifacts and generator instances are stored per branch, so one generated on another branch is
  not counted. `with_generated_artifact` needs a `storage_id` on the artifact, because the artifact
  exists before its first generation stores content. A generator instance is created before the
  generator's code runs, so `with_generator_instance` includes an object whose only run failed in
  the generator. A run that fails earlier, while the repository is prepared, creates no instance. A
  generator definition with `execute_after_merge: false` does not run after a merge, so the
  instances of its runs inside proposed changes stay on the source branches. Its objects are
  counted only after the generator has run for them on the default branch, which a user or a
  trigger rule with a generator action can start.

The three reads behind these five totals and the definition-count read each set a 60-second
Neo4j query timeout (`GRAPH_QUERY_TIMEOUT_SECONDS`). A timeout reports `null` for that read
through `safe_metric`; the other counts continue. This bounds query execution on the server,
not time waiting for a connection. On a test graph with 50,006 artifact targets, 150,024 artifacts
and 50,020 generator instances, the three node-total reads took about 5.4 seconds together.
That measurement is of an earlier form of the artifact read and the generator instance read, which
cost about 131 database hits for each artifact and about 69 for each instance. The current form
costs about a third fewer on a test graph with 6,400 artifacts and was not measured on the large
graph. The count of artifact targets can read one edge of every node in the graph
([measurement](../../specs/infp-749-telemetry-usage-counts/research.md), R10).

## License block

`license` holds the license status of the deployment. It appears whenever the license service reports
a status other than `not_required`. The daily flow runs on a task worker.
`build_anonymous_telemetry_gatherer` passes a `LicenseStatusReader` for the worker's license service
to `AnonymousTelemetryGatherer`. The gatherer reads the status and calls
`license/reporting.py::license_block` to build the block.

| Field | Value |
|-------|-------|
| `status` | `valid`, `invalid` or `unknown` (see [Licensing](licensing.md)) |
| `kind` | The machine-readable name of the situation the edition sets, such as `evaluation`, or `null` |
| `starts_at` | First instant of the current evaluation or license as ISO 8601 text, or `null` |
| `ends_at` | First instant after it as ISO 8601 text, or `null` |

- Infrahub Community reports `not_required`. The snapshot omits the `license` key when the field is
  empty (`exclude_if` on `TelemetryData.license`).
- Every value is text or `null`, never a number, so the block cannot break the checksum (see
  [CPU and memory figures](#cpu-and-memory-figures)).
- A license service that raises gives `status: unknown` with every other field `null`;
  the reader logs the error. A block that cannot be built is reported through
  `safe_metric` and left out of the snapshot.
- It is part of the stored snapshot, so it is kept when sending is turned off, and the air-gapped
  export carries it.

Adding a key does not change the snapshot's `payload_format` (`TELEMETRY_VERSION` in
`telemetry/constants.py`).

## CPU and memory figures

The `database`, `server` and `task_workers` blocks report how much CPU and memory each component
is allowed to use, so a deployment's size can be compared with its licence tier. Every field is
described in the [payload contract](../../specs/infp-631-resource-telemetry/contracts/telemetry-resources.md).

The API server and task-worker figures come from two sources:

- **The container limit**, from the Linux "cgroup" files where Docker or Kubernetes writes the
  limit it puts on a container, for example "2 CPUs and 4 GB".
- **The whole machine**, from psutil, for example "18 CPUs and 64 GB".

If a container limit is set, the limit is reported, because that is all Infrahub can use. If no
limit is set, the machine's figures are reported, because Infrahub can then use the whole machine.
Both sources are needed: inside a container psutil still sees the whole machine, and without a
limit the cgroup files have no number to give. Three exceptions:

- A limit that is set but cannot be read is reported as unknown (`null`), never as the machine's
  figure, which could be far too high.
- The assigned CPUs come only from the container limit. With no limit they stay `null`.
- The usable CPUs are the smallest of the machine's CPU count, the container's CPU limit and the
  number of CPUs the process is pinned to, if it is pinned.

`server` and `task_workers` each report **one of their containers whole** in `per_container`, and
how many processes share it in `processes_per_container`, so
`per_container × active ÷ processes_per_container` is the component's total. A task worker has its
container to itself. The API server runs several gunicorn processes in one container (4 by default
in Docker Compose): the gunicorn worker class puts gunicorn's worker count in each process's
environment (`INFRAHUB_INTERNAL_PROCESSES_PER_CONTAINER`) before the app loads, and a process that
gunicorn did not start counts 1. Their `total` and `active` count processes the same way `workers`
does, which stays unchanged: `server.total + task_workers.total` equals `workers.total`, except for a
process that stopped about two hours earlier and is only remembered by its presence key.

Every CPU and memory figure is a whole number, except the database's two memory settings, which
are text. Keep every new numeric figure a whole number: the telemetry endpoint checks the checksum
by writing the received data out again in JavaScript, which writes `2.0` as `2`, so a float with a
whole-number value fails the check and the endpoint drops the whole report. For the same reason,
never use a whole number written as text, such as `"42"`, as a key of a map in the report:
JavaScript writes such a key before the other keys of the map, so the checksum no longer matches.

Each API server and task-worker process stores its own figures in the cache. At startup and then
every 5 minutes, the main loop starts a read of the limits on a separate thread, so that a slow read
never holds up requests and flows, and stores the reading under
`workers:resources:{component}:worker:{worker_id}` for 2 hours. The report runs once a day, so a
reading every 5 minutes still catches a limit changed while Infrahub runs, and the 2-hour expiry
keeps a reading while a long task holds up the main loop. The report uses only the readings of the
workers whose "alive" key, written every 5 seconds by the heartbeat thread with a 15-second expiry,
is still set, so a stopped worker's reading is ignored although it stays in the cache. The database
figures come from Neo4j itself when the report runs. Its `memory_total` is its container's memory
limit, or the whole machine's memory when no limit is set, and `memory_available` is the free memory
under it; a Kubernetes memory request is not a limit. What Neo4j is set up to use is in
`memory_heap_max_size` and `memory_pagecache_size`: its heap (`server.memory.heap.max_size`) and
page cache (`server.memory.pagecache.size`) settings, as text in Neo4j's format such as `1.00GiB`,
`null` when unset. The Neo4j Docker image sets a 512 MiB page cache on its own when none is
configured, so under Docker the page cache is never `null`.

```mermaid
flowchart LR
    limits["Allowed CPU and memory<br/>container limit, or the whole machine<br/>ProcessResources"]
    subgraph process["One Infrahub process: an API server or a task worker"]
        main["Main work<br/>asks for a new reading every 5 min<br/>refresh_resources()"]
        reader["Side helper<br/>looks up the numbers"]
        beat["Heartbeat<br/>says it is alive every 5 s<br/>WorkerHeartbeat"]
        main -->|asks| reader
        reader -->|returns the numbers| main
    end
    readings[("Readings<br/>kept 2 h<br/>workers:resources:*")]
    alive[("Alive signals<br/>kept 15 s<br/>workers:active:*")]
    report["Daily report<br/>uses the readings of live workers<br/>AnonymousTelemetryGatherer"]
    limits -->|looked up| reader
    main -->|stores the reading| readings
    beat -->|alive signal| alive
    readings --> report
    alive -->|which workers are alive| report
```

<!-- Extracted from specs/infp-631-resource-telemetry on 2026-10-08 -->
An empty figure is `null`, never zero. For the API server and task workers the CPU pair shows why:
`processor_available` set with `processor_assigned` empty means no CPU limit is set, and both empty
means a limit is set but could not be read, or no process of that component has reported. Two
things cannot be seen from inside a container: a limit set above the container's own view, for
example on a Kubernetes node that itself runs in a container, and Kubernetes CPU requests, which
reserve CPU but do not limit it. A limit set only on a pod is seen: on Kubernetes 1.37 the pod's
limit is also written on a container that sets none. One container stands for every copy of a
component, so every copy is assumed to run with the same settings. The process count comes from how
gunicorn was started: an API server started another way with several processes counts as one per
container, which overstates its total. Why it is built this way:
[ADR 0021](../../adr/0021-resource-allocation-telemetry.md).

## Temporal models (the important part)

Not every number means the same thing over time. There are three kinds:

1. **Point-in-time snapshot** — most metrics (node/relationship counts, accounts, branches,
   schema, features, workers, database info, license) are the *current* value at gather time. Re-running
   the flow reflects the graph as it is now.

2. **Cumulative over stored events** — `prefect.events` counts the events of each type still
   stored by the task manager. With the default settings, hourly cleanup deletes Infrahub events
   older than 7 days. Different retention settings make these totals hard to compare across
   installations.

3. **Windowed — previous full UTC day** — every `activity_24h.*` metric counts only events (or
   flow runs) within `[yesterday 00:00 UTC, today 00:00 UTC)`. This is the
   precise daily signal that supersedes the coarse cumulative tally for activity. An event is
   placed by the time it occurred and a webhook run by its start time. A `workflow_runs` run is
   placed by its expected start time, the only time the task manager's run history groups by.

The contrast between (2) and (3) is deliberate: `prefect.events` answers "roughly how much of X
is Prefect holding right now", while `activity_24h` answers "exactly how much X happened
yesterday".

## Windowing

`get_activity_window()` returns the half-open interval `[start, end)` where `end` is midnight
UTC of the current day and `start` is 24h earlier — the previous full calendar day. Because it
is anchored to the midnight boundary (not to `now`), consecutive daily runs tile exactly with no
overlap or gap regardless of the jittered cron minute. The upper bound is exclusive; the event
counters pull their query's inclusive `until` back one microsecond so an event stamped exactly on
midnight lands in one window only, never two.

### Retention interaction

The daily flow runs between 02:00 and 03:00 UTC, 26 to 27 hours after the window starts.
The [default retentions](task-manager-retention.md) cover that interval. With a one-day
retention, hourly cleanup can remove records from the start of the window before the flow runs.
Event counts depend on when events occurred. Webhook counts use the run's start time, but
cleanup expires finished runs by end time. A webhook that started early and finished later can
still count. Missing records can lower the counts without a warning or a `null` value. The
flow reads only the previous day and does not backfill missed days.

`workflow_runs` has a shorter limit: deleting a branch deletes the ended flow runs tagged with it.
The runs of a branch that is deleted before the daily flow runs are in no row. Every reported
workflow except `proposed-changed-pipeline` tags its run with the branch, so the rows of the
workflows that run inside a proposed change are a lower bound when branches are deleted after the
merge. Events are not deleted with the branch.

## Graceful degradation

Many metric sources are gathered through a single helper (`safe_metric`) that isolates failures:
if a source raises, that field is reported as `null` (and the failure is logged with the name of
the value and the type of the exception) while the rest
of the payload is still built, stored, and sent. A source that succeeds with nothing to count
reports `0`. So **`null` means "could not measure", `0` means "measured, nothing there"**.

The new CPU and memory figures for the API server and the task workers, and the database's
`processor_assigned`, `memory_heap_max_size` and `memory_pagecache_size`, are protected this way. So is
`prefect.database`, the task manager database type and version, which is also `null` while the task manager is older than
the task worker during an upgrade, because an older task manager does not serve the route that reports them. Several older parts are not,
among them the list of workers and the database block, including its CPU and memory figures: a
failure in any of them stops the whole report.

`workflow_runs` is the one place where a failed read is not a `null` field: a workflow whose run
history cannot be read gets one row with `state`, `runs` and `run_seconds` set to `null`, so the rows
of the other workflows are kept. In `features`, only the three definition counts are protected; a
failure in one of the older counts stops the whole report. In `database.node_count`, the five
artifact and generator totals are protected: `artifact_target` and `with_generator_instance` are
`null` on their own, and `with_artifact`, `with_generated_artifact` and `generated_artifact` are
`null` together, because one query reads them.

`validators_started` is read in two steps, the validator kinds from the schema and then one count
per kind. When the kinds cannot be read, the whole map is `null`; when one count fails, only that
kind is `null`. Neither failure changes another activity field.

A read of the task manager that gets no answer does not fail at once. With the defaults of the
Prefect client, a request waits 60 seconds for an answer and is tried 6 times, with waits of 2, 4,
8, 16 and 32 seconds in between, so one unanswered read takes about 7 minutes. The 8 run history
reads and the counts per validator kind have a deadline of their own,
`TASK_MANAGER_READ_DEADLINE_SECONDS` (60 seconds): a read that has not returned by then is given up
and reported as `null`, so a task manager that accepts connections and does not answer delays the
report by at most 1 minute for each of them. The older reads of the task manager have no deadline.

The event counts of `activity_24h` (`logins`, `unique_logins`, the check, artifact and branch
counts, and each kind of `validators_started`) validate the response of the task manager. A
response that is not a list of buckets with a count is a failed read and gives `null`. The
`prefect.events` tally has no `null` value and is not read through `safe_metric`, so it counts
such a response as no event.

One caveat on the check metrics: `checks_started` counts every validator that starts, but
`checks_passed`/`checks_failed` are only emitted for validators that run through the checks
runner. A validator that concludes without executing checks (a trivial no-op) is counted in
`checks_started` only, so `started` can exceed `passed + failed` without any run being
incomplete.

A second caveat: the data integrity validator (`CoreDataValidator`) and the schema integrity
validator (`CoreSchemaValidator`) send no started, passed or failed event. The pipeline of a
proposed change runs them, and the report does not count them: `checks_started`, `checks_passed` and
`checks_failed` leave them out, and their two keys in `validators_started` are `0` in every
report. `0` for one of the other four kinds means that no validator of the kind started.

## Storage & access

Snapshots are stored as `TelemetrySnapshot` nodes with a `remote_send_status`
(`pending`/`sent`/`skipped`/`failed`). They are readable regardless of opt-out via
`infrahubctl telemetry list` / `infrahubctl telemetry export` or `GET /api/telemetry/snapshots`,
both gated on the `READ_TELEMETRY` global permission.

## What the telemetry endpoint checks

Do not treat status 200 from the telemetry endpoint as proof that a change to the report works: the
endpoint checks the envelope and not the keys inside `data`. Confirm a new or changed key with the
owner of the data warehouse models.

The endpoint is a separate OpsMill service, and its code is not in this repository. It answers with
status 400 when:

- the body is not JSON, or `data` is not a JSON object
- `kind`, `payload_format`, `data` or `checksum` is missing
- `data.deployment_id` is missing or is not a UUID
- the checksum does not match the data, which the two rules for numbers and map keys under
  [CPU and memory figures](#cpu-and-memory-figures) prevent

It does not check the values of `kind` and `payload_format`, the keys and values inside `data`, or
the size of the body. A new key, a removed key or a key with another type does not make the endpoint
reject a report.

The endpoint stores each accepted report as one JSON file in a storage bucket. It starts the write
and answers without waiting for it, so status 200 does not show that the file was written.

## Key Locations

| Path | Purpose |
|------|---------|
| `backend/infrahub/telemetry/tasks.py` | Daily flow, payload assembly, remote send |
| `backend/infrahub/telemetry/task_manager.py` | Windowed event / webhook-run counters, run rows of the reported workflows, task manager database version |
| `backend/infrahub/prefect_server/database_version.py` | Task manager route that reports its database type and version; the task worker has no connection to that database |
| `backend/infrahub/telemetry/utils.py` | Degradation helper, 24h window functions, infrahub-type detection |
| `backend/infrahub/telemetry/database.py` | Database and node-count metrics |
| `backend/infrahub/telemetry/resources.py` | Reads a process's CPU and memory limits and the machine's figures |
| `backend/infrahub/serve/worker.py`, `backend/infrahub/serve/processes.py` | The gunicorn worker class records how many processes share the container; each reading carries that count |
| `backend/infrahub/services/scheduler.py`, `backend/infrahub/tasks/recurring.py` | The 5-minute schedule on the main loop that starts each read of the figures on a separate thread |
| `backend/infrahub/services/heartbeat.py` | The heartbeat thread whose "alive" keys decide which workers' readings the report uses |
| `backend/infrahub/services/component.py` | Stores each process's CPU and memory reading for 2 hours, and reads back the live workers' readings |
| `backend/infrahub/telemetry/models.py` | Payload schema |
| `backend/infrahub/license/reporting.py` | License block (`license_block`) |
| `backend/infrahub/workflows/catalogue.py` | Registers the `anonymous_telemetry_send` deployment |

## See Also

- [Events System](events.md) — the Prefect events the activity metrics count
- [Asynchronous Tasks](async-tasks.md) — how the daily flow is scheduled and run
- [Licensing](licensing.md) — the license service the license block reads
