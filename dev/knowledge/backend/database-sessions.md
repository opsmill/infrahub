# Database Sessions in Application Code

> Part of: `dev/knowledge/backend/` | Related: [async-tasks.md](async-tasks.md), [graphql-execution.md](graphql-execution.md), [task-workers.md](task-workers.md), [query-pattern.md](query-pattern.md)

Why application code runs queries only on a `db` from `start_session()` or `start_transaction()`, and never on the
database object that every flow run and every request in a process shares.

## Run queries only on a session you opened

Code runs queries only on a `db` that `start_session()` or `start_transaction()` returned. A flow opens the
session at its top, and a REST endpoint receives an open one from `Depends(get_db)`; both pass that `db` to every
component they build.

Two kinds of component open a session of their own for each unit of work:

- A component that holds the shared object, such as `InfrahubComponent` in
  `backend/infrahub/services/component.py`, which lives as long as the process
- A component that queries while other code uses the flow's session, such as `LeaseRenewer` in
  `backend/infrahub/git/writeback/store.py`

```python
# ✅ Good - the flow opens a session and the component runs its queries on it
@flow(name="send-report")
async def send_report() -> None:
    database = await get_database()
    async with database.start_session(read_only=True) as db:
        gatherer = build_report_gatherer(db=db)
        await gatherer.gather()

# ✅ Good - a component that holds the shared object opens a session for each unit of work
class InfrahubComponent:
    async def refresh_schema_hash(self, branches: list[str] | None = None) -> None:
        async with self.db.start_session(read_only=True) as safe_db:
            ...  # every query of the refresh runs on safe_db

# ❌ Bad - the component runs its queries on the object every flow run in the worker shares
@flow(name="send-report")
async def send_report() -> None:
    gatherer = build_report_gatherer(db=await get_database())
    await gatherer.gather()
```

The flow and builder names in the first and last examples are placeholders.

## One object per process

`get_database()` in `backend/infrahub/workers/dependencies.py` builds the `InfrahubDatabase` once and returns the
same object on every later call. The API server stores that object on `app.state.db` when it starts, and the task
worker passes it to `InfrahubServices`, so `service.database` is the same object. Each of the three names is the
whole process's database object, not one for the caller.

## The shared object keeps the first session a direct query opens

The shared object is in driver mode: it holds no session until a query runs on it. The first query that runs on it
directly opens a Neo4j session and stores it on the object, and the object never closes it, so every later direct
query in the process runs on that same session (`InfrahubDatabase.session()` in
`backend/infrahub/database/__init__.py`).

`start_transaction()` passes the session of the object it is called on to the new object. On the shared object,
that is the stored session once any direct query has run, so every transaction started from the shared object
then runs on the session that all direct queries use. `start_session()` always opens a new session.

## A worker runs several flow runs at the same time

A task worker runs every flow run in its main event loop, and runs any number of them at once (see
[Task Workers](task-workers.md#bounded-submission)). The API server likewise handles many requests at once in one
event loop. A Neo4j session drives a single connection and cannot serve two coroutines at once, so two flow runs
that query the shared object directly at the same time share one connection. One of them raises
`RuntimeError: read() called while another coroutine is already waiting for incoming data`, and the other can
wait on the socket until the read times out. A test run seldom has two flows querying at the same time, so tests
pass while the worker fails under load.

## What the checks cover

`backend/tests/unit/workflows/test_flow_session_convention.py` checks only the flows in the workflow catalogue that
take a `service: InfrahubServices` parameter, and fails when such a flow uses `service.database` other than through
`.start_session(` or `.start_transaction(`. It does not check flows that call `get_database()`, or components that
receive the shared object, so the review checks those.

The GraphQL app opens one session for each request; a query resolver opens its own session from that one, for the
same reason (see [GraphQL Execution Paths](graphql-execution.md#a-query-resolver-opens-its-own-database-session)).
Tests that race calls need a session for each call (see
[One database session per concurrent path](../../guidelines/backend/testing.md#one-database-session-per-concurrent-path)).
