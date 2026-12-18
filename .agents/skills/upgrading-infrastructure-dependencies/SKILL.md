---
name: upgrading-infrastructure-dependencies
description: >-
  Upgrades Neo4j, Prefect, Valkey (the Redis-compatible cache), RabbitMQ or PostgreSQL across
  opsmill/infrahub, opsmill/infrahub-private and opsmill/infrahub-helm, including the tests that CI
  does not run. TRIGGER when: the user wants to upgrade or bump one of these services, the prefect package, or
  the Neo4j image or Helm chart, or to check or finish such an upgrade. DO NOT TRIGGER when:
  bumping an ordinary Python or JavaScript package that is not one of these services; analyzing
  what a dependency-bump pull request breaks → analyzing-dependency-bumps.
argument-hint: <service and target version, for example "neo4j 2026.09.0">
compatibility: Requires push access to opsmill/infrahub, opsmill/infrahub-private and opsmill/infrahub-helm, GitHub access to open pull requests, and network access to the release notes and Docker Hub.
metadata:
  version: 0.1.0
  author: OpsMill
---

# Upgrading infrastructure dependencies

One upgrade of these services can need a pull request in three repositories:

- `opsmill/infrahub` (this repository): the Docker Compose stack, the test containers, the tests,
  the docs and the Python packages.
- `opsmill/infrahub-private`: Infrahub Enterprise. It pins some of the same images, and its tests
  must pass with the new version too.
- `opsmill/infrahub-helm`: the Helm charts.

Read the `AGENTS.md` of each repository before you change it. The
[service notes](#service-notes) at the end say what is specific to each service.

## 1. Agree on the scope and the release

Ask the user which services to upgrade and to which version. Never default to all of them.

Then find the Infrahub release that the upgrade ships in, and confirm it with the user. It is the
release that `develop` holds: the minor release after the latest release tag
(`git ls-remote --tags origin 'infrahub-v*'`), or the one after that when a `release-x.y` branch
already holds that next minor release. For example, with `infrahub-v1.11.9` as the latest tag and
a `release-1.12` branch, the upgrade ships in 1.13.0. Infrahub Enterprise uses the same numbers.

## 2. Check what the new version changes

Read the release notes of every version between the current one and the target, not only the
target: breaking changes often sit in the versions in between. For each change that can reach
Infrahub, find the code or setting it touches and decide how to check it. Show the user a short
report (the breaking changes, the deprecated features that Infrahub uses, the code or setting
changes needed, whether the client library supports the new version, and the risk). Wait for their
go before you change anything.

## 3. Branch from the right base

- `opsmill/infrahub` and `opsmill/infrahub-private`: branch from `develop`. Neo4j and Prefect
  upgrades ship in a feature release and never in a patch release, also for a patch version of
  either, because CI does not run the tests they need and Prefect patch releases can contain
  breaking changes.
- `opsmill/infrahub-helm`: branch from `stable`, its only main branch.

## 4. Change this repository

Search for the old version and change every pin that the search finds, except:

- the files that record past changes;
- `.github/workflows/version-upgrade.yml`, whose images are the versions that the upgrade test
  starts from;
- the high-availability example, `development/deploy.tf` and the
  [high-availability guide](../../../docs/docs/deploy-manage/install-configure/production-deployment/high-availability.mdx).
  Each pins a whole stack: the Infrahub image, the Infrahub Enterprise chart and the charts of the
  services. No release step moves its Infrahub version, so a new service version there runs with
  an Infrahub release that does not ship it. After the release that ships the upgrade, move the
  whole example to that release in one pull request.

```bash
git grep -nF '<old tag>' -- ':!CHANGELOG.md' ':!changelog' ':!docs/docs/release-notes' \
  ':!dev/specs' ':!docs/archive' ':!.github/workflows/version-upgrade.yml' \
  ':!development/deploy.tf' \
  ':!docs/docs/deploy-manage/install-configure/production-deployment/high-availability.mdx'
```

The service notes give a better search for Neo4j and Prefect. Add a changelog fragment of type
`changed` with the `creating-changelog-entries` skill, and run the checks that `AGENTS.md` lists
before you push.

## 5. Open the Infrahub pull request

Open it as a draft against `develop` with the `pr` skill, with the title
`chore(deps): upgrade <service> from <old version> to <new version>`. In the description, write
the release it ships in, each change in the release notes that can reach Infrahub and how you
checked it, what you did not test, the pull requests in the other repositories, and the test
results of steps 6 and 7 as they come in.

## 6. Change the other two repositories

Search there for the old version too. In `opsmill/infrahub-private`, add `':!community'` to the
search so that it skips the submodule. The [service notes](#service-notes) list the files that a
Neo4j upgrade changes there. Show the user the changes, and open the pull requests only after they
agree, as drafts that link the Infrahub pull request and name the release the upgrade ships in.

- `opsmill/infrahub-private`: its tests must pass with the new version before the Infrahub pull
  request merges.
  - Point `community` at the upgrade branch in the draft pull request, so that its CI runs the
    enterprise tests with the new version. Also run the smoke tests of
    `dev/guides/testing-service-upgrades.md` there, and post the results on the Infrahub pull
    request.
  - Run the checks of its `AGENTS.md` locally: a pull request that only moves `community` does not
    start the lint jobs of its CI. When `community` moves to a commit with changed settings,
    `release.validate-dockercomposeenv` fails: run `uv run invoke release.gen-config-env -u`.
  - `develop` there also moves `community` while the pull request is open, so a merge of `develop`
    can conflict on `community`. Keep the commit of the upgrade branch when it already contains the
    commit of `develop`. Otherwise, update the upgrade branch in `opsmill/infrahub` first.

    ```bash
    git -C community merge-base --is-ancestor <commit of develop> <commit of the upgrade branch>
    ```

  - The pull request merges after the Infrahub pull request, once `develop` there holds the release
    the upgrade ships in. Before the merge, set `community` back to the commit of `develop`.
- `opsmill/infrahub-helm`: only when the charts change. Every final Infrahub and Infrahub
  Enterprise release publishes its chart from `stable`, and so does a chart release cut by hand
  there. So the pull request merges while the Infrahub release it ships in is cut, before it is
  published: merged earlier, it ships with a release that was not tested with it. Keep it a draft
  until then, also after its review, because GitHub does not merge a draft; `/cut-release` marks it
  ready and merges it. Leave `version`, `appVersion` and `prefectTag` alone: the release process
  sets them on `stable` just before the merge.

If the Infrahub pull request moves to a later release, change the release named in these
descriptions.

## 7. Run the tests that CI does not run

The CI of each pull request tests the new version in its own repository. The CI of the Infrahub
pull request also runs the version upgrade test: it starts Infrahub and Neo4j at the older versions
that `.github/workflows/version-upgrade.yml` sets, then upgrades them to the upgrade branch. A
Neo4j or Prefect upgrade also needs the runs below. Run them, or ask a maintainer to.

Run them on images built from the upgrade branch. With the user's agreement, add the `cd/preview`
label to the Infrahub pull request for `opsmill/infrahub`, and to the draft pull request in
`opsmill/infrahub-private` for `opsmill/infrahub-enterprise`. Each push then publishes the image
with the tag `dev-` followed by the first 7 characters of the commit. For an image without the
upgrade, run the "Publish development docker image" workflow of the same repository with a commit
that does not have it.

Start the runs on the self-hosted runners after the CI of the pull requests has finished. They
share those runners, and a CI job on a host that also generates a dataset can run past its time
limit. When the pull request moves to a later version, run the checks of the service notes and
these runs again, or write in the description which runs used the earlier version: a patch
release can bring a problem that the earlier runs could not show.

- Performance: run the `Test dataset` workflow of `opsmill/infrahub-private-tests` (its
  `run-test-dataset` skill) with the new version and with the current one, on the same backup, and
  compare the failures and the durations. Its `infrahub_ref` input builds the image from the
  upgrade branch. For Neo4j, also set the `neo4j_image` input in both runs: the workflow takes
  Neo4j from the version of `infrahub-testcontainers` that the repository pins, not from the
  image. Check in the log of each run that it used the version you meant.
- Dataset generation: run the `Generate dataset` workflow of `opsmill/infrahub-private-tests` (its
  `run-create-dataset` skill) on the `large` profile with the new version and with the current one,
  without uploading the backup. Generating a dataset runs many flow runs on the task workers.
  - First compare the wall time of the "Create dataset backup" step.
  - Then compare the CPU and the memory of each container over the run, the task workers first:
    - the CPU-seconds and the average number of cores;
    - the average and the peak memory;
    - the memory at the start and at the end of the run, which shows memory that keeps growing.

    Read them in the internal Grafana of OpsMill through its Grafana MCP server, on the "Compose
    project container CPU and memory" dashboard. Select each run by its Docker Compose project,
    whose name starts with `infrahub-test-`, and by the time of its "Create dataset backup" step.
    The wall time can stay the same while the task workers use more CPU and memory to do the same
    work, so a wall time without a regression does not end the check.
  - Start the two runs of this comparison, and of the `Test dataset` one, at the same time. Runs
    of the same version differ by up to about a tenth between hosts and times, and by more on a
    host that also runs CI jobs. So only a larger difference between two runs started together
    points at the upgrade.
  - Pass full commit SHAs, so that a later push does not change what the runs build. This applies
    to `opsmill/infrahub-private` too, whose `infrahub_enterprise_ref` defaults to `stable`:
    - `Test dataset`: `infrahub_commit` and `infrahub_enterprise_commit`;
    - `Generate dataset`: `infrahub_ref` and `infrahub_enterprise_ref`.
- Charts: run the end-to-end tests of `opsmill/infrahub-helm` on the images built from the
  upgrade, `uv run pytest -v -m infrahub tests/e2e` and then `-m enterprise`, as its `AGENTS.md`
  describes. Like its CI, these tests install the image that the chart sets by default, and they
  have no input for another image. Pass the images through a local pytest plugin (`-p`) that wraps
  `helm_install` of `tests/e2e/conftest.py`:
  - It imports each image into the vcluster with `import_image_into_vcluster`.
  - It adds a values file that sets the Infrahub image (`global.infrahubRepository` and
    `global.infrahubTag`) and the Prefect server image
    (`prefect-server.global.prefect.image.repository` and `prefectTag`). For the
    `infrahub-enterprise` chart, these keys go under `infrahub:`.
  - It prints the image of each pod after the install, which shows that the run tested the
    upgrade.
- High availability on Kubernetes: run the `Enterprise Neo4j HA E2E` workflow
  (`.github/workflows/ha-e2e.yml`) of `opsmill/infrahub-helm` by hand on the branch of the pull
  request there, or on `stable` when there is none. CI runs it on that pull request with the
  Infrahub image that the chart sets by default, a release without the upgrade. Set these inputs:
  - `infrahub_image` and `prefect_image`: the Infrahub Enterprise image built from the upgrade,
    with the registry host, for example
    `registry.opsmill.io/opsmill/infrahub-enterprise:dev-1234567`.
  - For Neo4j, `neo4j_upgrade_from_chart`: the chart version that `stable` pins. The `ha-upgrade`
    job then installs a cluster of 3 Neo4j members at that version and upgrades it to the pinned
    chart of the branch, one member at a time with the writer last, while Infrahub keeps writing
    and reading data. The `ha` job checks the placement of the members, the loss of the writer
    and the recovery.
- The whole high-availability stack: the workflow does not test the failover of Valkey, RabbitMQ
  and PostgreSQL, so also deploy the example of the
  [high-availability guide](../../../docs/docs/deploy-manage/install-configure/production-deployment/high-availability.mdx)
  (`development/deploy.tf` deploys the same) and test it by hand. The example pins an old chart
  and image, so install the `infrahub-enterprise` chart from a checkout of `opsmill/infrahub-helm`
  as its `AGENTS.md` describes, with `-f charts/infrahub-enterprise/values.small.yaml` before the
  values file of the example. Set `infrahub.global.infrahubTag` and
  `infrahub.prefect-server.global.prefect.image.prefectTag` to the image you test.

## 8. Mark the Infrahub pull request ready

It is ready for review when the CI of each pull request you opened and the
`opsmill/infrahub-private` smoke tests pass and, for Neo4j and Prefect, the runs of step 7 pass.
Write the link of each run in the description. Once the user agrees, mark it ready.

Before you count a failure against the upgrade, look for it without the upgrade: in recent runs of
the same job on `develop` and on other pull requests, and in the jobs that ran on the same host at
the same time. When it also fails without the upgrade, or its host was generating a dataset, re-run
it and write both runs in the description.

Before you mark it ready, merge the latest `develop` into the branch and run the searches of step 4
and of the service notes again. A pin that reaches `develop` while the branch is open is not in your
first search, and stays on the old version unless you search again.

Never merge any of the pull requests yourself. A maintainer merges the Infrahub pull request and
then the `opsmill/infrahub-private` one. The person who cuts the release merges the
`opsmill/infrahub-helm` one: `/cut-release` has this step.

## Service notes

### Neo4j

- Versions are `YYYY.MM.PATCH`, in the images `neo4j:<version>-community` and
  `neo4j:<version>-enterprise`. The Helm charts drop the leading zero of the month (chart
  `2026.9.0` runs Neo4j `2026.09.0`), and `AGENTS.md` names `Neo4j 2026.09`. Some images can be
  older than the current version, and some of those still have a version of the earlier `X.Y.Z`
  form, such as `5.20.0`. Search for all of them, with the exclusions of step 4:

  ```bash
  git grep -nE 'neo4j:[0-9]+\.[0-9]+\.[0-9]+'
  git grep -nF -e '<old chart version>' -e 'Neo4j <old YYYY.MM>'
  ```

- Latest versions, then the release notes at <https://neo4j.com/release-notes/> and the upgrade
  guide at <https://neo4j.com/docs/upgrade-migration-guide/current/>:

  ```bash
  curl -s "https://hub.docker.com/v2/repositories/library/neo4j/tags?page_size=100&ordering=last_updated" \
    | jq -r '.results[].name' | grep -E '^[0-9]{4}\.[0-9]{2}\.[0-9]+-enterprise$' | head -5
  ```

- The pins in the other two repositories:
  - `opsmill/infrahub-private`: `.env.example`, `docker-compose.yml`, `tasks/shared.py` and the
    end-to-end job of `.github/workflows/ci.yml`.
  - `opsmill/infrahub-helm`: the `version` of the `neo4j` dependency in
    `charts/infrahub/Chart.yaml` and its row in `charts/infrahub/README.md`, with a changelog
    fragment in `charts/infrahub` and in `charts/infrahub-enterprise`.
- Check the Cypher changes in the output of the component tests, deprecation warnings included.
  The version upgrade test of CI starts from an older Neo4j version, so also open a data volume of
  the current version with the new one, and back it up and restore it with `utilities/db_backup`.
  Compare the memory settings of the size presets in the other two repositories with the release
  notes, and check that the `neo4j` driver and `neo4j-rust-ext` in `pyproject.toml` support the new
  version.
- If the release notes or the upgrade guide change how a cluster is upgraded, update the
  "Upgrading the Neo4j cluster" section of the
  [high-availability guide](../../../docs/docs/deploy-manage/install-configure/production-deployment/high-availability.mdx)
  and the `ha-upgrade` job of `opsmill/infrahub-helm`, which runs the same steps.
- `python_testcontainers/infrahub_testcontainers/container.py` has two images: the Community
  default in `PROJECT_ENV_VARIABLES` and the Enterprise image in `create_env_file`. Both are
  written into the `.env` file of the test stack, so they win over the fallback of
  `docker-compose.test.yml`, and no test fails when one of them is old.
- The end-to-end job of `.github/workflows/ci.yml` sets its own Neo4j image. Changing it is a CI
  change, which `AGENTS.md` says to agree on first: get that agreement and change it in the same
  pull request, or the end-to-end suite keeps testing a version that Infrahub no longer ships.
- Performance runs: set `NEO4J_DOCKER_IMAGE`, or `DATABASE_DOCKER_IMAGE` for a cluster, in both
  runs, because the defaults of the test containers can differ. When you deploy the
  high-availability example in step 7, install its `neo4j/neo4j` charts at the new chart version,
  without changing the version in the example.

### Prefect

- The `prefect` package in the Infrahub image runs both the Prefect server and the task workers.
  `opsmill/infrahub-private` has no pin: it takes Prefect from `community`. Infrahub pins
  `prefect-redis` on its own line of `pyproject.toml`: move it to at least the version that the
  `redis` extra of the new `prefect` requires, which the `METADATA` file of its wheel lists as
  `prefect-redis>=<version>; extra == 'redis'`.
- Latest versions, then the release notes of `prefect` at
  <https://github.com/PrefectHQ/prefect/releases>. Read every release in the range, because patch
  releases can contain breaking changes. For the versions of `prefect-redis`, put `prefect-redis`
  in the URL:

  ```bash
  curl -s https://pypi.org/pypi/prefect/json | jq -r '.releases | keys[]' \
    | grep -E '^[0-9]+\.[0-9]+\.[0-9]+$' | sort -V | tail -5
  ```

  `prefect-redis` has tags `prefect-redis-<version>` in the same repository but no release
  notes. Read its commits in a clone of `PrefectHQ/prefect` instead:
  `git log prefect-redis-<current version>..prefect-redis-<new version> -- src/integrations/prefect-redis`.
- Diff the code of the two versions too. A release note does not list every effect of a change,
  such as a new Redis command or new work for each flow run, and the compare view of GitHub lists
  at most 300 files. Download the wheel of each version into its own empty directory, unpack it
  without installing it, and read the diff of the modules that Infrahub imports, of the worker and
  of the flow engine. For `prefect-redis`, put `prefect-redis` in the URL and diff the
  `prefect_redis` directory.

  ```bash
  for v in <current version> <new version>; do
    mkdir -p "/tmp/prefect-$v"
    curl -sL -o "/tmp/prefect-$v/prefect.whl" \
      "$(curl -s "https://pypi.org/pypi/prefect/$v/json" | jq -r '.urls[] | select(.packagetype == "bdist_wheel") | .url')"
    unzip -q -d "/tmp/prefect-$v" "/tmp/prefect-$v/prefect.whl"
  done
  diff -ru -x ui -x ui-v2 "/tmp/prefect-<current version>/prefect" "/tmp/prefect-<new version>/prefect"
  ```

- Find the pins with `git grep -nE 'prefect(-client|-redis)?==|prefecthq/prefect:'`, then run
  `uv lock` in the repository root and in `python_testcontainers/`. Comments and links that name
  the version: `git grep -nF '<current version>' -- ':!*.lock'`, with the exclusions of step 4.
  List in the pull request the other packages that the lock file moves, and check that Infrahub
  imports none of the packages it removes.
- Check the methods that `backend/infrahub/workers/infrahub_async.py` overrides against
  `src/prefect/workers/base.py` of the new version, the facts that comments state about the
  current version, and the `PREFECT_` settings of each repository
  (`git grep -lE 'PREFECT_|INFRAHUB_TASKMANAGER_'`).
- A task worker that reaches the Prefect API but does not finish its startup must not become ready
  in `opsmill/infrahub-helm`. Otherwise a rolling update replaces the running task
  workers with ones that never start. Prefect can change, also in a patch release, when
  `prefect worker start --with-healthcheck` opens port 8080 and what `/health` answers before the
  worker has started. Since Prefect 3.8.8, a task worker that cannot reach the Prefect API answers
  200 on `/health` for 30 polling intervals, before the Infrahub worker exists. A chart change that
  is not released yet can rely on the current behavior, so read the changelog fragments of
  `opsmill/infrahub-helm` too. Check it in three ways:
  - Compare what the two images answer while the Prefect API does not answer. Start a task worker
    of each with a Prefect API address that does not answer, and request `/health` on port 8080
    for longer than 30 polling intervals (`PREFECT_WORKER_QUERY_SECONDS`, 2 seconds in the image).
    A difference means that Prefect changed this behavior.
  - Start a task worker of the upgrade image with a Prefect API that answers and an
    `INFRAHUB_DB_ADDRESS` that does not. After 30 polling intervals at the latest, `/health` must
    stop answering 200.
  - Check a rolling update in a vcluster with the chart and the upgrade image. Set
    `INFRAHUB_DB_ADDRESS` of the task worker deployment to an address that does not answer, which
    starts a rolling update, and watch the pods for two minutes. The new task worker must stay not
    ready, and the running ones must stay.
- Check each Redis command that the new `prefect-redis` and `pydocket` send against the ACL line
  of the least-privilege Redis user in the
  [production deployment guide](../../../docs/docs/deploy-manage/install-configure/production-deployment/overview.mdx).
  Both connect as that user: `prefect-redis` for messaging, and `pydocket` when
  `PREFECT_SERVER_DOCKET_URL` points at Redis. A refused command can stop the task manager at
  startup, as the guide describes for Pub/Sub. It can also make the message consumers log the
  error and retry, so that the activities, webhook logs and Profile changes that wait on them do
  not arrive. The CI of this repository does not run the task manager with Redis messaging. Only
  the end-to-end tests of `opsmill/infrahub-private`, which connect as that user, show the
  problem.
  - Find the new commands in the diffs of `prefect_redis/` and of `docket/`, the package of
    `pydocket`.
  - Check each one with `ACL DRYRUN`. Use the rules of the guide's ACL line, with `'>password'`
    and `'~*'` in quotes:

    ```bash
    docker run -d --name acl-check valkey/valkey:<version of the Docker Compose stack>
    until docker exec acl-check redis-cli ping >/dev/null 2>&1; do sleep 1; done
    docker exec acl-check redis-cli ACL SETUSER infrahub reset <rules of the ACL line in the guide>
    docker exec acl-check redis-cli ACL DRYRUN infrahub <command> <arguments>
    docker rm -f acl-check
    ```

    `ACL DRYRUN` answers `OK`, or `User infrahub has no permissions to run the '<command>'
    command`.
  - Grant a refused command in these places:
    - the guide;
    - `DOCUMENTED_ACL_RULES` of
      `backend/tests/component/services/adapters/redis/test_lock_shared.py`;
    - `development/redis/users.acl` of `opsmill/infrahub-private`;
    - a changelog fragment that tells deployments with a restricted Redis user to grant it.
- Time the start of the task manager on the new image with a large task history, because the
  Prefect server applies its database migrations before its API answers. The `TestPrefectUpgrade`
  test of `opsmill/infrahub-private-tests` restores a backup on the current release, then times
  that start on the new image. Run its `Test dataset` workflow with these inputs:
  - `backup_file`: the `large` backup of the current release, and `profile`: `large`;
  - `upgrade_from_version`: the current release;
  - `test_filter`: `TestPrefectUpgrade`;
  - `infrahub_ref` and `infrahub_enterprise_ref`: the upgrade branches, with their full commit
    SHAs in `infrahub_commit` and `infrahub_enterprise_commit`.

  The time the migrations may take is limited in Kubernetes:
  - With the size presets of the `infrahub-enterprise` chart, Infrahub runs these migrations under
    its initialization lock.
  - The startup probe of the `prefect-server` chart restarts a Prefect server that does not answer
    within 5 minutes by default.
  - The restarted server can then wait until the lock of the stopped one expires
    (`init_lock_ttl_mins` of the cache settings, 20 minutes by default), and starts the migrations
    again.

  If the migrations take longer than the probe allows, raise
  `infrahub.prefect-server.server.startupProbe.config.failureThreshold` in the chart. The
  `gunicorn` timeout does not count the time the app takes to load, so it does not stop the
  migrations.
- Compare the CPU and the memory of the task workers between the two versions. A Prefect change
  can add work for each flow run inside the task worker, and the CI of the pull requests does not
  measure it. The dataset generation runs show it on the `large` profile. To reproduce a
  difference on a smaller host, or to find its cause, measure the task workers locally:
  - Run `TestCreateDataset` of `opsmill/infrahub-private-tests` locally, once with each image,
    with the settings of "Run the tests locally" in its README and with
    `INFRAHUB_TESTING_IMAGE_VER` set to the image tag. On a host with less memory than a runner,
    lower the `INFRAHUB_TESTING_DB_*` memory settings. Use the `x-small` profile:
    `uv run pytest tests/performance/ -k TestCreateDataset --performance-create-backup --performance-backup neo4j_database.backup --data-profile=x-small`.
  - Meanwhile, record the task workers every 15 seconds:

    ```bash
    while sleep 15; do
      docker stats --no-stream --format '{{.Name}},{{.MemUsage}},{{.CPUPerc}}' | grep task-worker \
        | sed "s/^/$(date -u +%FT%TZ),/"
    done >> task-worker-stats.csv
    ```

- When a measurement differs between the two images, find the Prefect release that changed it.
  - Build images that change `prefect` in the upgrade image, and run the same measurement on each.
    Halve the range of versions each time.
  - The install also changes the packages that this version of `prefect` requires, such as
    `orjson`, which versions before 3.9.8 require. Compare `uv pip list` before and after the
    install, because these packages can change the measurement too.
  - End the image with the user of the upgrade image, which
    `docker image inspect --format '{{.Config.User}}' <upgrade image>` shows. When it is empty,
    leave out both `USER` lines.
  - Inside one release, put back the files of one upstream change at a time.
  - To run only the task workers on such an image, set `image` of the `task-worker` service in a
    Docker Compose override file, and add the file to `COMPOSE_FILE`.

  ```dockerfile
  FROM <upgrade image>
  USER root
  RUN uv pip install --python /.venv/bin/python "prefect==<version>"
  USER <user of the upgrade image>
  ```

- The image is what changes the Prefect version in the test runs: the performance run with the
  current version needs an image without the upgrade. Change the `prefect-server` chart of
  `opsmill/infrahub-helm` only if the new version needs it.

### Valkey, RabbitMQ and PostgreSQL

- Valkey is the cache, the locks and the default message bus, RabbitMQ the deprecated message bus,
  and PostgreSQL the database of the task manager. Valkey speaks the Redis protocol, and Infrahub
  still supports Redis 7.2 or later, but the Docker Compose files, the test containers, the backend
  tests (`REDIS_IMAGE`) and the Helm charts run Valkey.
- Latest versions: the Neo4j query with the image name and tag pattern changed: `valkey/valkey`
  (`X.Y.Z`), `rabbitmq` (`X.Y.Z-management`), `postgres` (`N-alpine`). Release notes:
  <https://github.com/valkey-io/valkey/releases>,
  <https://github.com/rabbitmq/rabbitmq-server/releases>,
  <https://www.postgresql.org/docs/release/>. The Helm charts take Valkey from the `valkey` chart
  of <https://valkey.io/valkey-helm/>, whose release sets the Valkey version.
- Valkey and Redis do not read each other's data files once Redis is 7.4 or later: a move between
  them starts with an empty cache, and a server that finds the other's file on its volume stops at
  startup. Say so in the changelog fragment of such a move.
- Check the adapters in `backend/infrahub/services/adapters/`, the locks in
  `backend/infrahub/lock.py` and `backend/infrahub/locks/`, and the client packages `redis` and
  `aio-pika`. A new major version of PostgreSQL cannot start on the data of an older
  one: say in the changelog fragment that deployments need a dump and restore or `pg_upgrade`.
- Whether `opsmill/infrahub-helm` changes is not decided: ask a maintainer. Ask too whether to run
  the tests of step 7.

## Report

Tell the user, for each repository, what changed and the link to its pull request, what you
tested, and what is still to do before the merge.
