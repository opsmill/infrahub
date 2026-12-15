# Implementation Plan: License agreement hook, Community side

**Spec**: [spec.md](spec.md) · **Source**: [design doc](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357) · **Branch**: `ds-licensing-8-polish` (#10872, base `develop`)

## Summary

Reduce the license-key draft on this branch to the stage 1 hook: the license statuses `not_required`, `valid`, `invalid` and `unknown`, a
replaceable license service with a side-effect-free start check, a startup step, and a status query, the
`INFRAHUB_LICENSE_AGREEMENT` setting as text Community never reads, the license object on `/api/info`, the
upgrade lines, the telemetry block, a Root save that keeps properties the model does not declare, Compose
entries and the test-container mapping. The stage 2 code (license content, failure reasons, notice modes,
response header, `INFRAHUB_LICENSE_KEY`) is deleted; it stays in the branch history at `63ba372f2f`.

**Design change of 2026-12-07**: the accepted values (`AcceptedValue` and every `accepted` field), the
30-day arithmetic (`status.py`), the record of the evaluation start (`evaluation.py`,
`Root.evaluation_started_at`), the banner rule (`banner_for`) and the per-state startup log line moved to
the replacing edition. The same day the license object became generic (`status`, `kind`, `label`, dates,
banner with its text), so that the replacing edition supplies all wording. The sections below describe the
design after both changes.

## Technical context

Python 3.14, FastAPI, Pydantic 2, pydantic-settings 2.14, Neo4j. Tests: pytest unit (`backend/tests/unit`),
component with a real database through testcontainers (`backend/tests/component`). No new dependency, no
GraphQL change, no CI change.

## Design

### `backend/infrahub/license/models.py`

- `LicenseValidity(StrEnum)`: `NOT_REQUIRED`, `VALID`, `INVALID`, `UNKNOWN`.
- `BannerAudience(StrEnum)`: `NONE`, `ALL_USERS`.
- `BannerLink` frozen Pydantic model: `label`, `href`, both non-blank.
- `Banner` frozen Pydantic model: `audience = NONE`, `message: str | None`, `link: BannerLink | None`; a message is
  required when the audience is not `NONE`.
- `LicenseStatus` frozen Pydantic model: `status`, `kind: str | None`, `label: str | None`,
  `starts_at: datetime | None`, `ends_at: datetime | None`, `banner: Banner`, all set by the service.
  The three models are strict, except that `status` and `audience` also accept the text of a value. They
  require timezone-aware dates and store them in UTC, reject an end that is not after the start, and reject a
  message with `{ends_at}` when there is no end.
  The backend decides nothing from `kind` or `label` and only copies them to its outputs; the UI reads `kind`
  to recognize an evaluation.

### `backend/infrahub/license/service.py`

```python
class LicenseService(ABC):
    @abstractmethod
    def may_start(self) -> bool: ...                     # "may this process start"; no side effect
    @abstractmethod
    async def on_startup(self, db: InfrahubDatabase) -> None: ...   # API server and task worker only
    @abstractmethod
    async def status(self, db: InfrahubDatabase, now: datetime | None = None) -> LicenseStatus: ...
```

`LicenseServiceCommunity`: `True`, no-op, `not_required`. Containment helpers, each the only caller-facing
entry point:

- `license_allows_start(service) -> bool`: an exception, or an answer that is not a boolean, counts as allowed and is logged.
- `async run_license_startup(service, db) -> None`: an exception is logged, never raised.
- `LicenseStatusReader(service)` with `async read(db, now=None) -> LicenseStatus`: an exception, or an
  answer that is not a `LicenseStatus`, gives `LicenseStatus(status=UNKNOWN)`, logged the first time the
  reader meets each exception type or answer type. The API server builds one reader at startup and keeps it
  on `app.state`, so a failing service is not logged on every request.

Why three methods: the upgrade output has to know whether the agreement is accepted without writing to the
database, while the first API server or task worker started with `eval` records the evaluation start. A
pure `may_start` serves both; the write sits in `on_startup`.

### `backend/infrahub/license/startup.py` (new)

`ensure_license_allows_start(service)`: `if not license_allows_start(service)`, raise
`LicenseAgreementNotAcceptedError` (subclass of `infrahub.exceptions.Error`) whose message names
`LICENSE_AGREEMENT_ENV_VAR` and says the API servers and task workers do not start without an accepted
value. Both processes call it before they connect to the database (it reads only settings), and call
`run_license_startup(service, db)` inside a database session after `validate_graph_version`. Community
logs only a failing service; a replacing service logs its own status in `on_startup`.

### `backend/infrahub/license/reporting.py`

- `license_report_lines(may_start: bool, status: LicenseStatus | None) -> list[str]` for the upgrade:
  - may not start: `License agreement: not accepted in the settings of this command`, then
    `The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an accepted value.`
  - `not_required`: no lines.
  - `unknown`: `License: the status could not be determined. Check the logs.`
  - any other status: `License: <label, or the status when there is no label>`, then `Starts at <starts_at>` and `Ends at <ends_at>` when set, in
    ISO 8601.
  The variable name comes from `LICENSE_AGREEMENT_ENV_VAR`.
- `license_block(status) -> TelemetryLicenseData | None`: `None` for `not_required`; otherwise the status, the kind
  and the start and end as ISO 8601 text (or `None`).

### `backend/infrahub/config.py`

```python
LICENSE_SETTINGS_ENV_PREFIX = "INFRAHUB_LICENSE_"
class LicenseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=LICENSE_SETTINGS_ENV_PREFIX)
    agreement: str | None = Field(default=None, description=...)   # blank → None
LICENSE_AGREEMENT_ENV_VAR = f"{LICENSE_SETTINGS_ENV_PREFIX}AGREEMENT"
```

`Settings.license = Field(default_factory=LicenseSettings)`, a `ConfiguredSettings.license` property. The
top-level `Settings` reads an environment variable named after each section, so a bare `LICENSE` variable
would break loading: `Settings.settings_customise_sources` wraps the environment source so it never reads a
whole `license` section from the environment (the section still reads its own prefixed variables and the
`[license]` table of the settings file). Unit test with `LICENSE=MIT`. The description says Infrahub
Community ignores the value. The generated reference `docs/docs/reference/configuration.mdx` is
regenerated (`uv run invoke docs.generate`).

### Root save

- Root updates use a new `RootNodeUpdateQuery` with `SET n += $node_prop`, chosen through a `_update_query`
  class attribute on `StandardNode` (default `StandardNodeUpdateQuery`). A save of the Root node, such as
  the one the upgrade runs after each migration, therefore keeps a property the Root model does not
  declare, and `StandardNode.from_db` skips such a property on load. A replacing edition stores its own
  properties on the Root node, such as the evaluation start, with its own queries.
- The Root model declares no license property. No migration and no `GRAPH_VERSION` change.

### Dependencies and startup

- `backend/infrahub/workers/dependencies.py`: keep `build_license_service` (singleton, Community default)
  and `get_license_service()` (falls back to a stand-in whose `status` is `unknown` and whose start check
  allows when the service cannot be built).
- `backend/infrahub/server.py` `app_initialization`: `ensure_license_allows_start` before the database
  connection, then `await run_license_startup(service=license_service, db=dbs)` right after
  `validate_graph_version`, inside a database session. Remove `LicenseStatusHeaderMiddleware`.
- `backend/infrahub/workers/infrahub_async.py` `setup`: the same calls.
- An `infrahub` command never calls it.

### `GET /api/info`

`backend/infrahub/api/internal.py`: `InfoAPI.license: LicenseInfoAPI` (always present). `LicenseInfoAPI`:
`status: LicenseValidity`, `kind`, `label` (`str | None`), `starts_at`, `ends_at`
(`datetime | None`, start and end of the current evaluation or license, in UTC),
`banner: BannerAPI(audience: BannerAudience, message: str | None, link: BannerLinkAPI(label, href) | None)`
from the status the service gives. The endpoint gains `db` and the license
status reader of the process as dependencies; `get_current_user` already admits an anonymous caller when anonymous access is
on. Regenerate `schema/openapi.json` (`uv run invoke schema.generate-jsonschema`) and
`frontend/app/src/shared/api/rest/types.generated.ts` (`cd frontend/app && pnpm codegen`) in the same
commit; add `license` to the two frontend test mocks of `getAppInfo` so the frontend type check passes.

### `infrahub upgrade`

`backend/infrahub/cli/upgrade.py`: `_print_license_section(service, db)` after "Upgrade complete" and
before "Run 'infrahub upgrade'" in the check; calls `license_allows_start`, and reads the status through a
`LicenseStatusReader` only when allowed; output with `markup=False`. The section needs no error handling of
its own, because the helpers already report a failing service as allowed or `unknown`.

### Telemetry

`backend/infrahub/telemetry/models.py`: `TelemetryLicenseData(status: str, kind: str | None, starts_at: str | None,
ends_at: str | None)`; `TelemetryData.license:
TelemetryLicenseData | None = None`. The gatherer takes the license service and reads the status with the
database it already holds; the block is set only when `license_block` returns one. The payload serializer
drops a `None` license (`exclude_if` on the field), so Community snapshots are unchanged. `TELEMETRY_VERSION` unchanged. Docs: `docs/docs/faq/faq.mdx`,
`docs/docs/deploy-manage/run-observe/telemetry.mdx`, `dev/knowledge/backend/telemetry.md`.

### Compose and test containers

- `docker-compose.yml`: `uv run invoke release.gen-config-env --update-docker-file` (adds
  `INFRAHUB_LICENSE_AGREEMENT:` in place of `INFRAHUB_LICENSE_KEY:`).
- `development/docker-compose.yml`: same entry by hand.
- `python_testcontainers/infrahub_testcontainers/docker-compose.test.yml` and
  `docker-compose-cluster.test.yml`: `INFRAHUB_LICENSE_AGREEMENT: ${INFRAHUB_TESTING_LICENSE_AGREEMENT:-}`
  on every server and task-worker service (no default value). `container.py`: in the Enterprise branch,
  raise a clear error naming `INFRAHUB_TESTING_LICENSE_AGREEMENT` before any container starts when it is
  unset or blank; no default in the env map; the value is written into the generated `.env` file the same
  way as the other `INFRAHUB_TESTING_` values. Unit test of that check without Docker.

### Removed

Revert `pyproject.toml` and `uv.lock` to `develop` (`pyjwt[crypto]` was for stage 2 keys; no new
dependency). Delete `license/middleware.py`, `backend/tests/adapters/license.py` (or reduce it to a
replaceable service for tests), `tests/unit/license/test_middleware.py`, `test_notices.py`, every
`INFRAHUB_LICENSE_KEY` text (reporting, `dev/README.md`, `backend/AGENTS.md`), the license content, failure reasons, notice modes and enforcing release,
`tests/component/api/test_license_header.py`, `test_license_key_never_leaks.py`, the key setting, and
their tests. `test_license_startup_log.py` and the reporting tests are rewritten.

### Documentation

`dev/knowledge/backend/licensing.md` (rewrite for stage 1), the Root save in
`dev/knowledge/backend/database-schema.md`, the `backend/AGENTS.md` line about licensing (no
`INFRAHUB_LICENSE_KEY`), a towncrier fragment (`added`) through the `creating-changelog-entries` skill.

## Tests

- Unit: models invariants (enums from text, timezone-aware dates in UTC, end after start), containment
  helpers (an error or a non-boolean start answer counts as allowed; raising status → `unknown`), start
  check (no → error naming the variable), settings (prefix, blank → None, `LICENSE=MIT`), reporting lines
  and telemetry block per case, upgrade output per case with exit code zero, test-container check.
- Component (real database): a Root save keeps a property the model does not declare, also from a Root
  loaded before the property was written, and loading skips it; `/api/info` per status with a replaced
  service, anonymous access on and off; `/api/config` has no `license`; the API server refuses to start
  with a "no" service and otherwise runs the startup step once without reading the status; the task worker
  does the same; telemetry gatherer with a replaced service.
- The evaluation arithmetic, the record of the evaluation start and its concurrency are tested in the
  replacing edition.
- Telemetry: `TelemetryData.license` is left out of the dump when it is `None` (`exclude_if` on the field),
  because the checksum covers the dumped dictionary.

## Constitution check

`dev/constitution.md` (linked from `.specify/memory/constitution.md`): III — the REST contract
(`LicenseInfoAPI`) is defined in this plan before code and regenerated into the OpenAPI schema and frontend
types; query results go through a repository and query classes. IV — unit tests for pure logic, component
tests with a real database for the Root save and the endpoint. V — no new query. VI —
`/api/config` stays free of licensing; `/api/info` exposes only the status, the kind, the label, the dates and the banner. VII — the
stage 2 code is deleted rather than kept unused. No violation.

## Risks

- The private repository's CI runs test-container jobs with `INFRAHUB_TESTING_ENTERPRISE` and no
  `INFRAHUB_TESTING_LICENSE_AGREEMENT`; the new stop fails them once the submodule points at this change.
  That repository's CI has to set the variable before or in the same pull request as the submodule bump
  (a CI change approved there; reported to the coordinator, not done here).

- The `settings_customise_sources` wrapper changes how the top-level settings read the environment for the
  `license` key only.
