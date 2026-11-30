# Testing telemetry in a distributed deployment

Check a telemetry change on the Helm HA deployment when a figure depends on how Infrahub is
deployed. A Compose stack runs one container per component and one Neo4j server, so it cannot show
the figures that change with container limits, replicas or a database cluster.

## When to run it

Run the check when a change adds or changes:

- the CPU and memory figures of the `database`, `server` and `task_workers` blocks: they come from
  each container's cgroup limits, which Kubernetes sets from the pod resources (see
  [CPU and memory figures](../../knowledge/backend/telemetry.md#cpu-and-memory-figures))
- a figure counted from Prefect events or flow runs, which two Prefect servers serve from one
  task-manager database
- a graph count, which a Neo4j cluster can read from a member other than the leader

For other changes, the component tests and one Compose stack built from the branch are enough.

## What the check deploys

The `ha` end-to-end tests of opsmill/infrahub-helm install the Enterprise chart in a throwaway
vcluster with three Kubernetes nodes: two API servers, two task workers, two Prefect servers and
three Neo4j Enterprise members. The test `tests/e2e/test_infrahub_ha_telemetry.py`, on the
infrahub-helm branch `feat/telemetry-ha-check-c48ec6`, adds:

- an Infrahub Enterprise image that `scripts/build-infrahub-image.sh --enterprise` builds from an
  opsmill/infrahub ref by placing that ref's `backend/` on the released image
- a capture service that stores each report; the fixture renders the chart and stops before the
  install unless every Infrahub container is set to send its report there
- CPU and memory limits on the API servers and the task workers, and requests without limits on the
  Neo4j members, so the report covers both sources of the figures
- work that produces activity: an artifact generation, a generator, a Python and a Jinja2 transform
  through the REST API, and a proposed change
- one `TELEMETRY-CHECK` line per figure, comparing the report with the pod settings, GraphQL and the
  Prefect API, and one `TELEMETRY-REPORT` line with the whole report

The branch is not merged into infrahub-helm: each check runs from a throwaway pull request.

## Run the check in CI

1. In opsmill/infrahub-helm, create a branch from `feat/telemetry-ha-check-c48ec6`.
2. Set `TELEMETRY_REF` in `tests/helpers/telemetry.py` to the opsmill/infrahub commit to test. When
   the change sets a new `payload_format`, set `PAYLOAD_FORMAT` in the same file to it.
3. Add a comparison to `tests/e2e/test_infrahub_ha_telemetry.py` for each figure the change adds.
4. Open a draft pull request whose title starts with `DO NOT MERGE`. The "Enterprise Neo4j HA E2E"
   workflow runs the HA tests, this one included, on `huge-runners` with a 60-minute limit.
5. Close the pull request without merging once the run has finished.

The image build refuses a ref whose dependencies differ from those of the released image it starts
from, which is the chart's `appVersion` by default. In that case, add `--base` with a release whose
dependencies match to the build command in `build_telemetry_image` (`tests/e2e/conftest.py`).
Locally, you can instead build the image with `--base` and pass it with `INFRAHUB_TELEMETRY_IMAGE`.

## Run the check locally

```bash
INFRAHUB_TELEMETRY_REF=<commit> uv run pytest -v -s -m ha_telemetry tests/e2e
```

It needs `vcluster`, `helm`, `kubectl` and Docker, and room for three Neo4j members with 2 GiB of
memory each. `INFRAHUB_TELEMETRY_IMAGE` reuses an image that is already built, and
`INFRAHUB_SOURCE_DIR` reads the ref from a local opsmill/infrahub checkout.

## Read the result

- Every `TELEMETRY-CHECK` line in the job log reports a match. A mismatch names the figure, the value
  in the report and the expected value.
- `activity_24h` covers the previous full UTC day, so it is empty on a fresh cluster. The test checks
  the activity of the day by running the activity reads inside a task-worker pod with a window for
  that day.
- Never point a deployment under test at the default telemetry endpoint: the receiving service
  blocks an IP address for an hour after more than one request a minute.
