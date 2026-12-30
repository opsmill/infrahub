# Choosing tests

Use this guide when adding a test or reviewing overlapping coverage. The
[testing standards](../../guidelines/backend/testing.md) define the rules; the
[infrastructure reference](../../knowledge/backend/testing.md) describes the available fixtures.

## State the behavior

Write down the input or starting state, the operation, and its observable result. Name a plausible
regression that would make the assertion fail. For example: a cleanup deletes expired finished runs
and leaves unfinished runs in storage. A test that only checks that the cleanup returns successfully
does not establish either result.

Find the existing tests through the code's callers. A query may be covered by a resolver test that
never mentions its class. Read the assertions and fixtures before deciding that coverage is missing.

## Choose unit or component coverage

Ask whether the result depends on the real collaborator's behavior.

| What must be verified? | Where to test it | What the assertion observes |
|------------------------|------------------|-----------------------------|
| Parsing, validation, arithmetic, or a decision over supplied values | Unit | A concrete output or error for those inputs |
| A retry policy responding to HTTP errors | Unit, using a scripted transport and injected clock | Requests, retry boundaries, progress, and final outcome |
| A query selecting and deleting eligible rows | Component, using the real database | Stored rows before and after the operation, including rows that must remain |
| A route connecting validation, job execution, and persistence | Component | The response and the resulting persisted state |
| PostgreSQL locks, transaction rollback, or table rewrites | Component with PostgreSQL, or the existing Docker integration suite when the service boundary matters | The database's actual behavior |
| A command reaching a deployed worker and reporting its result | Integration Docker | The command's result and the effect in the running service |

When a route delegates to a class that decides between several outcomes, test each outcome on that
class, and keep one component test per route for what only the route can break:

```python
# ❌ Component tests start the application to check decisions made in memory
test_download_refuses_a_modified_file, test_download_serves_a_modified_file_with_the_check_off,
test_download_serves_a_file_without_checksum, test_download_refuses_an_unknown_checksum_format

# ✅ Unit: one parametrized test of the reader, with a case for each of the four outcomes
# ✅ Component: one test per route, which checks that the refusal reaches the client as a 409
```

A constructor that requires a database does not make this a component test: pass an `InfrahubDatabase`
whose driver never connects, as `backend/tests/unit/services/test_component.py` does.

An in-process HTTP client or several cooperating Python objects do not require a component test by
themselves. A test that reads or writes a real database belongs at component level or above, even if
the database runs locally without a network connection.
An adapter can prove how the caller reacts to a failure; it cannot prove that a database issues that
failure, commits a transaction, or enforces a lock correctly.

For a database query, execute the query and assert its returned data at the component layer. A unit
test that assigns fabricated driver rows and checks a trivial accessor cannot detect a broken query.
If the returned rows undergo an independently complex transformation, cover that transformation's
cases in unit tests and keep the component assertion on real query output.

When testing a decision rule, remove unrelated setup. For a retry policy, supply failure and success
responses in a unit test and check the decisions, e.g., retry after a temporary failure, stop at the
retry limit, and return immediately after success. No database setup is needed. Test the server's
database changes separately against real storage. Keep a representative integration test that verifies
the client and server work together.

## Check that a new test adds coverage

A test that fails on a defect can still be redundant, because an existing test may fail on the same
defect. Run the existing tests against the defect before you add one:

1. List the ways the change can break, one line each. Leave out results the change cannot affect.
2. For each one, introduce the defect in the changed code and run the existing tests that reach it.
   Integration Docker tests run a prebuilt image, so they detect the defect only after you rebuild
   that image with it.
3. If an existing test fails and its output points to the cause, do not add a test. Otherwise extend
   an existing test or write a new one, and confirm that it fails on the defect.
4. Restore the code.

For example, a change that caches query results can return an outdated value, or return the value of
one branch on another branch. Each of these failures needs a test. A request that is refused for
missing permissions does not, when the permission check runs before the cache is read.

## Review overlapping tests

Compare the scenario, production path, collaborators, and assertions of each candidate. Use this
question: **Which plausible failure would this test detect that the retained tests would miss?**
Also consider whether a focused test isolates a complex failure that a broader test would obscure.
Do not use a test count or line-coverage percentage as the answer.

| Candidate pair | Decision |
|----------------|----------|
| Same setup and call, with one test's assertions fully covered by the other | Remove the duplicate if it adds no useful focused diagnosis |
| Same assertion structure, different boundary or error category | Retain the distinct cases; parameterize unit tests and [check setup cost](#account-for-setup-cost) at higher tiers |
| Unit policy matrix plus one route exercising the real policy and database | Keep both: one checks decisions, the other checks integration |
| Full policy matrix repeated through the client, command, route, and deployed stack | Keep each matrix at its owning layer; retain representative wiring and layer-specific failures above it |
| Unit accessor over fabricated query rows plus component test of the same returned field | Keep the real query assertion |
| Client retry test plus CLI output/exit-code test | Keep both when the CLI adds assertions on presentation or exit behavior |

For example, connection loss and HTTP 502, 503, and 504 can share one recovery test body. They remain
distinct cases because changing the error classification can affect one without the others. A CLI
test for each of those errors is unnecessary when they all become the same wait reason and the CLI
only renders that reason. Retain a representative rendering test and the client classification cases.

Avoid a Cartesian product of options unless their interaction can change the result. Keep boundary
values and cases that take different decisions; remove additional examples of the same equivalence
class when they add no new assertion.

### Account for setup cost

Use parameterized unit tests for distinct inputs that share setup and assertions. For component tests,
measure setup, execution, teardown, and total suite time before and after adding cases. Compare runs
under the same conditions; acceptable cost depends on the suite.

Each parameterized case reruns function-scoped fixtures. Class-, module-, and session-scoped fixtures
can be reused within their scope, so a new case does not necessarily restart a container. When cases
leave shared data unchanged,
[share one schema and data load across a class](../../guidelines/backend/testing.md#share-one-schema-and-data-load-across-a-class).

Avoid parameterizing functional and integration tests by default. Keep the input matrix at the
smallest tier that proves it, and retain representative integration paths and distinct failures that
only the higher tier can detect. If repeated setup still dominates, consider combining checks in one
test, accounting for the loss of separate results: the first failing assertion prevents later checks
from running.

## Keep a component test cheap

Most component tests take well under a second. The few that build a full scenario for one check take most of
the time of the suite, so apply these rules when you add one:

- **Save only the kinds that the test reads or changes.** `save_schema` in `backend/tests/helpers/schema/` saves
  the kinds of the schema you pass. `load_schema` with `update_db=True` and no `limit` saves every kind registered
  on the branch, usually the core schema too, with a query for each kind, attribute and relationship. When a test
  changes a stored kind and saves it with `load_schema_to_db`, pass that kind as `limit`. Without it, the write
  reads every field of every kind back from the database, one query per field.
- **Refresh the statistics after the first write of a schema without the core schema.** Only a full write of the
  core schema refreshes them by itself. When a test writes the internal schema, alone or with a few test kinds,
  call `refresh_planner_statistics` right after that write. Without it, Neo4j can plan the next reads for the
  emptied graph, and the test is then several times slower in some CI runs only. See
  [Keep query plans and refresh them when the graph grows](investigating-test-timeouts.md#keep-query-plans-and-refresh-them-when-the-graph-grows).
- **Start the application only for a test that uses it.** `TestInfrahubApp` starts it for every class that
  inherits from it, even when no test requests the client, the service or an account.
- **Merge a branch only to test the merge.** Each case creates a branch, calculates a diff and merges it. Cover
  the combinations of a decision, such as which value wins a conflict, in unit tests, and keep one merge for
  each outcome that needs the database.
- **Do not wait for a state that the test controls.** The wait lasts as long as the real limit:
  - Request `memory_cache` when the code uses the cache. A component test whose setup or body uses Redis without
      requesting `redis` fails. The teardown is not checked: a cache command there is retried until it gives up.
  - Replace a lock that another worker holds with a double that refuses at once. Keep one test for the real
      limit.
  - Call `service.component.refresh_heartbeat()` before a flow that looks for active workers.
- **Measure what you add.** Run the new tests with `--durations=0`. When a test over a few nodes takes seconds,
  [find the slow step](investigating-test-timeouts.md#time-each-fixture-and-count-its-queries) before you add more cases.

```python
# ❌ Bad - also saves the core schema registered on the branch
await load_schema(db=db, schema=SchemaRoot(nodes=[TICKET]), update_db=True)

# ✅ Good - saves TICKET only
await save_schema(db=db, schema=SchemaRoot(nodes=[TICKET]))

# ❌ Bad - writes every kind of the branch again after a change of one kind
await registry.schema.load_schema_to_db(db=db, branch=branch, schema=schema_branch)

# ✅ Good - writes the changed kind only
await registry.schema.load_schema_to_db(db=db, branch=branch, schema=schema_branch, limit=[TICKET.kind])
```

## Check what the doubles prove

Inject adapters at existing boundaries. Do not patch out the behavior being tested or add production
hooks solely to observe it. Recording and failing adapters are useful for caller decisions, while
real component tests verify the adapter's infrastructure behavior.

A scripted transport that returns the next response regardless of the request can accept an
incorrect URL or method. When the protocol matters, assert the complete request sequence and payloads,
not only the request count. Use an injected clock for retry deadlines so tests do not wait in real time.

Keep expected values independent of the implementation. A test that computes its expected output
using the same serializer or formula can pass with the same defect on both sides of the comparison.
See [Assert exact expectations](../../guidelines/backend/testing.md#assert-exact-expectations).

Check that the assertion can fail. Python reads a condition at the end of an `assert` as part of the whole
expression, so the first example below passes for every status code when `allowed` is false:

```python
# ❌ Bad - asserts `401`, which is always true, when `allowed` is false
assert response.status_code == 200 if allowed else 401

# ✅ Good
expected_status = 200 if allowed else 401
assert response.status_code == expected_status
```

Take a file or a row by name, or sort first. "The first one" depends on the file system or on the query plan,
so the test passes on one machine and fails on another.

## Running integration_docker tests locally

Repo-based `tests/integration_docker/` tests build throwaway git repositories with dulwich, which honors your global `commit.gpgsign` setting. If you sign commits and the `gpg` Python bindings (gpgme) are not installed — common on macOS — repository setup fails with a misleading `ModuleNotFoundError: No module named 'gpg'`. That takes down every repo-based test plus any test that depends on the repo, showing up as cascading, confusing assertion failures.

These tests never need signed commits. Disable signing for the run by pointing git's config at `/dev/null`:

```bash
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null uv run pytest backend/tests/integration_docker/<file>
```

With an empty config `commit.gpgsign` defaults to off, and dulwich falls back to your OS username/host for the commit author, so no `[user]` block is needed. CI does not sign commits, so this only affects local runs.

## Verify the cleanup

Before deleting a test, identify the retained test and the assertion that replaces it. When moving
one to unit, confirm its fixtures no longer start a service, migrate a database, or open a connection.
Imports and constructing a lazy collaborator alone do not prove infrastructure behavior.

Run the affected unit and component modules. Confirm that the retained assertion fails when you
[introduce the defect](#check-that-a-new-test-adds-coverage) that the deleted test detected. Record
that evidence and the retained coverage in the PR description.
