# Python Exception Handling

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](python.md)

Catching, scoping, and suppressing exceptions in the Python backend.

## Catch only what you expect

Do not use bare `except:` or a broad `except Exception` to wrap code you haven't verified can raise something you can recover from — a bare `except:` also swallows `KeyboardInterrupt`/`SystemExit`, and both hide bugs (typos, `AttributeError`, misconfiguration) behind the same handler as the error you meant to catch and make failures silent. A broad catch that stays carries a comment that says why no narrower type works, whether or not ruff flags it.

```python
# ❌ Bad - swallows everything, including programming errors
try:
    node = await get_node(db=db, node_id=node_id)
except Exception:
    node = None

# ✅ Good - catch only what get_node is documented to raise
try:
    node = await get_node(db=db, node_id=node_id)
except NodeNotFoundError:
    node = None
```

Guidelines:

- **Ask whether you need a `try`/`except` at all.** A catch earns its place only around a call that can raise in a way the caller must handle. There is nothing to catch when the guarded step is entirely in your control (assembling an object from already-validated data) or when its failure cannot reach the caller (handing a message to an internal queue). If the concern is a non-critical side effect like telemetry or a notification, move it off the request path — a background task that runs after the response — instead of silencing it in place; see [Post-commit follow-up work is best-effort](../../knowledge/backend/async-tasks.md#post-commit-follow-up-work-is-best-effort).
- **Name the exceptions.** Catch the narrowest type(s) that the called code actually raises. If several are handled the same way, group them: `except (NodeNotFoundError, BranchNotFoundError):`.
- **Check the hierarchy before narrowing.** Infrahub's exception types are mostly direct `Error` subclasses, not a tree — `QueryTimeoutError` is a *sibling* of `DatabaseError`, so catching `DatabaseError` does not cover query timeouts. Verify in `backend/infrahub/exceptions.py` which types the call path actually raises before writing the tuple.
- **Cancellation is not an `Exception`.** `asyncio.CancelledError` subclasses `BaseException`, so `except Exception` — and an `isinstance(result, Exception)` filter over `gather(..., return_exceptions=True)` — lets it through, and a cancelled unit is then counted as a success. Re-raise it before classifying failures so the caller stays cancelled.
- **A `TimeoutError` is not proof your bound elapsed.** `except TimeoutError` around an `asyncio.timeout()` block also catches a `TimeoutError` the wrapped call raises itself (a broker or HTTP client timing out is one). Keep a reference to the context manager, and translate into your own timeout error only when its `.expired()` is true; re-raise otherwise, or a dependency's failure gets reported as your deadline.
- **Keep the `try` body small.** Wrap only the statement that can raise, not a whole block, so an unexpected error elsewhere isn't caught by accident.
- **Never silence.** A bare `except Exception: pass` hides real failures. If there is genuinely nothing to do, comment why, and at minimum `log.debug(...)`.
- **Re-raise what you can't handle.** If you must catch broadly to add context or clean up, re-raise afterwards (`raise` to preserve the traceback, or `raise NewError(...) from exc` to chain).

```python
# ✅ Good - broad catch is acceptable only to add context, then re-raise
try:
    await run_migration(db=db)
except Exception as exc:
    log.error("Migration failed", error=str(exc))
    raise
```

## Bound the wait that follows a cancellation

When a task catches `asyncio.CancelledError` to let work it started finish, wait once, for a named
limit, inside a shielded anyio scope. Then cancel the work still running, give it a second named limit
to stop, and raise the cancellation again. The worker stops its flows by cancelling an anyio task
group, which cancels each flow again on every pass of the event loop, and by default Docker kills the
container 10 seconds after asking it to stop (Kubernetes after 30). A loop that catches each
cancellation spins until the work ends and the container is killed first, and work left running after
the task ends keeps writing after the task's locks are released.

```python
work = asyncio.create_task(finish_started_work())

# ❌ Bad - catches every repeated cancellation and waits as long as the work takes
cancelled = False
while True:
    try:
        await asyncio.shield(work)
        break
    except asyncio.CancelledError:
        cancelled = True
if cancelled:
    raise asyncio.CancelledError

# ✅ Good - bounded waits that the repeated cancellations cannot interrupt, and no work left running
try:
    await asyncio.shield(work)
except asyncio.CancelledError:
    with anyio.CancelScope(shield=True):
        with anyio.move_on_after(DRAIN_TIMEOUT_SECONDS):
            await asyncio.wait([work])
        work.cancel()
        with anyio.move_on_after(STOP_TIMEOUT_SECONDS):
            await asyncio.wait([work])
    raise
```

## Raise domain errors, never HTTP responses

Status-code mapping is an application-layer concern: `backend/infrahub/server.py` registers the
exception handlers that translate `Error` subclasses and validation failures into HTTP responses.
Everything below a route handler — Pydantic models and their validators, core services, GraphQL
resolvers — raises the domain exception and lets that layer pick the status. Raising an HTTP
exception from a model couples transport to a class that non-HTTP callers (the CLI, schema
generation) also use; a validator raises a Pydantic validation error, which FastAPI already
surfaces as a 422 on request paths.

## Best-effort side effects degrade to a safe fallback

A second broad-catch case is a best-effort side effect whose failure must not abort a primary
operation that has already succeeded: a cache write for an optimization, an observability emit, a
capture step feeding later work. Here the broad `except Exception` deliberately does not re-raise,
because propagating would undo committed, correct work. This is not silencing, and it is legitimate
only when all of the following hold:

- The failure is logged.
- It is converted into an explicit, documented fallback that is at least as safe as the side effect
  never having run, never a silently narrower result. When the side effect feeds a later selection
  or dispatch, the fallback must over-execute, not under-execute.
- It is positioned so the failure cannot corrupt the primary operation's committed result (do the
  best-effort work either fully before the point of no return or fully after it, never straddling
  it).

```python
# ✅ Good - a best-effort capture that must never fail the committed operation
try:
    summary = serialize_diff(branch_diff)
    cache.set(key, summary)          # only after the operation has committed
except Exception as exc:
    log.warning("Merge diff capture failed; falling back to full regeneration", error=str(exc))
    key = None                        # explicit, safe (over-executing) fallback signal
```

The mirror case is cleanup running while another exception propagates — a reset or release in an
`except`/`finally` recovery path. Anything the cleanup raises replaces the failure being recovered
from with a less useful one, so catch what the cleanup can raise and log it with `log.exception`.
Catch `Exception` only when that set is not knowable, and say why in the comment. Cancellation still
propagates: `asyncio.CancelledError` is a `BaseException`, so state the contract in the helper's docstring as "raises nothing but cancellation", not "never raises".

## `# noqa: BLE001`

Narrowing is the default answer when ruff flags a broad `except Exception` — most call sites raise a
knowable set of types (see above). Catching everything is not the target design: the lower layers
should raise precise exceptions so callers can catch them. Until they do, the rule is suppressed only
in the cases below:

- a top-level boundary (worker loop, request handler) that must not let one failure take down the process
- a loop that turns a per-item failure into a reported result instead of aborting the whole run
- a best-effort side effect that must not fail the primary operation (see above) — after checking the
  catch is needed at all
- cleanup in a recovery path that must not mask the failure in flight (see above)

All four still log or record the failure; none discards it.

Inside a transaction, catching and returning commits the partial work: `__aexit__` rolls back only
when an exception leaves the `async with` block. Re-raise inside and convert outside, and write what
the code does rather than what it was meant to do.

```python
# ❌ Bad - the comment claims a clean failure, but the transaction commits whatever step_one wrote
async with db.start_transaction() as dbt:
    try:
        await step_one(dbt)
        await step_two(dbt)
    # Failures become MigrationResult errors so the runner reports them
    except Exception as exc:  # noqa: BLE001
        return MigrationResult(errors=[str(exc)])

# ✅ Good - the exception leaves the block, so it rolls back before being reported
try:
    async with db.start_transaction() as dbt:
        await step_one(dbt)
        await step_two(dbt)
except Exception as exc:  # noqa: BLE001
    return MigrationResult(errors=[str(exc)])
```

If a suppression exposes a pre-existing bug, file it separately; see
[Pull Requests](../git-workflow.md#pull-requests).

## Error messages state what was observed, not a guessed cause

A message that surfaces to users or logs describes the fact the code established, never a speculated
reason for it. The code knows a checksum did not match; it does not know the object was tampered with,
and the guess misleads whoever investigates (a storage-backend switch produces the same mismatch).
Give each distinct condition its own message rather than reusing a neighbouring one — "no checksum is
recorded" is a different fact from "the content does not match the recorded checksum", and a message
that names the wrong failure class hides the real one from the logs.

```python
# ❌ Bad - asserts a cause the code never established
"The artifact was modified or corrupted outside of Infrahub and is not served."
# ✅ Good - states the established fact; the reader draws conclusions
"The artifact's content does not match the checksum recorded for it and is not served."
```

## `log.exception` vs `log.error`

Inside an `except` block, default to `log.exception` so the traceback reaches whoever debugs the
failure later. Keep `log.error` only when the traceback would be actively harmful or worthless, and
say which in a comment next to the suppression:

- **Worthless** — the exception is a routine, expected condition (a client disconnecting mid-request,
  a cancellation), so the traceback shows only plumbing and adds no diagnostic value.
- **Harmful** — logging the exception object feeds machinery that reacts to its type, e.g. a
  registered exception type a log filter uses to drop or redact the record; attaching it changes
  *what* gets logged, not just how much (see `dev/knowledge/backend/webhooks.md` for a concrete
  filter that does this).

```python
# ❌ Bad - a client aborting mid-request is routine; the traceback is non-actionable noise
except ClientDisconnect as exc:
    log.exception("Exception ClientDisconnect in handler")

# ✅ Good - the worthless traceback is named, not just suppressed
except ClientDisconnect as exc:
    # A client aborting mid-request is routine; its traceback is non-actionable noise.
    log.error("Exception ClientDisconnect in handler")  # noqa: TRY400
```

Being inside an `except` block is not by itself a reason to suppress — justify each site on its own.

An outcome your own code produces and expects is not an exception. When a write can find nothing to
change (the branch was deleted during the run), return whether it changed anything and let the caller
log the outcome without a stack trace; the `except` around it then catches only real failures, and
`log.exception` stays right.

## See Also

- [Python Standards](python.md) - Typing, imports, data structures, call style
- [Async Tasks](../../knowledge/backend/async-tasks.md) - Workflow and task contracts, including best-effort follow-up work
