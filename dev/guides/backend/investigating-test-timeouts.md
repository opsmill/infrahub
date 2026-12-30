# Investigating slow tests and test timeouts

Use this guide when a test is slow, when a test reaches its timeout, and when you measure whether a change
makes the tests faster.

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

### Time each fixture and count its queries

To see which fixture is slow and which queries repeat, save this pytest plugin outside the repository. The time
of a fixture leaves out the fixtures that it requests as parameters. The query totals cover the whole session, so
run one test at a time:

```python
# fixture_times.py
import time
from collections import Counter

import pytest

from infrahub.database.metrics import QUERY_EXECUTION_METRICS

SECONDS: Counter[str] = Counter()


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef, request):
    start = time.perf_counter()
    try:
        return (yield)
    finally:
        SECONDS[f"{fixturedef.scope} {fixturedef.argname}"] += time.perf_counter() - start


def pytest_sessionfinish():
    for name, seconds in SECONDS.most_common(20):
        print(f"{seconds:7.1f}s {name}")
    samples = [sample for metric in QUERY_EXECUTION_METRICS.collect() for sample in metric.samples]
    for suffix in ("_sum", "_count"):
        totals: Counter[str] = Counter()
        for sample in samples:
            if sample.name.endswith(suffix):
                totals[sample.labels["query"]] += sample.value
        print(f"queries{suffix}:", *(f"{name}={value:.1f}" for name, value in totals.most_common(10)))
```

```bash
PYTHONPATH=<directory of the plugin> uv run pytest -n 0 -s -p fixture_times --durations=0 <test path>
```

Then find out what kind of cost it is:

- **Paid once per worker or by every class**: the first classes of a worker also pay for the containers, the
  core schema in memory and the task manager registration. Run two classes in one process and read the
  second one.
- **A slow query or a slow preparation of the query**: run the same query twice in the test. When only the
  first run is slow, Neo4j spends the time on planning and compiling the query, not on reading data. Less
  test data does not help then. A deployment also prepares each new query text, so report it as a product
  problem.
- **A query that repeats thousands of times**: look for a loop that writes a whole schema again. Each repeat is
  fast, so the query stands out by its count, not by its longest run.

### Compare the durations of many runs

When a test passes in most runs, list its durations in the last runs of `develop` before you study one log. A
phase is in the log only when it is one of the 20 slowest phases of its job:

```bash
JOB=<part of the job name> TEST=<test name>
gh run list --workflow ci.yml --branch develop --limit 20 --json databaseId -q '.[].databaseId' |
  while read -r run; do
    gh api --paginate "repos/opsmill/infrahub/actions/runs/$run/jobs?per_page=100" \
      -q ".jobs[] | select(.conclusion != null and (.name | contains(\"$JOB\"))) | .id"
  done |
  while read -r job; do
    gh api --allow-escape-sequences "repos/opsmill/infrahub/actions/jobs/$job/logs" |
      grep -oE "[0-9.]+s (setup|call) .*$TEST.*" | sed "s/^/$job /"
  done
```

- **Durations spread evenly**: the speed or the load of the runner explains them. Reduce the work of the test.
- **Two distinct speeds**: most runs are close together, a few are several times slower, and nothing is in
  between. When the other tests of a slow job take their usual time, a slow query plan is the likely cause. The CI
  log holds no query plans, so continue with
  [Reproduce a plan for the emptied graph](#reproduce-a-plan-for-the-emptied-graph).

### Compare attempts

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
  statistics by itself. A write of a schema without the core schema, a write with `limit` and a write with a
  schema diff do not.
- Call `refresh_planner_statistics` before the first read when a test or a fixture fills the graph in
  another way: with a large dataset, or with the internal schema without the core schema. When it
  writes the graph in a transaction, call it after the commit, because the statistics leave out
  uncommitted changes. Do not call it after a write of a few kinds or nodes.
- Do not set the interpreted operator engine of Neo4j to save compilation time: a query can then return
  a different result.

When a test times out in some CI runs and passes in others, look for a write that fills the graph
without a refresh. Which plan the test gets depends on the tests that ran before it on the same worker, and
on when Neo4j last sampled the indexes in the background, so a local run rarely shows the problem. For the
same reason, measure a change to how plans are cached on every shard in CI, at least twice.

### Reproduce a plan for the emptied graph

This pytest plugin stops the background sampling and refreshes the statistics while the graph is empty, so
every run gets the plans that only some CI runs get. Save it outside the repository:

```python
# stale_statistics.py
import pytest

from tests.helpers.planner_statistics import refresh_planner_statistics


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef, request):
    result = yield
    if fixturedef.argname == "neo4j_query_planning_settings":
        result["NEO4J_db_index__sampling_background__enabled"] = "false"
    return result


@pytest.fixture(autouse=True)
async def statistics_of_the_empty_graph(db, default_branch):
    await refresh_planner_statistics(db=db)
```

```bash
PYTHONPATH=<directory of the plugin> uv run pytest -n 0 -p stale_statistics --durations=0 <test path> --neo4j
```

Run the test with and without the plugin, one run at a time. For a test on class-scoped fixtures, give the
plugin's fixture `scope="class"` and request `db` and `default_branch_scope_class`.

- **Several times slower with the plugin**: the test depends on a refresh that it does not make. Fix it as
  described below.
- **The same speed**: the statistics of the emptied graph are not the cause. Return to
  [Locate the time spent](#locate-the-time-spent).

### Fix a test that gets a plan for the emptied graph

1. Call `refresh_planner_statistics` right after the first write that fills the graph.
2. Remove the repeats of the slow query. A test that writes a whole schema again after a change of one kind
   passes that kind as `limit`, as described in
   [Keep a component test cheap](choosing-tests.md#keep-a-component-test-cheap).
3. Run the test again with the plugin. It now takes about as long as without the plugin.
4. Disable each step of the tested code in turn, and check that the test fails for the same steps as before.

## Avoid wrong conclusions about a saving

- **Compare on one machine.** CI runners differ by more than most changes save. Run both versions in the same
  job, then in the opposite order in a second job, because the second run on a machine is often the faster one.
  Without such a job, compare several runs of each version.
- **Compare the same tests.** Add up only the tests that both versions ran and passed.
- **Measure on top of the changes in review.** Two changes that remove the same work do not add up. A change
  that keeps the stored schema saves less after another change stops writing it.
- **Count before you forecast.** Multiply the time saved per occurrence by the number of occurrences in a CI
  run. A write that becomes three times faster saves little when few tests do that write.
- **Name the unit.** A component job runs two workers, so two minutes of test time are about one minute of
  runner time. The wait for CI is a third figure: it depends on the longest job and on the queue for a runner.
  To see the queue, compare `created_at` with `started_at` of each job in
  `gh api --paginate 'repos/opsmill/infrahub/actions/runs/<run>/jobs?per_page=100'`. Without the page options,
  the list leaves out jobs. More jobs make the queue longer when all runners are busy.
- **Rule out the machine.** Before you attribute a failure to the change, look for the same failure on the base
  branch and compare the runner names of the failed and passed jobs. File order, for example, differs between
  runners. Do not rely on a local run while the host is overloaded: refused connections and timeouts then come
  from the host.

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
