# Tasks: License agreement and evaluation, Community side

> **Design change of 2026-12-07**: the accepted values, the evaluation arithmetic, the record of the evaluation
> start, the banner rule and the per-state startup log line moved to the replacing edition, and the license
> object became generic (`status`, `kind`, `label`, dates, banner text). This record is
> kept as written; where it describes them in Community, [plan.md](plan.md) and [spec.md](spec.md) state the current design.

**Input**: [spec.md](spec.md), [plan.md](plan.md)
**Tests**: required by the spec (SC-001). Every new test must be run and seen to pass.

Format: `[ID] [P?] [Story] Description`. Commit each phase by path (`/usr/bin/git add <paths>`), never `git add -A`.

## Phase 1: Foundational — license model, service and setting

- [X] T001 Delete the stage 2 code: revert `pyproject.toml` and `uv.lock` to `origin/develop` (`/usr/bin/git checkout origin/develop -- pyproject.toml uv.lock`, then `uv sync --all-groups`), `backend/infrahub/license/middleware.py`, its registration in `backend/infrahub/server.py`, `backend/tests/unit/license/test_middleware.py`, `backend/tests/unit/license/test_notices.py`, `backend/tests/component/api/test_license_header.py`, `backend/tests/component/api/test_license_key_never_leaks.py`
- [X] T002 Rewrite `backend/infrahub/license/models.py`: `LicenseState` (five values), `AcceptedValue`, `BannerAudience`, `Banner`, `LicenseStatus` with per-state invariants (plan § models)
- [X] T003 Rewrite `backend/infrahub/license/status.py`: `EVALUATION_PERIOD`, `evaluation_status`, `banner_for` (test also `evaluation_status(started_at=now, now=now)` → 30 days left)
- [X] T004 Rewrite `backend/infrahub/license/service.py`: `LicenseService` (`may_start`, `on_startup`, `status`), `LicenseServiceCommunity`, the stand-in for a service that cannot be built, and the containment helpers `license_allows_start`, `run_license_startup`, `LicenseStatusReader`
- [X] T005 `backend/infrahub/config.py`: `LicenseSettings` with `agreement`, `LICENSE_SETTINGS_ENV_PREFIX`, `LICENSE_AGREEMENT_ENV_VAR`, `Settings.license`, `ConfiguredSettings.license`, the environment-source wrapper so a bare `LICENSE` variable is ignored
- [X] T006 `backend/infrahub/workers/dependencies.py`: keep `build_license_service`/`get_license_service`, adapted to the new stand-in
- [X] T007 [P] Unit tests: rewrite `backend/tests/unit/license/test_models.py`, `test_status.py` (start, 1 s before day 30, day 30, day 31; banner per state), `test_service.py` (containment of each method), `test_settings.py` (prefix, blank → None, `LICENSE=MIT` loads), and `backend/tests/unit/workers/test_dependencies.py` cases for the license service; update `backend/tests/unit/conftest.py` fixture if the failure record changes
- [X] T008 Remove or reduce what still imports removed names (`backend/infrahub/license/reporting.py` to a compiling minimum, `backend/infrahub/cli/upgrade.py`, `backend/infrahub/server.py`, `backend/infrahub/workers/infrahub_async.py`, `backend/tests/adapters/license.py`) so the backend imports; full behaviour comes in later phases

## Phase 2: User Story 2 — license object on `GET /api/info` (frontend waits on this)

- [X] T009 [US2] `backend/infrahub/api/internal.py`: `LicenseInfoAPI`, `BannerAPI`, `InfoAPI.license`, endpoint reads the status through the `LicenseStatusReader` of the process with `db`
- [X] T010 [US2] Regenerate `schema/openapi.json` and `frontend/app/src/shared/api/rest/types.generated.ts`; add `license` to the `getAppInfo` mocks in `frontend/app/src/entities/config/ui/about-modal.test.tsx` and `frontend/app/src/entities/user-profile/ui/account-menu.test.tsx`
- [X] T011 [US2] Component tests in `backend/tests/component/api/test_50_internals.py` (or a new `test_info_license.py`): each state through a replaced service (`use_license_service` fixture in `backend/tests/component/conftest.py`), anonymous caller with anonymous access on, refused with it off, a raising service gives `unknown`, `/api/config` has no license key; unit tests in `backend/tests/unit/api/test_internal_license.py` rewritten or removed

## Phase 3: User Story 3 — evaluation start on the Root node

- [X] T012 [US3] `backend/infrahub/core/root.py`: `evaluation_started_at: str | None`, excluded from `to_db`; `StandardNode._update_query` class attribute (default `StandardNodeUpdateQuery`) used by `update()`; `RootNodeUpdateQuery` (`SET n += $node_prop`) in `backend/infrahub/core/query/standard_node.py` set on Root
- [X] T013 [US3] `backend/infrahub/license/evaluation.py`: query classes and `EvaluationStartRepository` (`record`, `get`), set-if-empty with the node write lock
- [X] T014 [US3] Component tests `backend/tests/component/license/test_evaluation_start.py`: empty → stored; second record keeps first; `NULL` text counts as empty; two concurrent records store one value; Root whole save keeps the value; a Root stored without the property reads `None`; `reset_deployment_id` keeps it
- [X] T015 [US3] [P] `dev/knowledge/backend/database-schema.md`: the Root value

## Phase 4: User Story 1 — startup step

- [X] T016 [US1] `backend/infrahub/license/startup.py`: `LicenseAgreementNotAcceptedError`, `apply_license_at_startup`; `backend/infrahub/license/reporting.py`: `log_license_state(status)`
- [X] T017 [US1] Call it in (start check before the database connection, the rest after `validate_graph_version`) `backend/infrahub/server.py` `app_initialization` and in `backend/infrahub/workers/infrahub_async.py` `setup`, inside a database session after `validate_graph_version`
- [X] T018 [US1] Unit tests `backend/tests/unit/license/test_startup.py` (no → error naming the variable; raising start check → starts and logs; raising startup step → logs; one state line per state); component test `backend/tests/component/api/test_license_startup.py` replacing `test_license_startup_log.py` (API server with a "no" service refuses; Community logs `not_required`); worker tests: setup logs the license line, and setup refuses with a "no" service (`backend/tests/integration/workers/test_infrahubasync.py`, `backend/tests/helpers/test_worker.py`, or a unit test of the worker setup step)

## Phase 5: User Story 4 — upgrade output and telemetry

- [X] T019 [US4] `backend/infrahub/license/reporting.py`: `license_report_lines`, `license_block`; `backend/infrahub/cli/upgrade.py`: `_print_license_section(service, db)`
- [X] T020 [US4] Unit tests: `backend/tests/unit/license/test_reporting.py` rewritten; component test `backend/tests/component/cli/test_upgrade_check_license.py` (the section of `--check` after the branch report, the status not read when the start is refused, a failing service reported as unknown)
- [X] T021 [US4] `backend/infrahub/telemetry/models.py` `TelemetryLicenseData` and `TelemetryData.license`; `backend/infrahub/telemetry/tasks.py` gatherer takes the license service; Community payload keeps no `license` key; `TELEMETRY_VERSION` unchanged
- [X] T022 [US4] Telemetry tests in `backend/tests/component/telemetry/test_tasks.py` (Community: no key; replaced service: block with text dates, ints only)
- [X] T023 [US4] [P] Docs: `docs/docs/faq/faq.mdx`, `docs/docs/deploy-manage/run-observe/telemetry.mdx`, `dev/knowledge/backend/telemetry.md`

## Phase 6: User Story 5 — Compose and test containers

- [X] T024 [US5] `docker-compose.yml` via `uv run invoke release.gen-config-env --update-docker-file`; `development/docker-compose.yml` by hand
- [X] T025 [US5] `python_testcontainers/infrahub_testcontainers/docker-compose.test.yml` and `docker-compose-cluster.test.yml`: `INFRAHUB_LICENSE_AGREEMENT: ${INFRAHUB_TESTING_LICENSE_AGREEMENT:-}` on every server and task-worker service; `container.py`: stop in Enterprise mode when the value is missing or blank
- [X] T026 [US5] Unit test of the check under `python_testcontainers/tests/` (or the package's existing test location), no Docker needed

## Phase 7: Polish

- [X] T027 `dev/knowledge/backend/licensing.md` rewritten for stage 1; `backend/AGENTS.md` licensing line; `dev/README.md` index entry still correct
- [X] T028 Changelog fragment through the `creating-changelog-entries` skill; run Vale on it
- [X] T029 `uv run invoke docs.generate` (configuration reference), `uv run invoke format`, `uv run invoke lint`, `uv run invoke docs.validate`; grep for `INFRAHUB_LICENSE_KEY`, `LicenseFailureReason`, `NoticeMode` and remove leftovers

## Dependencies

Phase 1 blocks all. Phase 2 next (frontend waits). Phases 3–6 follow in order (Phase 4 uses Phase 3 only through the service interface). Phase 7 last.
