# Investigating test timeouts

Treat a timeout as a performance investigation as well as a correctness failure. Keep the test and
its assertions enabled, and spend time finding and reducing unnecessary work before proposing a
larger timeout. Use the [testing standards](../../guidelines/backend/testing.md) and
[infrastructure reference](../../knowledge/backend/testing.md) when changing fixtures.

## Locate the time spent

Identify whether the timeout occurred during setup, the test body, or teardown. Collect phase and
fixture durations, then trace the slow phase into database queries, service startup, polling, and
cleanup. For a stalled async test, capture suspended coroutine await chains and service diagnostics;
a thread stack showing an idle event loop does not identify the operation it awaits.

Read phase durations from the `slowest 20 durations` list at the end of the CI job log, or from
`--durations=0` in a local run. The JUnit report in `pytest-junit.xml` holds the call phase only
(`junit_duration_report = "call"`), so it leaves out fixture setup and teardown. The time between two
result lines of the same worker (`[gw0]`, `[gw1]`) in the CI log covers the previous test's teardown
and the next test's setup and call. It includes all three phases but mixes two tests, so it is neither
the total time of one test nor the time of one phase.

Compare a failing attempt with a passing attempt on the same commit. Reproduce the preceding tests,
worker count, and resource load where practical. Record differences from CI, including dependency
versions and container configuration. Separate slow progress from a blocked operation: less setup
work can reduce contention without fixing a deadlock.

Measure a component shard the way CI runs it:
`PYTEST_XDIST_WORKER_COUNT=2 uv run invoke backend.test-component --shard <shard>` runs the whole
shard with coverage on 2 xdist workers with `--dist loadscope`, as the component jobs do. Without the
variable, the task runs one worker. A change that made seven modules 19% to 32% faster in local runs
without coverage made the CI shard no faster.

When a whole job reaches its limit with every test passing, measure what the job adds to the tests.
Measuring code coverage (`--cov`) slows every test, most on Python versions before 3.14, where
coverage.py traces each executed line by default. `uv run invoke backend.test-unit --no-coverage`
runs the unit suite without that measurement.

## Reduce work without weakening coverage

Measure a baseline, identify the dominant cost, and make one targeted change. Check for repeated
schema persistence and reloads, unused fixtures, oversized datasets, repeated queries, and waits
that continue after the required state is ready. Reuse existing lightweight fixtures when they
establish the same starting state. Preserve real persistence and service interactions when the
assertions depend on them.

Keep isolation intact: sharing a mutable database across tests or workers can create new races.
Retain every distinct assertion and failure mode. Do not skip, quarantine, mark as expected failure,
or deselect the test to make the suite pass. Do not add blind retries or sleeps. Increase a deadline
only when measurements establish that the necessary work legitimately exceeds it after optimization.
When you change `timeout` or `session_timeout` in `pyproject.toml`, or the `timeout-minutes` of a
backend test job in `.github/workflows/ci.yml`, announce the change to the Infrahub Enterprise
maintainers so they make the same change.

## Keep query plans and refresh them when the graph grows

Keep the cached query plans for the whole test session, and refresh the planner statistics after each
write that makes the graph much larger. Do both, because Neo4j chooses a plan for the size that the
graph has when it plans the query:

- **Planning too often**: tests empty and fill the graph many times a minute, so with its default
  settings Neo4j spends more time on planning the same queries again than on running them. Dropping
  the plans at the start of each module or after each small write has the same effect.
- **Keeping plans without a refresh**: a plan made for a nearly empty graph also runs the later reads of
  the full core schema. Such a read can scan a whole relationship index once per row, take several
  times longer, and reach the test timeout.

`neo4j_query_planning_settings` in `backend/tests/conftest.py` keeps the plans, and
`refresh_planner_statistics` in `backend/tests/helpers/planner_statistics.py` resamples the indexes and
drops every cached plan:

- A full write of the core schema through `load_schema_to_db`, outside a transaction, refreshes the
  statistics by itself. A write with `limit` or with a schema diff does not.
- Call `refresh_planner_statistics` before the first read when a test or a fixture fills a large graph
  in another way. When it writes the graph in a transaction, call it after the commit, because the
  statistics leave out uncommitted changes. Do not call it after a small write.
- Do not set the interpreted operator engine of Neo4j to save compilation time: a query can then return
  a different result.

When a test that reads the full core schema times out in some CI runs and passes in others, look for a
write that fills the graph without a refresh. Which plan the test gets depends on the tests that ran
before it on the same worker, so a local run of one module rarely shows the problem. For the same
reason, measure a change to how plans are cached on every shard in CI, at least twice.

## Verify the result

Compare setup, body, teardown, and total duration under matching conditions. Report measurements in
the pull request; do not add assertions on host execution speed to the test suite. Where appropriate,
verify that a deliberately broken implementation still fails the optimized test.

Run the whole shard, because a change to a shared fixture or to the test database can slow
directories it was not aimed at. Repeat each measurement before you rely on it: identical local runs
differed by 18%, and the same directory by up to 20% between two CI runs of unchanged code. Compare a
shard with runs of other pull requests on the same base commit. To tell a slower runner from a slower
test, compare the directories that do not use the changed fixture or helper; when the change reaches
every directory, as a change to the test database does, repeat this pull request's run instead.

Run the affected tests repeatedly with assertions enabled and include the preceding tests when
investigating order dependence. Report executed passes, failures, and skips separately. State whether
the original timeout reproduced locally, what work was removed, and what remains unexplained.
A faster local pass is evidence of an optimization, not proof that a CI-only stall is fixed.

If the cause remains unknown, keep the test and its assertions enabled and submit diagnostics or
investigation findings that will identify the blocked operation on its next failure.
