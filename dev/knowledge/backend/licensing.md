# Licensing

> Part of: `dev/knowledge/backend/` | Related: [Telemetry](telemetry.md), [Neo4j database schema](database-schema.md)

How Infrahub reports whether the Infrahub license agreement is accepted and whether an evaluation is
running or has ended. Infrahub Community needs no agreement; an edition that requires one replaces the
license service. Every surface reads the state through that service and nothing else. Read this before
touching the license service, a license surface, the `INFRAHUB_LICENSE_AGREEMENT` setting or the
evaluation start on the Root node. Code paths in the prose are relative to `backend/infrahub/`.

## States and banner

`license/models.py::LicenseStatus` has one `LicenseState` and only the details that state carries.
Constructing any other combination raises `ValueError`, so no surface handles an impossible status.

| State | Meaning | Details set besides `state` |
|-------|---------|-----------------------------|
| `not_required` | Infrahub Community: no agreement is needed | None |
| `licensed` | The agreement is accepted without an evaluation | `accepted` |
| `evaluation` | An evaluation is running | `accepted`, both evaluation dates |
| `evaluation_ended` | The evaluation has ended; nothing is disabled | `accepted`, both evaluation dates |
| `unknown` | The license service failed, so the state could not be determined | None |

`unknown` reports a defect in the license service, not a licensing problem of the deployment, so it
never shows a banner.

`license/status.py::evaluation_status(started_at, now)` derives the two evaluation states, with
`accepted` set to `eval`: the evaluation ends `EVALUATION_PERIOD` (30 days) after its start, and
`ends_at` is the first instant after it, so one second before the end reads `evaluation` and the end
itself reads `evaluation_ended`. The status carries dates only, in UTC: the UI counts the days left or
since the end from `ends_at` and the viewer's clock, and shows the dates in the viewer's time zone.

`license/status.py::banner_for(status)` decides the banner: `evaluation_ended` goes to `all_users`;
every other state has audience `none`. The UI never lets a visitor close the banner. `all_users` includes visitors who are not
signed in when anonymous access is on. The UI follows `banner`, not `state`, so the banner rule lives
only in the backend.

## The license service contract

`license/service.py::LicenseService` has three methods. `LicenseServiceCommunity` is the default:

| Method | Question | Community answer | Called by |
|--------|----------|------------------|-----------|
| `may_start()` | May this API server or task worker start? Reads settings only and writes nothing | `True` | API server and task worker before they connect to the database; `infrahub upgrade` to report |
| `on_startup(db)` | Startup step, after `validate_graph_version` | Nothing | API server and task worker only |
| `status(db, now=None)` | What is the state at `now` (current UTC time by default)? Writes nothing | `not_required` | Startup log line, `/api/info`, `infrahub upgrade`, telemetry |

`may_start` is separate from `on_startup` because `infrahub upgrade` has to report whether the agreement
is accepted without writing to the database. `on_startup` is the only place where a replacing service
records what it needs, such as the evaluation start. No `infrahub` command runs `on_startup` or stops
because of licensing.

### Containment helpers

Call the service only through these helpers in `license/service.py`, one per method. Each turns a
defect in the service into a logged error, so that only an explicit refusal stops a process:

- `license_allows_start(service)`: an exception counts as allowed and is logged with its traceback.
  `license/startup.py::ensure_license_allows_start` raises `LicenseAgreementNotAcceptedError` only on
  `False`; the error names `INFRAHUB_LICENSE_AGREEMENT`.
- `run_license_startup(service, db)`: an exception is logged and the startup continues.
- `read_license_status(service, db, now=None)`: an exception gives `unknown`. It is logged the first
  time each exception type is raised in the process, so a service that keeps failing does not log on
  every request.

`workers/dependencies.py::get_license_service()` never raises either. When the builder raises, it logs
the error once and caches `LicenseServiceUnavailable` for the rest of the process: it allows every start,
does nothing at startup and reports `unknown`.

`license/startup.py::apply_license_at_startup` runs `run_license_startup` and then logs the state read
through `read_license_status`. `server.py::app_initialization` and
`workers/infrahub_async.py::InfrahubWorkerAsync.setup` call it inside a database session right after
`validate_graph_version`.

### How an edition replaces the service

`workers/dependencies.py::build_license_service` is the override point; by default it returns
`LicenseServiceCommunity`, cached in `_singletons`. An edition overrides it through the
`dependency_provider` in every process that reads the license: the API server, the task worker and the
command line. The overriding builder must cache its instance, because `get_license_service()` resolves
the builder on every request.

The 30-day arithmetic (`evaluation_status`) and the record of the evaluation start
(`EvaluationStartRepository`) are shared helpers; a replacing service decides when to call them.

A replacing service that finds `eval` accepted and no evaluation start recorded yet, for example when
`infrahub upgrade` runs before the first server start, reports
`evaluation_status(started_at=now, now=now)` (an evaluation with the full 30 days left) and writes
nothing. It records the start only in `on_startup`. `/api/info` asks for the state on every call, so a
replacing service keeps the start it read or recorded instead of reading the Root node each time.

## The license agreement setting

`config.py::LicenseSettings.agreement`, set by `INFRAHUB_LICENSE_AGREEMENT`. Infrahub Community ignores
the value; a replacing service reads it. The accepted values in the models are `eval` and `yes`
(`AcceptedValue`).

- The variable name is a working name, so it is defined once: build it from `LICENSE_AGREEMENT_ENV_VAR`
  (and `LICENSE_SETTINGS_ENV_PREFIX`) instead of writing it out in code or messages.
- A blank or whitespace-only value counts as unset, because deployment templates render an unset
  variable as an empty string.
- The section is `Settings.license`, outside `MainSettings`, because `GET /api/config` returns
  `MainSettings` to callers who are not signed in.
- The top-level settings read an environment variable named after each section, and a bare `LICENSE`
  variable often holds unrelated text. `Settings.settings_customise_sources` therefore drops the
  sections listed in `_SECTIONS_NOT_READ_FROM_ENVIRONMENT` from the environment source. The section
  still reads its own prefixed variables and the `[license]` table of the configuration file.

An edition reads the setting in each process, so it must be set on every API server and task worker,
and in the environment where `infrahub upgrade` runs. Both `docker-compose.yml` and
`development/docker-compose.yml` declare `INFRAHUB_LICENSE_AGREEMENT` in the shared
`x-infrahub-config` environment, because Compose forwards only declared variables.

## Evaluation start on the Root node

`core/root.py::Root.evaluation_started_at` holds the first start of an evaluation as optional text. A
Root node stored before the property existed reads it as `None`, so there is no migration.

`license/evaluation.py::EvaluationStartRepository` is the only reader and writer:

- `record(at)` runs one query that stores `at` only when the value is empty (missing or the text
  `NULL`) and returns the stored value. The query first writes and removes a throwaway property, which
  takes the node's write lock before the read, so two concurrent records store one value.
- `get()` returns the stored value or `None`.

A whole-node save never writes the value: `Root._exclude_attrs` leaves it out of `to_db`, and Root
updates use `core/query/standard_node.py::RootNodeUpdateQuery` (`SET n += $node_prop`), chosen through
the `StandardNode._update_query` class attribute. A Root node loaded before the start was recorded,
such as the one `infrahub upgrade` saves after each migration, therefore cannot clear it.
`infrahub db reset-deployment-id` keeps it too.

## Surfaces

| Surface | Code | What it shows |
|---------|------|---------------|
| Startup log | `license/reporting.py::log_license_state` | One line per API server and task worker: INFO, WARNING for `evaluation_ended`, ERROR for `unknown`; `license_state`, `license_accepted`, `license_starts_at` and `license_ends_at` as structured fields |
| `GET /api/info` | `api/internal.py::get_info` → `LicenseInfoAPI.from_status` | `license`: `state`, `accepted`, `starts_at`, `ends_at` and `banner` (`audience`) |
| `infrahub upgrade` | `cli/upgrade.py::_print_license_section` → `license/reporting.py::license_report_lines` | Whether the agreement is accepted in the settings of this command and the evaluation end; nothing for `not_required` |
| Telemetry | `license/reporting.py::license_block` | The `license` block of the daily snapshot, absent for `not_required`; see [Telemetry](telemetry.md#license-block) |

`/api/info` returns the same license object to every caller, including a caller who is not signed in
when anonymous access is on, because the banner reaches those visitors too. `GET /api/config` carries
no license information.

The upgrade section appears after "Upgrade complete" in a real upgrade and after the branch report in
`--check`. It reads the state only when the start is allowed. Licensing never changes the exit code and
never prompts, and any error while building the section is logged and the section skipped, because
upgrades run unattended. It prints with Rich markup turned off. The section shows the end date as the
last day the evaluation covers, in UTC: the day of the instant one microsecond before
`ends_at`.

The startup error names `INFRAHUB_LICENSE_AGREEMENT`; it does not link to the agreement text.

## Test containers

`python_testcontainers/` passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` to the API servers and task
workers as `INFRAHUB_LICENSE_AGREEMENT` in `docker-compose.test.yml` and
`docker-compose-cluster.test.yml`, with no default. When `INFRAHUB_TESTING_ENTERPRISE` is set and the
value is missing or blank, `infrahub_testcontainers/container.py::InfrahubDockerCompose.create_env_file`
raises `ValueError` before any container starts.

## Not in this code

- No license key or license file is read; the setting holds only the accepted value.
- No response header carries the license state.

## Testing

- `backend/tests/adapters/license.py`:
  - `RecordingLicenseService` answers with a fixed start decision and status, and records each startup
    step and status read.
  - `FailingLicenseService` raises from every method.
- `use_license_service` in `backend/tests/component/conftest.py` swaps a service in for the rest of a
  component test.
- `unreported_license_failures`, autouse in `backend/tests/unit/conftest.py`, clears the
  once-per-exception record, so log assertions hold in any test order.
- A test that overrides `build_license_service` with a builder that raises must save and restore
  `_singletons`, or the cached stand-in leaks into later tests on the same worker.

## Key locations

| Path | Purpose |
|------|---------|
| `backend/infrahub/license/models.py` | States, accepted values, banner, `LicenseStatus` |
| `backend/infrahub/license/status.py` | Evaluation arithmetic and banner rule |
| `backend/infrahub/license/service.py` | Service contract, Community default, stand-in, containment helpers |
| `backend/infrahub/license/startup.py` | Start check and startup step of the API server and task worker |
| `backend/infrahub/license/evaluation.py` | Evaluation start on the Root node |
| `backend/infrahub/license/reporting.py` | Startup log line, telemetry block, upgrade lines |
| `backend/infrahub/workers/dependencies.py` | Override point and `get_license_service` |
| `backend/infrahub/config.py` | `LicenseSettings` and the variable name |
| `backend/infrahub/api/internal.py` | License object on `/api/info` |
