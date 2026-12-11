# Licensing

> Part of: `dev/knowledge/backend/` | Related: [Telemetry](telemetry.md), [Neo4j database schema](database-schema.md)

How Infrahub Community lets an edition that requires a license replace the license service, and how
every surface reports the license status that service gives. Community knows no license values, no
evaluation period and no banner rule: the replacing service decides all of them, as editions do for
LDAP and log forwarding. Read this before touching the license service, a license surface or the
`INFRAHUB_LICENSE_AGREEMENT` setting.

## The license status

`LicenseStatus` is what a service reports. The backend decides nothing from `kind` or `label`: it copies
`kind` to the API and telemetry, and `label` to the API and the upgrade output. The UI reads `kind` only to
recognize an evaluation (`evaluation` or `evaluation_ended`), for which it shows its own evaluation notes
and status name. A replacing service can therefore add a situation, such as a deprecated value or an
expired license, without a Community change, unless that situation should show the evaluation notes:

| Field | Meaning |
|-------|---------|
| `status` | `not_required`, `valid`, `invalid` or `unknown` |
| `kind` | Machine-readable name of the situation, such as `evaluation`; never a value of the setting; optional |
| `label` | Name of the situation for the UI and the upgrade output, such as "Evaluation ended"; optional |
| `starts_at`, `ends_at` | The first instant of the current evaluation or license and the first instant after it; optional |
| `banner` | `audience` (`none`, the default, or `all_users`), `message`, and an optional `link` (`label`, `href`) |

`LicenseStatus`, `Banner` and `BannerLink` are frozen, strict Pydantic models, because a replacing service
builds them and the type checker does not cover its values. A status the API cannot show raises
`pydantic.ValidationError`, a `ValueError`, while the service builds it, so it reads `unknown`:

- a status or audience value that is not one of those listed above; these two fields also accept the text
  of a value, such as `"valid"`;
- a field that the model does not declare, such as a misspelled name;
- a field of another type, such as text for a date; a dictionary for the banner or the link is converted;
- a date without a time zone, or an `ends_at` that is not after `starts_at` (both dates are stored in UTC);
- a banner whose audience is not `none` and that has no message, or a link without a label or an address;
- a message that contains `{ends_at}` when the status has no `ends_at`. The UI replaces `{ends_at}` with
  the date in the viewer's time zone.

Only a replacing service reports `valid` or `invalid`; Community reports `not_required`, and `unknown`
when the service fails. The model does not check who built it, because a replacing service builds it
with the same constructor.

The UI builds the banner from `banner` alone. The "License status" entry of the account menu and the
License page at `/license` show on every deployment. On an edition that requires a license they read
`status`, `kind`, `label`, `starts_at` and `ends_at`; on Infrahub Community the page shows the Community
license instead. Their texts are in `frontend/app/src/entities/license/`.

## The license service contract

`LicenseService` has three methods. The Community default answers as below:

| Method | Question | Community answer | Called by |
|--------|----------|------------------|-----------|
| `may_start()` | May this API server or task worker start? Reads settings only and writes nothing | `True` | API server and task worker before they connect to the database; `infrahub upgrade` to report |
| `on_startup(db)` | Startup step, after the graph version check | Nothing | API server and task worker only |
| `status(db, now=None)` | What is the license status at `now` (current UTC time by default)? Writes nothing | `not_required` | `/api/info`, `infrahub upgrade`, telemetry |

`may_start` is separate from `on_startup` because `infrahub upgrade` has to report whether the start is
allowed without writing to the database. `on_startup` is where a replacing service records what it
needs and logs its own status; Community logs nothing there. Only the API server, including
`infrahub server start`, and the task worker run `on_startup` and stop when the start is refused; no
other `infrahub` command, such as `infrahub upgrade` or `infrahub db`, does.

### Call the service only through the containment helpers

Use `license_allows_start`, `run_license_startup` and `LicenseStatusReader`, one per method. Each turns
a defect in the service into a logged error, so that only an explicit refusal stops a process:

- an exception, or an answer that is not a boolean, from `may_start` counts as allowed. Only `False`
  stops the process, with an error that names `INFRAHUB_LICENSE_AGREEMENT`;
- an exception from `on_startup` is logged and the startup continues;
- an exception, or an answer that is not a `LicenseStatus`, from `status` gives `unknown`. The helper
  validates the status again, so a status built or changed without validation also gives `unknown`
  instead of failing the API response. Each exception type and each type of wrong answer is logged the
  first time a reader meets it. The API server builds one reader per process at startup and keeps it on
  `app.state`, so a service that keeps failing does not log on every request; `infrahub upgrade` and each
  telemetry run build their own.

Getting the service never raises either. When building it raises, the error is logged once and a
stand-in serves the rest of the process: it allows every start, does nothing at startup and reports
`unknown`.

### How an edition replaces the service

Override `build_license_service` through the `dependency_provider` in every process that reads the
license: the API server, the task worker and the command line. The overriding builder:

- must be a plain function, not `async def`: the service is resolved without awaiting, because the start
  check runs before the process waits on anything, so an `async` builder fails and the stand-in takes
  over;
- must cache its instance, because the service is resolved on every request and `/api/info` asks for
  the status on every call.

✅ `def build_edition_license_service() -> LicenseService:`
❌ `async def build_edition_license_service() -> LicenseService:`

A replacing service that keeps data on the Root node writes and reads it with its own queries. A save of
the Root node merges properties (`SET n += $node_prop`), so a save such as the one `infrahub upgrade`
runs after each migration leaves a property the Root model does not declare in place, and loading the
Root node skips it.

## The license agreement setting

`INFRAHUB_LICENSE_AGREEMENT`, or `agreement` under `[license]` in the settings file. That file is the
path in `INFRAHUB_CONFIG`, or `infrahub.toml` in the working directory when the variable is unset; when
the file does not exist, the settings come from the environment only. A value in the file wins over the
variable, as for every setting. Community keeps it as text and never reads it; the replacing service
decides which values it accepts.

- Build the variable name from `LICENSE_AGREEMENT_ENV_VAR` instead of writing it out in code or
  messages, so every message names the variable the settings read.
- A blank or whitespace-only value counts as unset, because deployment templates render an unset
  variable as an empty string.
- The section sits outside the main settings, because `GET /api/config` returns those to callers who
  are not signed in.
- The settings read an environment variable named after each section, so a bare `LICENSE` variable
  would be read as the whole section; the `license` section is therefore never read whole from the
  environment. It still reads its own prefixed variables and the `[license]` table.

An edition reads the setting in each process, so it must be set on every API server and task worker,
and where `infrahub upgrade` runs. Both Compose files declare it in the shared Infrahub environment,
because Compose forwards only declared variables.

## Surfaces

| Surface | What it shows |
|---------|---------------|
| `GET /api/info` | `license`: `status`, `kind`, `label`, `starts_at`, `ends_at` and `banner` (`audience`, `message`, `link`) |
| `infrahub upgrade` | Whether the start is refused for the settings of the command; otherwise the label (or the status when there is none) and the dates; a line saying the status could not be determined for `unknown`; nothing for `not_required` |
| Telemetry | The `license` block of the daily snapshot (`status`, `kind`, `starts_at`, `ends_at`), absent for `not_required`; see [Telemetry](telemetry.md#license-block) |

`/api/info` returns the same license object to every caller, including a caller who is not signed in
when anonymous access is on, because the banner reaches those visitors too. `GET /api/config` carries
no license information.

The upgrade section appears after "Upgrade complete" in a real upgrade and after the branch report in
`--check`. It reads the status only when the start is allowed. Licensing never changes the exit code and
never prompts, because upgrades run unattended: a refused start is reported rather than raised, and a
failing service reads as `unknown`.

The startup error names `INFRAHUB_LICENSE_AGREEMENT`; it does not link to the agreement text.

## Test containers

The test-container package passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` to the API servers and task
workers as `INFRAHUB_LICENSE_AGREEMENT`, with no default. When `INFRAHUB_TESTING_ENTERPRISE` is set and
the value is missing or blank, creating the stack raises `ValueError` before any container starts.

## Not in this code

- No license value, evaluation period, banner rule, banner text or record of an evaluation start: the
  replacing service owns them.
- No response header carries the license status.

## Testing

- `RecordingLicenseService` answers with a fixed start decision and status, and records each startup
  step and status read; `FailingLicenseService` raises from every method.
- `use_license_service` swaps a service in for the rest of a component test. The API server builds its
  status reader at startup, so swap the service in before the test client starts.
- A test builds its own `LicenseStatusReader`, so log assertions hold in any test order.
- A test that overrides `build_license_service` with a builder that raises must clear the cached singletons
  (`clear_singletons`) before and after it, or the stand-in leaks into later tests on the same worker.

## Key locations

| Path | Purpose |
|------|---------|
| `backend/infrahub/license/` | Status model, service contract and Community default, containment helpers, start check, upgrade lines and telemetry block |
| `backend/infrahub/workers/dependencies.py` | `build_license_service`, the override point |
| `backend/tests/adapters/license.py` | Test services |
