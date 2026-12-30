---
paths:
  - "backend/tests/unit/**/*.py"
  - "backend/tests/component/**/*.py"
  - "backend/tests/functional/**/*.py"
  - "backend/tests/integration/**/*.py"
  - "backend/tests/integration_docker/**/*.py"
  - "python_testcontainers/tests/**/*.py"

---

# Python Testing Rules

Full reference: `dev/guidelines/backend/testing.md`

## No mocking

Except as listed below, do not use `unittest.mock`, `pytest-mock`, `MagicMock`, `patch`, or `Mock`, and do not replace a production function or method with `monkeypatch.setattr`. When the behavior is what a database read returns (a page size, a limit, a filter), create the rows in a component test instead of faking the read.

Use adapter/protocol patterns instead. The message bus demonstrates this:

- Production: `backend/infrahub/services/adapters/message_bus/rabbitmq.py`
- Testing: `backend/tests/adapters/message_bus.py` (`BusRecorder` / `BusSimulator`)

Both implement `InfrahubMessageBus`. Tests inject the test adapter — no patching.

Two doubles are worth writing for an injected collaborator: a `Recording*` one that keeps the calls in order (assert the exact sequence and values, not "was called"), and — where the code claims to survive that collaborator failing — a `Failing*` one that raises, to prove the claim.

Acceptable exceptions only:

- External HTTP APIs with no test mode: use `httpx_mock` or `responses`
- Prefect's `get_run_logger`: when calling a Prefect-decorated function via `.fn` outside a flow context, patch `get_run_logger` to return a stdlib `logging.getLogger(...)` so `caplog` can capture output. See `dev/knowledge/backend/testing.md` for the full pattern.

Time-dependent logic takes its clock as a `Callable[[], float]` defaulting to `time.monotonic`, and the test passes a fake it advances; never reach for `freezegun`, which is not a project dependency. Full guidance in `dev/guidelines/backend/testing.md` §"Time: inject a clock, don't freeze one".

## Parametrized tests

Beyond two or three scenarios, use the dataclass pattern and pass each case as `pytest.param(case, id=case.name)`, never as tuples, as raw values in positional `pytest.param(...)` arguments or with hand-written ID strings, even where the neighbouring tests do. First field must be `name` — it becomes the pytest ID. Always use keyword arguments when constructing test cases.

## Exception testing

Always use the `match` parameter of `pytest.raises`:

```python
with pytest.raises(SomeError, match=r"expected message"):
    call_function()
```

Make `match` cover the whole stable message (anchor with `^...$` where practical), not a short fragment of it. A fragment passes even when the rest of the wording regresses. Match only a substring when the message has a genuinely variable part (an id, a path, a count) that you cannot pin down.

## GraphQL error assertions

Assert on the exact message with `==`, not substring checks with `in`. Vague checks hide regressions when error wording changes. This covers a query result's `errors` list too, not only raised exceptions:

```python
# ❌ passes for any error — or, when data is also empty, for none at all
assert result.errors or result.data["edges"] == []
# ✅ pins exactly what the API returned
assert [error.message for error in result.errors] == ["You do not have the permission to update this preference"]
```

The full-message-over-fragment preference applies to any exception assertion, not just GraphQL; with `pytest.raises` express it through an anchored `match` (above) rather than `==`.

## Assert exact expectations

Exact-match is not only for error messages. Assert the exact collection (full set/dict equality, not `in`/`issubset`), never mere non-emptiness (`!= frozenset()`, `len() > 0`), and a positive count where the number matters (so a run that silently measures zero fails). Never `or` two acceptable outcomes in one assertion — if you cannot say which one the system produces, you do not yet know the behavior under test. A denial test must also reload the target and assert nothing changed. Pin literal expected values — never compute the expectation with the same serializer/library the implementation calls. Full guidance in `dev/guidelines/backend/testing.md` §"Assert exact expectations".

## Don't test the framework

Skip tests that only exercise library behavior: plain `Enum` value/round-trip checks, Pydantic field constraints (`ge`, `min_length`, …), `SettingsConfigDict`/env plumbing, or "a model has field X". Rule of thumb: if the test would still pass after deleting our implementation and reinstalling the library, it belongs to the library. See `dev/guidelines/backend/testing.md` §"What not to test".

## Pick the cheapest test tier

If the logic needs only in-memory inputs (a `SchemaBranch`, a dataclass, a pure function), write a unit test without DB fixtures — don't default to a component test because a neighbor uses one. Use the database or containers only when behavior genuinely depends on them. When the changed logic seems to need the full integration fixture, first check whether it can be extracted as a pure function over directly-constructible data and unit-tested there. The converse holds for a `Query` subclass: the rows it reads back are database behavior, so it is covered at the component layer against the real database — directly or through its caller — never by a unit test that hand-builds `QueryResult` rows. Nor by a unit test that asserts on Cypher text, whether a query, a shared clause helper or the query-building code renders it: that pins the wording, not the rows. See `dev/guidelines/backend/testing.md` §"What not to test".

## Keep a component test cheap

When a test changes a stored kind and saves the schema again, pass that kind as `limit` to `load_schema_to_db`; without it, the write reads every field of every kind back, one query per field. After the first write of a schema without the core schema, call `refresh_planner_statistics`; without it, Neo4j can plan the next reads for the emptied graph and the test times out in some CI runs only. See `dev/guides/backend/choosing-tests.md` §"Keep a component test cheap".

## Check existing coverage before adding a test

Write a test for each way the change can break, not for each feature the code supports. Trace the code's callers to the test that asserts their output; a grep for the class or method name is not a coverage check, because the component suite drives most core classes through the resolver or manager that calls them. Then introduce the defect in the changed code and run those tests: if one fails and its output points to the cause, do not add a second test for that defect; otherwise add the missing case there. Test a new field through the logic that reads it, not through a generic path (core schema update, schema store and reload, SDK upsert) that has no field-specific code, unless there is reason to believe the path does not support the field. See `dev/guidelines/backend/testing.md` §"Redundant coverage".

## Wiring tests parse source, never instrument it

Never add a marker, attribute, or `type: ignore` to production code so a test can observe it. To assert wiring or a convention (the right decorator applied, with the right arguments), parse the module with `ast` + `inspect.getsource` — see `backend/tests/unit/workflows/test_flow_session_convention.py`.

## Don't leak process-global state

Every test in an xdist worker shares one interpreter. Change `logging` levels/handlers/filters, `structlog` config, module-level registries/singletons, class attributes (your own or a third-party library's), `sys.path`/`sys.modules` or env vars only through a save/restore fixture (change it, `yield`, restore it), or `monkeypatch` where it applies. Never call an application startup routine such as `infrahub.log.configure_logging` from a test — it owns the whole process and undoes nothing, so it reconfigures every later test in the worker. Install only the piece under test and remove it after the `yield`. Never call `dependency_provider.scope` around code that may raise: it skips its cleanup on an exception, so a `pytest.raises` around the call leaks the double to every later test on the worker. Use `backend/tests/helpers/dependency_override.py::override_dependency`, or `backend/tests/helpers/workflow_override.py::override_workflow` for a workflow double; both restore in a `finally`. See `dev/guidelines/backend/testing.md` §"Leave process-global state as you found it".

## One database session per concurrent path

A Neo4j session carries a single connection and cannot serve two coroutines at once, and the module-scoped `db` fixture hands the same session to every test in a module. Give each racing call its own `db.start_session()`. Sharing one wedges the connection, and every later test in the module then dies on `read() called while another coroutine is already waiting for incoming data`. Flows and GraphQL open their own session, so racing those is safe; a component a test calls directly is not. Full guidance in `dev/guidelines/backend/testing.md` §"One database session per concurrent path".

## Prefect task manager setup

Never call `setup_task_manager()` from a test or fixture; call `tests.helpers.task_manager.setup_task_manager_once()`. The raw setup re-registers every block, pool, deployment and trigger against the worker's Prefect server with no timeout, and under CI load that hangs until pytest-timeout kills the whole class. The helper runs it once per server URL, bounded, and fails fast for that server afterwards. The only test allowed to call the raw function is the one that tests the setup itself. Mechanism in `dev/knowledge/backend/testing.md` §"Prefect Testing Patterns".

## A regression guard must be shown to bite

Before trusting a test that pins a fix or an optimization, run it against the code without the change (revert it, or reintroduce the old call) and watch it fail — a guard that passes on both sides asserts nothing, and several have. State the check in the PR ("fails with X when the fix is reverted"). A `strict=True` xfail swallows every assertion in its body, so it holds only the expected failure; invariants that must hold today go in a passing test. The converse: a known gap is pinned by asserting the *intended* behavior under `@pytest.mark.xfail(strict=True, reason=<the mechanism>)` — never by a passing test that asserts the broken behavior, which reads as a contract and gives no signal when the gap closes.

## Never assert on elapsed time

No `assert elapsed_seconds < N`, and no assertion on wall-clock gaps between events: the threshold encodes the speed of the machine that wrote it, so it passes on a fast runner with the regression present and flakes on a loaded one without it. Guard a complexity fix by counting the work (calls, queries, comparisons) instead, and put the measurement in the commit message or PR rather than the suite. When the behavior really is a schedule, inject the clock. Full guidance in `dev/guidelines/backend/testing.md` §"Never assert on elapsed time".

## Test file placement

Test files mirror source structure: `infrahub/core/node.py` → `tests/unit/core/test_node.py`

A component test goes in the topic directory of its area — a node metadata query in `backend/tests/component/graphql/metadata/`, not appended to `test_graphql_query.py` — and starts a new module there when no module fits. A test appended to a large catch-all module is missed by the next coverage check.

Do not reference issue numbers, GitHub URLs, or Jira tickets in test names, docstrings, or comments.

## Schema fixtures

Search for an existing schema before defining one inline, and search by the shape the test needs (an optional cardinality-one relationship to a generic, a hierarchy), not by name. Look in `backend/tests/helpers/schema/` and in the schema fixtures of `backend/tests/conftest.py` and `backend/tests/component/conftest.py`: `generic_car_person_schema`, for example, already has `TestPerson.car`, an optional cardinality-one relationship to the generic `TestCar`. Use `deepcopy` to derive a variant rather than writing a new schema from scratch.

## Share one schema and data load across a class

When several tests or parametrized cases read the same schema and data, put them in a class and build that data once in `@pytest.fixture(scope="class")` fixtures on the `_scope_class` fixture variants (`default_branch_scope_class`, `car_person_schema_scope_class`), then vary the query per method or case. A function-scoped schema or data fixture runs again for every test and every parametrized case. A class-scoped fixture cannot request a function-scoped one, so add a `_scope_class` variant beside a schema fixture that lacks one. Methods share the data: a method that changes it must come after the methods that read the original state. Example: `backend/tests/component/graphql/metadata/test_graphql_query_metadata.py::TestMetadataFilters`; the fixture chain is in `dev/knowledge/backend/testing.md` §"Schema Fixtures".

## Generate protocols for test schemas

The typing rules in `python-typing.md` apply to tests too. When a test drives an SDK client with kind strings, node attribute access resolves to un-narrowable unions and tempts a new `type: ignore`, `cast()`, or `getattr()`. The way to avoid introducing one is to generate the protocol classes for the test schema and type the nodes against them, so the real types flow through. `tests/e2e` deliberately opts out via a ty override — do not copy that pattern into new tests.
