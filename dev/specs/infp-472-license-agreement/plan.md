# Implementation Plan: License agreement and evaluation, Community side

**Spec**: [spec.md](spec.md) · **Source**: [design doc](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357) · **Branch**: `ds-licensing-8-polish` (draft #10872, base `develop`)

## Summary

Reduce the license-key draft on this branch to stage 1: four states plus `unknown`, a replaceable license
service with a side-effect-free start check, a startup step, and a state query, the
`INFRAHUB_LICENSE_AGREEMENT` setting, an optional evaluation start on the Root node with a set-if-empty
query, the license object on `/api/info`, the upgrade lines, the telemetry block, Compose entries and the
test-container mapping. The stage 2 code (license content, failure reasons, notice modes, response header,
`INFRAHUB_LICENSE_KEY`) is deleted; it stays in the branch history at `63ba372f2f`.

## Technical context

Python 3.14, FastAPI, Pydantic 2, pydantic-settings 2.14, Neo4j. Tests: pytest unit (`backend/tests/unit`),
component with a real database through testcontainers (`backend/tests/component`). No new dependency, no
GraphQL change, no CI change.

## Design

### `backend/infrahub/license/models.py`

- `LicenseState(StrEnum)`: `NOT_REQUIRED`, `AGREEMENT_ACCEPTED`, `EVALUATION`, `EVALUATION_ENDED`, `UNKNOWN`.
- `AcceptedValue(StrEnum)`: `EVAL = "eval"`, `YES = "yes"`.
- `BannerAudience(StrEnum)`: `NONE`, `ALL_USERS`. `Banner` frozen dataclass: `audience`, `dismissible`.
- `LicenseStatus` frozen dataclass: `state`, `accepted: AcceptedValue | None`,
  `evaluation_starts_at: datetime | None`, `evaluation_ends_at: datetime | None`,
  `days_remaining: int | None`, `days_since_end: int | None`. `__post_init__` enforces the fields each
  state carries (an exhaustive `match`) and timezone-aware UTC datetimes:
  - `not_required`, `unknown`: nothing set;
  - `agreement_accepted`: `accepted` only;
  - `evaluation`: `accepted`, both dates, `days_remaining`;
  - `evaluation_ended`: `accepted`, both dates, `days_since_end`.

### `backend/infrahub/license/status.py`

- `EVALUATION_PERIOD = timedelta(days=30)`.
- `evaluation_status(started_at: datetime, now: datetime) -> LicenseStatus`: ends at start + 30 days;
  before the end `evaluation` with `ceil((end - now) / 1 day)` days left; from the end `evaluation_ended`
  with `floor((now - end) / 1 day)` days since. Accepted value `eval`. A replacing service calls it.
- `banner_for(status) -> Banner`: exhaustive `match`; `evaluation_ended` → `ALL_USERS`, not dismissible;
  every other state → `NONE`, not dismissible.

Contract for a replacing service, stated in `licensing.md`: with `eval` accepted and no start recorded
yet, report `evaluation_status(started_at=now, now=now)` and write nothing outside `on_startup`. The plan
puts the 30-day arithmetic and the Root record in Community as helpers that a replacing service calls; the
rules that decide when to call them stay in the replacing edition (the design doc places both there; this
only moves shared, edition-neutral code).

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

- `license_allows_start(service) -> bool`: an exception counts as allowed, logged with `log.exception`.
- `async run_license_startup(service, db) -> None`: an exception is logged, never raised.
- `async read_license_status(service, db, now=None) -> LicenseStatus`: an exception gives
  `LicenseStatus(state=UNKNOWN)`, logged once per exception type (the existing `_reported_failure_types`).

Why three methods: the upgrade output has to know whether the agreement is accepted without writing to the
database, while the first API server or task worker started with `eval` records the evaluation start. A
pure `may_start` serves both; the write sits in `on_startup`.

### `backend/infrahub/license/startup.py` (new)

`async apply_license_at_startup(service, db) -> None`, called by both processes:

The start check runs before the process connects to the database (it reads only settings), and steps 2–3
run inside a database session after `validate_graph_version`.

1. `if not license_allows_start(service)`: raise `LicenseAgreementNotAcceptedError` (subclass of
   `infrahub.exceptions.Error`) whose message names `LICENSE_AGREEMENT_ENV_VAR` and says the API servers and
   task workers do not start without an accepted value.
2. `await run_license_startup(service, db)`.
3. `log_license_state(status=await read_license_status(service, db))`: one line, INFO, WARNING for
   `evaluation_ended`, ERROR for `unknown`, fields `license_state`, `license_accepted`, and the evaluation
   dates and day counts when set.

### `backend/infrahub/license/reporting.py`

- `log_license_state(status)` (above).
- `license_report_lines(may_start: bool, status: LicenseStatus | None) -> list[str]` for the upgrade:
  - may not start: `License agreement: not accepted in the settings of this command`, then
    `  The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an accepted value.`
  - `not_required`: no lines.
  - `agreement_accepted`: `License agreement: accepted (yes) in the settings of this command`.
  - `evaluation`: accepted line with `(eval)`, then `  Evaluation ends on <last day>, N day(s) left.`
  - `evaluation_ended`: accepted line, then `  Evaluation ended on <last day>, N day(s) ago. Every user views a banner.`
  - `unknown`: `License: state could not be determined. Check the server logs.`
  The variable name comes from `LICENSE_AGREEMENT_ENV_VAR`. "Last day" is the day of the last covered
  instant (`ends_at - 1 µs`).
- `license_block(status) -> TelemetryLicenseData | None`: `None` for `not_required`; otherwise state,
  accepted value, evaluation start and end as ISO 8601 text (or `None`).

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

### Evaluation start on the Root node

- `backend/infrahub/core/root.py`: `evaluation_started_at: str | None = Field(None, description=...)`.
  `StandardNode.to_db` writes `None` as `NULL`, and `from_db` reads `NULL` and a missing property as `None`,
  so no migration (a stored Root without the property reads as `None`; existing component test proves it).
- `backend/infrahub/license/evaluation.py`: query classes (Query pattern, text built in `__init__`) and
  `EvaluationStartRepository(db)` with `async record(at: datetime) -> datetime` and
  `async get() -> datetime | None`. The record query:

  ```cypher
  MATCH (root:Root)
  SET root._license_lock = true
  REMOVE root._license_lock
  WITH root
  SET root.evaluation_started_at = CASE
      WHEN root.evaluation_started_at IS NULL OR root.evaluation_started_at = $null_value THEN $started_at
      ELSE root.evaluation_started_at END
  RETURN root.evaluation_started_at AS started_at
  ```

  The dummy write takes the node's write lock before the read, so two concurrent transactions store one
  value. Times are stored with `Timestamp(...).to_string()` and parsed back to UTC datetimes.
- Whole-node saves never write the value: `Root._exclude_attrs` adds `evaluation_started_at` (so `to_db`
  leaves it out) and Root updates use a new `RootNodeUpdateQuery` with `SET n += $node_prop`, chosen through
  a `_update_query` class attribute on `StandardNode` (default `StandardNodeUpdateQuery`). A Root node loaded
  before the start was recorded therefore cannot clear it when the upgrade saves it after a migration.
- No migration and no `GRAPH_VERSION` change.

### Dependencies and startup

- `backend/infrahub/workers/dependencies.py`: keep `build_license_service` (singleton, Community default)
  and `get_license_service()` (falls back to a stand-in whose `status` is `unknown` and whose start check
  allows when the service cannot be built).
- `backend/infrahub/server.py` `app_initialization`: replace the startup log with
  `await apply_license_at_startup(service=get_license_service(), db=dbs)` right after
  `validate_graph_version`, inside a database session. Remove `LicenseStatusHeaderMiddleware`.
- `backend/infrahub/workers/infrahub_async.py` `setup`: the same call after `validate_graph_version`.
- An `infrahub` command never calls it.

### `GET /api/info`

`backend/infrahub/api/internal.py`: `InfoAPI.license: LicenseInfoAPI` (always present). `LicenseInfoAPI`:
`state: LicenseState`, `accepted: AcceptedValue | None`, `starts_at`, `ends_at`
(`datetime | None`, start and end of the evaluation), `days_remaining`, `days_since_end`,
`banner: BannerAPI(audience: BannerAudience, dismissible: bool)`. The endpoint gains `db` and the license
service as dependencies; `get_current_user` already admits an anonymous caller when anonymous access is
on. Regenerate `schema/openapi.json` (`uv run invoke schema.generate-jsonschema`) and
`frontend/app/src/shared/api/rest/types.generated.ts` (`cd frontend/app && pnpm codegen`) in the same
commit; add `license` to the two frontend test mocks of `getAppInfo` so the frontend type check passes.

### `infrahub upgrade`

`backend/infrahub/cli/upgrade.py`: `_print_license_section(service, db)` after "Upgrade complete" and
before "Run 'infrahub upgrade'" in the check; calls `license_allows_start`, and `read_license_status` only
when allowed; any exception is logged and the section skipped; output with `markup=False`.

### Telemetry

`backend/infrahub/telemetry/models.py`: `TelemetryLicenseData(state: str, accepted: str | None,
evaluation_starts_at: str | None, evaluation_ends_at: str | None)`; `TelemetryData.license:
TelemetryLicenseData | None = None`. The gatherer takes the license service and reads the status with the
database it already holds; the block is set only when `license_block` returns one. The payload serializer
drops a `None` license so Community snapshots are unchanged (check how `model_dump` is called; use
`exclude` for that one key if needed). `TELEMETRY_VERSION` unchanged. Docs: `docs/docs/faq/faq.mdx`,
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

`dev/knowledge/backend/licensing.md` (rewrite for stage 1), Root value in
`dev/knowledge/backend/database-schema.md`, the `backend/AGENTS.md` line about licensing (no
`INFRAHUB_LICENSE_KEY`), a towncrier fragment (`added`) through the `creating-changelog-entries` skill.

## Tests

- Unit: models invariants, `evaluation_status` (start, 1 s before day 30, day 30, day 31), `banner_for`
  each state, containment helpers, startup step (no → error naming the variable; raising start check →
  starts; raising status → `unknown`), settings (prefix, blank → None, `LICENSE=MIT`), reporting lines and
  telemetry block per state, upgrade output per case with exit code zero, test-container check.
- Component (real database): repository record/get, concurrent record (`asyncio.gather` of two records in
  separate sessions), `NULL` text counts as empty, a Root save keeps the value, a Root stored without the
  property reads `None`; `/api/info` per state with a replaced service, anonymous access on and off;
  `/api/config` has no `license`; API server startup refuses with a "no" service; the task worker setup
  refuses with a "no" service; telemetry gatherer with a replaced service; worker setup logs the license line
  (existing helper test class). The concurrency test runs several records at once in separate sessions and
  repeats, asserting one stored value each time.
- Telemetry: the payload is dumped with `model_dump(mode="json", exclude_none=...)` only for the `license`
  key (`exclude={"license"}` when it is `None`), because the checksum covers the dumped dictionary.

## Constitution check

`dev/constitution.md` (linked from `.specify/memory/constitution.md`): III — the REST contract
(`LicenseInfoAPI`) is defined in this plan before code and regenerated into the OpenAPI schema and frontend
types; query results go through a repository and query classes. IV — unit tests for pure logic, component
tests with a real database for the Root value and the endpoint. V — one single-node query, no N+1. VI —
`/api/config` stays free of licensing; `/api/info` exposes only the state and evaluation dates. VII — the
stage 2 code is deleted rather than kept unused. No violation.

## Risks

- `opsmill/infrahub-private` CI runs test-container jobs with `INFRAHUB_TESTING_ENTERPRISE` and no
  `INFRAHUB_TESTING_LICENSE_AGREEMENT`; the new stop fails them once the submodule points at this change.
  That repository's CI has to set the variable before or in the same pull request as the submodule bump
  (a CI change approved there; reported to the coordinator, not done here).

- The `settings_customise_sources` wrapper changes how the top-level settings read the environment for the
  `license` key only.
