# Licensing

> Part of: `dev/knowledge/backend/` | Related: [Telemetry](telemetry.md), [Neo4j database schema](database-schema.md)

How Infrahub Community lets an edition that requires a license replace the license service, and how
every surface reports the license status that service gives. Community knows no license values, no
evaluation period and no banner rule: the replacing service decides all of them, as editions do for
LDAP and log forwarding. Read this before touching the license service, a license surface or the
`INFRAHUB_LICENSE_AGREEMENT` setting. Code paths in the prose are relative to `backend/infrahub/`.

## The license status

`license/models.py::LicenseStatus` is what a service reports. Community passes `kind` and `label`
through without reading them, so the replacing service can add a situation, such as a deprecated value
or an expired license, without a Community change:

| Field | Meaning |
|-------|---------|
| `status` | A `LicenseValidity`: `not_required`, `valid`, `invalid` or `unknown` |
| `kind` | Machine-readable name of the situation, such as `evaluation`; never a value of the setting; optional |
| `label` | Name of the situation for the UI and the upgrade output, such as "Evaluation ended"; optional |
| `starts_at`, `ends_at` | The first instant of the current evaluation or license and the first instant after it; optional |
| `banner` | `Banner`: `audience` (`none`, the default, or `all_users`), `message`, and an optional `link` (`label`, `href`) |

The constructors convert plain text to the enums, so an unknown value raises `ValueError` inside the
service call, which `read_license_status` turns into `unknown`. They also reject what the API cannot
show:

- a date without a time zone, and an `ends_at` that is not after `starts_at`; both dates are stored in UTC;
- a banner whose audience is not `none` and that has no message;
- a link without a label or an address;
- a message that contains `{ends_at}` when the status has no `ends_at`. The UI replaces `{ends_at}` with
  the date in the viewer's time zone.

Only a replacing service reports `valid` or `invalid`: Community's own services report `not_required`
(`LicenseServiceCommunity`) and `unknown` (`LicenseServiceUnavailable` and the containment helpers). The
model does not check who built it, because a replacing service builds it with the same constructor.
`unknown` reports a defect in the license service, not a licensing problem of the deployment. The UI
follows `banner`, not `status`.

## The license service contract

`license/service.py::LicenseService` has three methods. `LicenseServiceCommunity` is the default:

| Method | Question | Community answer | Called by |
|--------|----------|------------------|-----------|
| `may_start()` | May this API server or task worker start? Reads settings only and writes nothing | `True` | API server and task worker before they connect to the database; `infrahub upgrade` to report |
| `on_startup(db)` | Startup step, after `validate_graph_version` | Nothing | API server and task worker only |
| `status(db, now=None)` | What is the license status at `now` (current UTC time by default)? Writes nothing | `not_required` | `/api/info`, `infrahub upgrade`, telemetry |

`may_start` is separate from `on_startup` because `infrahub upgrade` has to report whether the start is
allowed without writing to the database. `on_startup` is where a replacing service records what it
needs and logs its own status; Community logs nothing there. No `infrahub` command runs `on_startup` or
stops because of licensing.

### Containment helpers

Call the service only through these helpers in `license/service.py`, one per method. Each turns a
defect in the service into a logged error, so that only an explicit refusal stops a process:

- `license_allows_start(service)`: an exception, or an answer that is not a boolean, counts as allowed
  and is logged. `license/startup.py::ensure_license_allows_start` raises
  `LicenseAgreementNotAcceptedError` only on `False`; the error names `INFRAHUB_LICENSE_AGREEMENT`.
- `run_license_startup(service, db)`: an exception is logged and the startup continues.
  `server.py::app_initialization` and `workers/infrahub_async.py::InfrahubWorkerAsync.setup` call it
  inside a database session right after `validate_graph_version`.
- `read_license_status(service, db, now=None)`: an exception, or an answer that is not a
  `LicenseStatus`, gives `unknown`. An exception is logged the first time each exception type is raised
  in the process, so a service that keeps failing does not log on every request.

`workers/dependencies.py::get_license_service()` never raises either. When the builder raises, it logs
the error once and caches `LicenseServiceUnavailable` for the rest of the process: it allows every start,
does nothing at startup and reports `unknown`.

### How an edition replaces the service

`workers/dependencies.py::build_license_service` is the override point; by default it returns
`LicenseServiceCommunity`, cached in `_singletons`. An edition overrides it through the
`dependency_provider` in every process that reads the license: the API server, the task worker and the
command line. The overriding builder must cache its instance, because `get_license_service()` resolves
the builder on every request, and `/api/info` asks for the status on every call.

A replacing service that keeps data on the Root node writes and reads it with its own queries. Root
updates use `core/query/standard_node.py::RootNodeUpdateQuery` (`SET n += $node_prop`), chosen through
the `StandardNode._update_query` class attribute, so a save of the Root node, such as the one
`infrahub upgrade` runs after each migration, leaves a property the Root model does not declare in
place. `StandardNode.from_db` skips such a property when it loads the node.

## The license agreement setting

`config.py::LicenseSettings.agreement`, set by `INFRAHUB_LICENSE_AGREEMENT` or by `agreement` under
`[license]` in the settings file, which wins over the variable as for every setting. Community keeps it
as text and never reads it; the replacing service decides which values it accepts.

- The variable name is a working name, so it is defined once: build it from `LICENSE_AGREEMENT_ENV_VAR`
  (and `LICENSE_SETTINGS_ENV_PREFIX`) instead of writing it out in code or messages.
- A blank or whitespace-only value counts as unset, because deployment templates render an unset
  variable as an empty string.
- The section is `Settings.license`, outside `MainSettings`, because `GET /api/config` returns
  `MainSettings` to callers who are not signed in.
- The top-level settings read an environment variable named after each section, so a bare `LICENSE`
  variable would be read as the whole section. `Settings.settings_customise_sources` drops the sections
  listed in `_SECTIONS_NOT_READ_FROM_ENVIRONMENT` from the environment source. The section still reads
  its own prefixed variables and the `[license]` table of the settings file.

An edition reads the setting in each process, so it must be set on every API server and task worker,
and in the environment where `infrahub upgrade` runs. Both `docker-compose.yml` and
`development/docker-compose.yml` declare `INFRAHUB_LICENSE_AGREEMENT` in the shared
`x-infrahub-config` environment, because Compose forwards only declared variables.

## Surfaces

| Surface | Code | What it shows |
|---------|------|---------------|
| `GET /api/info` | `api/internal.py::get_info` → `LicenseInfoAPI.from_status` | `license`: `status`, `kind`, `label`, `starts_at`, `ends_at` and `banner` (`audience`, `message`, `link`) |
| `infrahub upgrade` | `cli/upgrade.py::_print_license_section` → `license/reporting.py::license_report_lines` | Whether the start is refused for the settings of this command; otherwise the label (or the status when there is none) and the dates; nothing for `not_required` |
| Telemetry | `license/reporting.py::license_block` | The `license` block of the daily snapshot (`status`, `kind`, `starts_at`, `ends_at`), absent for `not_required`; see [Telemetry](telemetry.md#license-block) |

`/api/info` returns the same license object to every caller, including a caller who is not signed in
when anonymous access is on, because the banner reaches those visitors too. `GET /api/config` carries
no license information.

The upgrade section appears after "Upgrade complete" in a real upgrade and after the branch report in
`--check`. It reads the status only when the start is allowed. Licensing never changes the exit code and
never prompts, and any error while building the section is logged and the section skipped, because
upgrades run unattended. It prints with Rich markup turned off, and its dates are the instants of the
status in ISO 8601.

The startup error names `INFRAHUB_LICENSE_AGREEMENT`; it does not link to the agreement text.

## Test containers

`python_testcontainers/` passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` to the API servers and task
workers as `INFRAHUB_LICENSE_AGREEMENT` in `docker-compose.test.yml` and
`docker-compose-cluster.test.yml`, with no default. When `INFRAHUB_TESTING_ENTERPRISE` is set and the
value is missing or blank, `infrahub_testcontainers/container.py::InfrahubDockerCompose.create_env_file`
raises `ValueError` before any container starts.

## Not in this code

- No license value, evaluation period, banner rule, banner text or record of an evaluation start: the
  replacing service owns them.
- No response header carries the license status.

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
| `backend/infrahub/license/models.py` | `LicenseValidity`, `Banner`, `BannerLink`, `LicenseStatus` |
| `backend/infrahub/license/service.py` | Service contract, Community default, stand-in, containment helpers |
| `backend/infrahub/license/startup.py` | Start check of the API server and task worker |
| `backend/infrahub/license/reporting.py` | Telemetry block, upgrade lines |
| `backend/infrahub/workers/dependencies.py` | Override point and `get_license_service` |
| `backend/infrahub/config.py` | `LicenseSettings` and the variable name |
| `backend/infrahub/api/internal.py` | License object on `/api/info` |
| `backend/infrahub/core/query/standard_node.py` | `RootNodeUpdateQuery`, which keeps undeclared Root properties |
