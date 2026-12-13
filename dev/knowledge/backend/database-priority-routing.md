# Database Routing by Request Priority

> Part of: `dev/knowledge/backend/` | Related: [query-pattern.md](query-pattern.md), [api-backpressure.md](api-backpressure.md), [async-tasks.md](async-tasks.md)

How the read sessions of a Neo4j cluster deployment run on the writer (the leader) or on a reader,
depending on the priority (high, medium, low) of the API request or workflow run that opens them.
The setting is `INFRAHUB_DB_WRITER_READ_PRIORITIES`; the operator steps are in the
[high availability guide](../../../docs/docs/deploy-manage/install-configure/production-deployment/high-availability.mdx#run-the-reads-of-a-priority-on-the-cluster-leader).

## One driver, two destinations

Keep a single driver. A Neo4j driver fixes its routing policy (`INFRAHUB_DB_POLICY`) when it is
created and caches one routing table per database, so a session can choose only its access mode:
`READ_ACCESS` runs it on a reader the policy allows, `WRITE_ACCESS` on the writer. A read session
that serves a priority in `writer_read_priorities` opens with `WRITE_ACCESS`; every other read
session opens with `READ_ACCESS`. Sending different priorities to different readers would need a
driver, and a connection pool, per policy.

A read session that opens with `WRITE_ACCESS` needs the writer. While the cluster has no leader, for
example during a leader election, the driver raises `SessionExpired` when the session runs a query;
the session then reopens with `READ_ACCESS` and runs the query again on a reader. With the setting
empty, the GraphQL queries of the web interface, which sends `high`, need no leader as long as their
request's write session runs no query (see below); without this fallback, listing `high` would make
them fail during an election. A transaction started in a read session that opened with
`WRITE_ACCESS`, and every write session that runs a query, still fail without a leader.

The setting requires the `neo4j` protocol and database type, because only a routing driver sends a
read session elsewhere than the writer.

## Only read sessions follow the priority

Open a session with `start_session(read_only=True)` when its work can run on a reader. A write
session (the default) runs on the writer whatever its priority, because only the writer accepts
writes.

- GraphQL query resolvers each open a read session, so the reads of the GraphQL API follow the
  priority of the request, including the queries a workflow sends through the SDK (see below).
- The session the GraphQL app opens for the request, and the one REST endpoints get from `get_db`,
  are write sessions: the queries of authentication, branch lookup and mutations run on the writer.
  A JWT check runs no query, and the branch lookup queries the database only for a branch that is
  not in the worker's registry; a session that runs no query opens no connection.
- Infrahub passes no bookmarks between sessions. A read session on a follower can miss a write that
  another session committed just before, so keep a read that must see that write in the write
  session, or in a transaction of it.

## Keep reads moved to the writer out of the stress signal

A reference query that runs in a read session moved to the writer does not feed the admission
layer's [database-stress signal](api-backpressure.md#the-database-stress-signal). Each worker keeps
one floor and one window, and the writer and the readers carry different loads, so mixing their
timings would compare a reader's timing with the writer's best one.

- GraphQL loads permissions, and with them the reference query, in a read-only session, so the
  query follows the request priority: requests of a priority in `writer_read_priorities` add no
  sample.
- REST endpoints load permissions in their write session, which runs on the writer for every
  priority; those samples still feed the signal.
- The check reads the access mode the session opened with, not the priority, so a session that fell
  back to a reader during a leader election feeds the signal again.

## Do not shed the priorities moved to the writer for stress

Exempt every priority in `writer_read_priorities` from the stress shed (`stress_exempt_priorities` of
`AdmissionController`). Their reads no longer run on the readers, but the samples of the other
priorities do, so the readers' load would otherwise shed the requests that the setting moved off the
readers.

- Stress never sheds an exempt request. CoDel and the backstop still shed it, and the `Retry-After`
  of that shed follows the stress tier and the sustained load as for any class, so that a client
  under load keeps backing off ([ADR 0007](../../adr/0007-adaptive-retry-after-under-load.md)).
- The signal does not protect the writer for them: a load on the writer, such as a large import,
  slows these requests down without a stress shed.
- The exemption follows the priority, not where a session ran, so it stays during a leader election.

## Where the priority comes from

`infrahub/execution_priority.py` holds the execution priority in a context variable that a session
reads when it opens. Tasks started inside a binding inherit it.

- API: `RequestPriorityMiddleware` binds the class of the `X-Priority` header for each HTTP request.
  A missing or unknown value binds `medium`, as in the admission layer. WebSockets bind none.
- Task workers: the worker binds the priority of the work queue the flow run came from, which is
  the lane it runs in also when only the catalogue default chose it.
- Startup, the scheduler and the CLI bind none, and their read sessions open with `READ_ACCESS`.

Build an SDK client with `get_client()` inside the request or flow run that uses it.
`build_client()` sets the client's default priority from the bound priority, so every query the
client sends carries it as `X-Priority`. Outside of a binding, the client keeps the default that
`INFRAHUB_PRIORITY` sets, or sends no priority and the API serves its queries as `medium`.

A flow that sets the client's request context from its `InfrahubContext` sends the priority of that
context instead. That is usually the lane of the run, but not for a run that an automation started:
the automation dispatches it to its deployment's default queue, while its context carries the
priority of the work that emitted the event. Such a run sends its SDK queries at one priority and
opens its own database sessions at another.
