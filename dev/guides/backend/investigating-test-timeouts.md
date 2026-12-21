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

Read phase durations from `--durations=0` or from the times of the result lines in the CI job log.
The JUnit report in `pytest-junit.xml` holds the call phase only (`junit_duration_report = "call"`),
so it leaves out the setup of class-scoped fixtures, where most test data is built.

Compare a failing attempt with a passing attempt on the same commit. Reproduce the preceding tests,
worker count, and resource load where practical. Record differences from CI, including dependency
versions and container configuration. Separate slow progress from a blocked operation: less setup
work can reduce contention without fixing a deadlock.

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

Leave the query plan caching of the test Neo4j container as it is. Keeping cached plans for the
session (`dbms.cypher.min_replan_interval`) made tests that fill a large graph about four times
slower, because Neo4j kept plans made for a smaller graph. Dropping every cached plan in each test
class (`db.prepareForReplanning`) makes every query in the class plan again, and a change that relied
on it saved no measurable time in CI.

Keep isolation intact: sharing a mutable database across tests or workers can create new races.
Retain every distinct assertion and failure mode. Do not skip, quarantine, mark as expected failure,
or deselect the test to make the suite pass. Do not add blind retries or sleeps. Increase a deadline
only when measurements establish that the necessary work legitimately exceeds it after optimization.

## Verify the result

Compare setup, body, teardown, and total duration under matching conditions. Report measurements in
the pull request; do not add assertions on host execution speed to the test suite. Where appropriate,
verify that a deliberately broken implementation still fails the optimized test.

Measure under the conditions of CI: the component shards run with `--cov=infrahub` on 2 xdist
workers with `--dist loadscope`, and each shard holds several directories. A change that cut the
local run time of a few modules by 19% to 32%, measured without coverage, saved nothing in the CI
shard. Run the whole shard, because a change to a shared fixture or to the test database reaches
every directory.

Repeat each measurement before you rely on it: identical local runs differed by 17%, and the CI
runners of two runs by up to 28%. Compare a shard with runs of other pull requests on the same base
commit, and use the directories that the change does not touch to tell a slower runner from a slower
test.

Run the affected tests repeatedly with assertions enabled and include the preceding tests when
investigating order dependence. Report executed passes, failures, and skips separately. State whether
the original timeout reproduced locally, what work was removed, and what remains unexplained.
A faster local pass is evidence of an optimization, not proof that a CI-only stall is fixed.

If the cause remains unknown, keep the test and its assertions enabled and submit diagnostics or
investigation findings that will identify the blocked operation on its next failure.
