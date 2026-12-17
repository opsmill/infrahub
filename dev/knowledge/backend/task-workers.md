# Task Workers

> Part of: `dev/knowledge/backend/` | Related: [Async Tasks](async-tasks.md), [ADR-0003](../../adr/0003-asynchronous-tasks.md)

How a task worker finds, claims and starts flow runs, and what that means for the
[priority lanes](async-tasks.md#priority-lanes). The worker is `InfrahubWorkerAsync`
(`backend/infrahub/workers/infrahub_async.py`), a Prefect `BaseWorker` that runs every flow in the
worker's main event loop; the enterprise worker subclasses it without changing how runs are claimed.

## Task-manager access and CSRF

Keep the task manager on the internal service network; it is not intended for public exposure.
Cross-site request forgery (CSRF) protection stays off by default for this deployment model.
Enabling it adds token-request overhead without enough benefit for the intended internal service
access to justify that cost.

Infrahub's Prefect clients default `PREFECT_CLIENT_CSRF_SUPPORT_ENABLED` to `False`, avoiding a
refused token request from each new client. The server applies this through
`backend/infrahub/task_manager/client_settings.py::prefect_client_defaults`; the worker applies the
same default in `backend/infrahub/workers/infrahub_async.py::InfrahubWorkerAsync.setup`.

## From scheduled to running

A worker polls the work pool every `worker_polling_interval` seconds (default 2). Each poll asks the
Prefect server for runs due within the next 10 seconds (Prefect's prefetch window) across every queue
in the pool, and gets back at most 100 of them at the default interval (see [Poll size](#poll-size)),
ordered by queue precedence and then by scheduled time. A poll changes nothing on the server: a run
stays `SCHEDULED` until a worker claims it.

Claiming and starting one run takes five sequential calls to the Prefect API in four steps (step 3
makes two). All of them except the `Running` report in step 4 go through the worker's own Prefect
client, which holds 16 connections for the whole worker; the deployment and flow reads are mostly
answered from memory (see [Deployment and flow reads](#deployment-and-flow-reads)):

1. read the deployment, to check that it still exists;
2. propose `Pending` — this is the claim, and the server rejects it if another worker got there first;
3. read the deployment and the flow again, to build the job configuration;
4. start the flow in the worker's event loop, which reports `Running` through a client of its own.

The worker signals the start without an infrastructure id: the flow runs in its own event loop, so
there is no infrastructure to record or to kill when a pending run is cancelled.

The worker skips two steps Prefect workers take for every run, because nothing in Infrahub reads their
result and each costs the task manager one request per run: it does not label the run with the worker
and its work pool, and it does not propose the `Submitting` state between `Pending` and `Running`.
The flow starts right after its claim, so the `Submitting` state would last a few milliseconds and cost
one more state transition, of the four each run made.

A run that has been claimed (`Pending` or later) belongs to one worker and is never reordered: queue
precedence orders runs only while they are still `SCHEDULED` on the server.

## Deployment and flow reads

Serve the deployment and flow reads of a claim from memory: the worker keeps each deployment and
flow it reads until it restarts (`InfrahubWorkerAsync._cache_definition_reads`,
`infrahub/workers/read_cache.py::ModelReadCache`). Prefect issues those three reads for every
claimed run, through the worker's client and with no way to hand them in; under a backlog they made
up about a sixth of all Prefect API requests. Each read returns a copy, concurrent reads of a
missing entry share one request and its result or error, and the next read after a failed one asks
the server again.

Infrahub saves its deployments when the task manager is set up and when `infrahub upgrade` runs,
never changes a flow, and deletes neither. A deployment's content comes from the code, so it changes
only with an upgrade:

- both documented upgrade procedures start or restart the task workers after `infrahub upgrade`
  (see the [upgrade guide](../../../docs/docs/deploy-manage/maintain-upgrade/upgrade/community.mdx)).
  A worker that started before the upgrade and is not restarted keeps the old deployments, and
  fails every run of a workflow whose module or function changed, because it loads the flow
  function from the old entrypoint;
- when an operator deletes a deployment, its scheduled runs go with it, so a worker still holding
  one of them from a poll fails to claim it. A run the deletion leaves scheduled, such as one
  awaiting a retry, still starts on a worker that read the deployment before, instead of being
  cancelled, until that worker restarts.

## Bounded submission

Claim only as many runs as the submission window holds, from the head of the latest poll; leave the
rest scheduled on the server. A worker that claimed every run of every poll queued each later poll,
and every later high-priority run, behind the claims of the whole backlog on its 16 connections:
under a generator-driven backlog of computed attribute runs, branch creation waited about 40 times
longer than its own execution. Unclaimed runs keep their place in the server's priority order, so the
next poll brings a newly scheduled high-priority run to the head of the window.

The window holds eight runs, half of the client's connections, so a poll or a state proposal never
waits behind submissions. A slot is freed as soon as its flow has started, and the next candidate
of the latest poll is taken right away instead of waiting for the next poll. A new poll replaces the
candidates of the previous one, leaving out the runs the worker took since then: a poll read before
those claims landed still lists them as `SCHEDULED`, and claiming one again wastes a claim or, once the
run has finished, can run it a second time (see
[Reservations between workers](#reservations-between-workers)). Under
the same backlog, bounding the claim made branch creation about ten times faster while the backlog
drained at least as fast as with the unbounded claim.

A submission that fails, for example when the reservation cache cannot be reached, is logged and
gives back the slots of its batch. The worker keeps polling, and the runs it did not claim stay
scheduled on the server for the next poll.

The window bounds runs being claimed, not runs executing: a worker runs any number of flows at once.
Prefect's `--limit` does not cap executing flows either. Prefect frees a run's limit slot as soon as
the worker signals the start without an infrastructure id, so `--limit` caps only the runs being
claimed and started.

## Poll size

The worker asks each poll for at most 50 runs per second of `worker_polling_interval`, up to 200: 100
runs at the default interval of 2 seconds. Prefect's client sends no limit, so the task manager would
return up to its default of 200, and the worker overrides Prefect's private
`_get_scheduled_flow_runs` to send one. A Prefect upgrade can rename that method;
`backend/tests/unit/workers/test_infrahub_async.py::test_prefect_worker_polls_through_the_method_the_worker_overrides`
fails when Prefect's poll loop no longer calls it. The task manager refuses a limit above its
`PREFECT_SERVER_API_DEFAULT_LIMIT`, and Prefect's poll loop stops on that error, so after a refused
limit the worker logs a warning and polls without a limit.

The window takes runs only from the head of the latest poll, and the next poll replaces the rest, so
most of a 200-run poll is never used while the task manager still reads and serializes it: a poll of
200 runs cost the task manager about 36–42 ms of CPU and a poll of 25 runs about 13 ms. A poll smaller
than the number of runs a worker starts between two polls leaves that worker waiting for the next
poll: with two workers and a task manager that had CPU to spare, 50 runs per poll cleared a backlog
23% slower than 200 runs, and 25 runs 52% slower. In most configurations measured, a poll of 100 runs
cleared a backlog about as fast as 200; results varied between measurement runs, and one run with
eight workers and one task manager API process found 100 slower. Only polls of 50 runs or fewer were
consistently slower.

## Awaited child runs

Follow every child run a flow run awaits through one shared poll, so that the flow run sends one state
read per second for each 200 awaited runs instead of one for each run. The worker gives each flow run
one Prefect client of 16 connections, shared by the flow's own state proposals and by every
`execute_workflow` call it makes.
A flow that awaited one run per member of a large group with one state read per run and per second
kept more requests in that client than its connections could serve within
`PREFECT_API_REQUEST_TIMEOUT`: the requests failed with `httpx.PoolTimeout`, the flow could not record
its own failure, and the task manager marked it crashed for missing heartbeats.

Inside a flow run, `execute_workflow` creates its run without waiting, then hands it to the follower of
that flow run's client (`services/adapters/workflow/run_follower.py`), which reads the final states of
every run it follows at each poll. Creating a run still takes several requests, so a flow run creates
at most as many runs at a time as the submission window holds; it awaits any number of them. Each flow
run has its own follower and slots. A call made outside a flow run, from the API server, uses a new
Prefect client, so it gets a follower and slots of its own and follows only its own run.

## Reservations between workers

Every worker polls the same backlog, so two workers can take the same run from the head of their
polls. The server rejects a second `Pending` proposal only while the run is pending, running,
cancelling or cancelled, or completed with a persisted result. A run that has failed or crashed, or
completed without a persisted result, accepts it, and the second worker runs the flow again. A poll's
candidates stay in use until the next poll, long enough for a short run that another worker claimed
to finish in the meantime.

While the run has not finished, the losing worker wastes one claim; the window bounds how many such
claims can be in flight at once. Without a reservation, two workers working through the same poll
lose a claim on most runs.

So a worker reserves each run in the cache before claiming it, for 15 seconds and owned by its
`WORKER_IDENTITY`, and concurrent workers claim different runs: a worker may reserve a run it already
holds, which restarts the 15 seconds, a taken run it does not submit gives its reservation back, and
a submitted run keeps its reservation until it expires, so another worker still holding an older poll
skips it. When the cache fails partway through a batch, the reservations the batch already holds are
left to expire. The key, `flow-run-pending-<flow run id>`, is the one earlier enterprise workers
reserved under, so workers of both versions respect each other's reservations during an upgrade.

The reservation must outlive a claim. With unbounded claiming a claim took longer than the 15-second
expiry under load, the reservation lapsed while the first worker was still claiming, and the second
worker claimed the same run.

## Health check

Probe a worker's readiness on `GET /health`, which `prefect worker start --with-healthcheck` serves on
port 8080: the port opens when the process starts. Once the worker exists, it answers 503 until its
startup has finished, so a worker that fails its startup does not pass. Before the worker exists,
Prefect answers 200 (see [Known gaps](#known-gaps)). Once started, the worker answers 503 when it has
not polled for 30 polling intervals.

## No suspension observer per flow run

The worker keeps Prefect from watching each flow run it starts for a suspension request
(`workers/suspension.py`). For every flow run that has a deployment, the Prefect flow engine starts a
suspension observer: a thread with its own event loop, Prefect client and events subscription, which
waits for a `Suspended` state of that run set from outside the process. The worker runs all its flow
runs in its own process, so that is one thread and one connection to the task manager for each flow
run in progress. Since Prefect 3.9.0, each observer also reconnects its events subscription after an
outage, and in a dataset load through two task workers this observer accounted for the rise in the
peak memory of each worker over Prefect 3.8.6. Which allocation stays in memory is not known.

Infrahub never suspends or pauses a flow run. Cancellation does not use this observer: the worker
watches the `Cancelling` events of its work pool through one observer for all its runs, and the worker
cancels only a run that has not started.

The worker registers, for each run it starts, an observer that is already ready and watches nothing,
in the registry of prestarted observers of `prefect._flow_run_suspension`. The engine adopts a
prestarted observer instead of starting its own; it is the mechanism Prefect uses when it starts the
observer before it loads the flow. The registry, its lock and the observer types are private to
Prefect, so a Prefect upgrade can rename them or stop consulting the registry:

- `backend/tests/unit/workers/test_suspension.py` fails when the names move;
- `backend/tests/integration/workers/test_infrahubasync.py::TestWorker::test_flow_run_starts_no_suspension_observer`
  fails when a flow run started by the worker starts an observer again.

The limit: suspending a flow run that a task worker runs, from the task manager UI or API, no longer
stops the flow. Remove the workaround once Prefect lets a worker turn the observer off or shares one
observer between the flow runs of a process.

## Known gaps

- Before the worker exists, while `prefect worker start` checks the work pool, Prefect answers 200 on
  `/health` for up to 30 polling intervals, so a readiness check passes while the Prefect API does not
  answer those checks.
- A worker that dies between claiming a run and starting its flow leaves the run `Pending` for good.
  Zombie detection only watches the heartbeats of running flows (see
  [Liveness and zombie detection](async-tasks.md#liveness-and-zombie-detection)), and nothing returns
  a `Pending` run to the queue.
- A `create-branch` run is tagged with the branch it creates, so it shows in that branch's task list
  and in the unfiltered list, not in the list of the branch it was created from.

## See Also

- [Async Tasks](async-tasks.md) - workflows, priority lanes and their inheritance
- [ADR-0003: Asynchronous Tasks](../../adr/0003-asynchronous-tasks.md) - why Prefect
