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
in the pool, and gets back up to 200 of them, ordered by queue precedence and then by scheduled time.
A poll changes nothing on the server: a run stays `SCHEDULED` until a worker claims it.

Claiming and starting one run takes eight sequential calls to the Prefect API in seven steps (step 3
makes two). All of them except the `Running` report in step 6 go through the worker's own Prefect
client, which holds 16 connections for the whole worker:

1. read the deployment, to check that it still exists;
2. propose `Pending` — this is the claim, and the server rejects it if another worker got there first;
3. read the deployment and the flow again, to build the job configuration;
4. add the worker labels to the run;
5. propose `Submitting`;
6. start the flow in the worker's event loop, which reports `Running` through a client of its own;
7. record the infrastructure id.

A run that has been claimed (`Pending` or later) belongs to one worker and is never reordered: queue
precedence orders runs only while they are still `SCHEDULED` on the server.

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
Prefect's `--limit` caps executing flows instead, and a high-priority run then waits for a running
flow to finish, since nothing preempts a flow that has started.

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
run has its own follower and slots, and a call made outside a flow run, from the API server, follows
its run on its own.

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

## A run ends alone

Keep the end of one flow run inside that run: the worker runs every flow in its own event loop, in the
task group that holds all of its runs, so an exception that leaves `InfrahubWorkerAsync.run` cancels
that group, crashes every other run and stops the worker. Two endings reach `run` as a
`BaseException`, which Prefect's `BaseWorker` does not catch:

- A cancellation of the run alone. Prefect cancels a run of a deployment with a `concurrency_limit`
  when the renewal of its concurrency lease fails three times, and the flow engine records the run as
  `Crashed` before the cancellation leaves it.
- A Prefect signal about the run (`Abort`, `Pause`), for example a flow that suspends itself.

`run` logs both and returns its result, and the other runs continue. A cancellation that the worker
requested, at shutdown, still leaves `run`: it is the only one still pending on the task once the
flow engine has exited, because a cancel scope that cancels itself withdraws its request on exit.
`backend/tests/integration/workers/test_run_isolation.py` covers the three cases.

## Known gaps

- A worker that dies between claiming a run and starting its flow leaves the run `Pending` for good.
  Zombie detection only watches the heartbeats of running flows (see
  [Liveness and zombie detection](async-tasks.md#liveness-and-zombie-detection)), and nothing returns
  a `Pending` run to the queue.
- A `create-branch` run is tagged with the branch it creates, so it shows in that branch's task list
  and in the unfiltered list, not in the list of the branch it was created from.

## See Also

- [Async Tasks](async-tasks.md) - workflows, priority lanes and their inheritance
- [ADR-0003: Asynchronous Tasks](../../adr/0003-asynchronous-tasks.md) - why Prefect
