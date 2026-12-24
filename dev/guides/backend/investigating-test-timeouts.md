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
`--durations=0` in a local run. The JUnit report in `pytest-junit.xml` holds one total per test
(`junit_duration_report = "total"`), which includes fixture setup and teardown. The setup of a fixture
shared by a class or a module counts on the first test that requests it.

Compare a failing attempt with a passing attempt on the same commit. Reproduce the preceding tests,
worker count, and resource load where practical. Record differences from CI, including dependency
versions and container configuration. Separate slow progress from a blocked operation: less setup
work can reduce contention without fixing a deadlock.

Measure a component job the way CI runs it:
`PYTEST_XDIST_WORKER_COUNT=2 uv run invoke backend.test-component --splits <jobs> --group <number>`
runs one group with coverage on 2 xdist workers with `--dist loadscope`, as the component jobs do.
Without the variable, the task runs one worker. Pass the `.test_durations` artifact of the CI run, so
that the group holds the same tests (see
[How CI splits a suite](../../knowledge/backend/testing.md#how-ci-splits-a-suite)). A change that made
seven modules 19% to 32% faster in local runs without coverage made the CI job no faster.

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

Keep the query plan settings of the test Neo4j container, and keep `refresh_planner_statistics` after a
test fills a large graph, so that the next queries are planned for that graph. Measure any change to
how plans are cached on every group in CI. Keeping cached plans for longer
(`dbms.cypher.min_replan_interval`) made tests that fill a large graph about four times slower in CI,
most likely because Neo4j reused plans made for a smaller graph. Dropping every cached plan in each
test class (`db.prepareForReplanning`) makes every query of the class plan again, and a change that
did so saved no measurable time in CI.

Keep isolation intact: sharing a mutable database across tests or workers can create new races.
Retain every distinct assertion and failure mode. Do not skip, quarantine, mark as expected failure,
or deselect the test to make the suite pass. Do not add blind retries or sleeps. Increase a deadline
only when measurements establish that the necessary work legitimately exceeds it after optimization.
When you change `timeout` or `session_timeout` in `pyproject.toml`, or the `timeout-minutes` of a
backend test job in `.github/workflows/ci.yml`, announce the change to the Infrahub Enterprise
maintainers so they make the same change.

## Verify the result

Compare setup, body, teardown, and total duration under matching conditions. Report measurements in
the pull request; do not add assertions on host execution speed to the test suite. Where appropriate,
verify that a deliberately broken implementation still fails the optimized test.

Run the whole group, because a change to a shared fixture or to the test database can slow
directories it was not aimed at. Repeat each measurement before you rely on it: identical local runs
differed by 18%, and the same directory by up to 20% between two CI runs of unchanged code. The groups
are computed on each CI run, so the group with the same number can hold different tests in two runs:
compare durations per test or per directory, or reuse one `.test_durations` file. To tell a slower
runner from a slower test, compare the directories that do not use the changed fixture or helper; when
the change reaches every directory, as a change to the test database does, repeat this pull request's
run instead.

Run the affected tests repeatedly with assertions enabled and include the preceding tests when
investigating order dependence. Report executed passes, failures, and skips separately. State whether
the original timeout reproduced locally, what work was removed, and what remains unexplained.
A faster local pass is evidence of an optimization, not proof that a CI-only stall is fixed.

If the cause remains unknown, keep the test and its assertions enabled and submit diagnostics or
investigation findings that will identify the blocked operation on its next failure.
