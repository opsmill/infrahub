# Implementation report: license agreement and evaluation, Community side

- **Spec dir**: `dev/specs/infp-472-license-agreement`
- **Base commit**: `a0b4acfb2c` · **Head**: `9ee7c9cd74` and the report commit
- **Status**: DONE

## Chunk ledger

| Chunk | Tasks | Outcome | Commit |
|---|---|---|---|
| 1. License model, service and setting | T001–T008 | 8 ✅ | `741b796324` |
| 2. License object on `GET /api/info` | T009–T011 | 3 ✅ | `cfb3c24003` |
| 3. Evaluation start on the Root node | T012–T015 | 4 ✅ | `624ce0c137` |
| 4. Startup step | T016–T018 | 3 ✅ | `7be6cca388` |
| 5. Upgrade output and telemetry | T019–T023 | 5 ✅ | `9e7a3f7505` |
| 6. Compose and test containers | T024–T026 | 3 ✅ | `a6dc1b8193` |
| 7. Docs, changelog, generated files | T027–T029 | 3 ✅ | `f00d3a6725` |
| Review fixes | — | 4 nits fixed | `9ee7c9cd74` |

Points the chunks raised:

- The bare `LICENSE` variable is removed from the environment source of the top-level settings in `settings_customise_sources`; wrapping the source did not work because pydantic-settings parses the value while it reads the source.
- `Timestamp(datetime)` ignores a `datetime`, so the evaluation start is stored as `Timestamp(at.isoformat()).to_string()`.
- The concurrency test of the evaluation start also passes without the node lock (20 × 20 runs), so it does not prove the lock is needed; the lock stays.
- `pnpm codegen` regenerates GraphQL types with an artifact `encryption` change from `develop`; the REST types come from `pnpm codegen:openapi`, and the unrelated GraphQL change was reverted.
- The test-container package writes the `.env` file before the Compose file, so a refused Enterprise stack writes nothing.
- The telemetry `license` key is left out with `exclude_if` (Pydantic 2.12), so Community payloads do not change.

## Tasks not completed

None.

## Local-pass evidence

| Test | Type | Command | Passed at | Environment | Pass line |
|---|---|---|---|---|---|
| `tests/unit/license/test_{models,status,service,settings}.py`, `tests/unit/workers/test_dependencies.py` | unit | `cd backend && uv run pytest tests/unit/license tests/unit/workers/test_dependencies.py -v` | 2026-12-03T23:27:49Z | n/a | `56 passed` |
| `tests/component/api/test_50_internals.py` (11 new or changed) | component | `cd backend && uv run pytest tests/component/api/test_50_internals.py -v` | 2026-12-03T23:35:33Z | testcontainers Neo4j | `23 passed` |
| `about-modal.test.tsx`, `account-menu.test.tsx` | frontend unit | `cd frontend/app && pnpm exec vitest run <files>` | 2026-12-03T23:33:16Z | Vitest browser mode with the host workaround | `Tests 9 passed (9)` |
| `tests/component/license/test_evaluation_start.py` (9) | component | `cd backend && uv run pytest tests/component/license/test_evaluation_start.py -v` | 2026-12-03T23:39:59Z | testcontainers Neo4j | `9 passed` |
| `tests/unit/license/test_startup.py` (10) | unit | `cd backend && uv run pytest tests/unit/license/test_startup.py -v` | 2026-12-03T23:54:17Z | n/a | `10 passed` |
| `tests/component/api/test_license_startup.py` (2) | component | `cd backend && uv run pytest tests/component/api/test_license_startup.py -v` | 2026-12-03T23:54:26Z | testcontainers Neo4j | `2 passed` |
| `tests/integration/workers/test_infrahubasync.py` (2 new) | integration | `cd backend && uv run pytest tests/integration/workers/test_infrahubasync.py -v` | 2026-12-03T23:55:05Z | testcontainers, Prefect | `6 passed` |
| `tests/unit/license/test_reporting.py`, `tests/unit/cli/test_upgrade_license.py` | unit | `cd backend && uv run pytest tests/unit/cli/test_upgrade_license.py tests/unit/license tests/unit/telemetry -v` | 2026-12-04T00:05:09Z | n/a | `176 passed` |
| `tests/component/telemetry/test_tasks.py` (3 new) | component | `cd backend && uv run pytest tests/component/telemetry/test_tasks.py -v` | 2026-12-04T00:05:23Z | testcontainers Neo4j | `15 passed` |
| `python_testcontainers/tests/test_container_license_agreement.py` (6) | unit | `cd python_testcontainers && uv run pytest --rootdir=. -c pyproject.toml -v tests/test_container_license_agreement.py` | 2026-12-04T00:20:23Z | n/a | `6 passed` |

## Review findings

Review mode: command (/code-review)

| Severity | File | Summary | Outcome |
|---|---|---|---|
| low | `python_testcontainers/infrahub_testcontainers/container.py` | A license value set for one stack carried over to later stacks of the process | fixed |
| low | `backend/infrahub/core/query/standard_node.py` | Root saves no longer remove undeclared properties | documented in `database-schema.md` |
| low | `backend/tests/helpers/log.py` | Unused log capture helper | fixed |
| low | `backend/infrahub/api/internal.py` | `/api/info` reads the state on every call | documented for replacing services in `licensing.md` |

## Autonomous decisions

- The state `unknown` reports a failed license service; the design lists four states.
- The start question is split in `may_start` (no side effect) and `on_startup`, so `infrahub upgrade` never writes the evaluation start.
- The 30-day arithmetic and the Root record are Community helpers; a replacing service decides when to call them.
- Root updates use `SET n += $node_prop` and never write the evaluation start, so a stale whole-node save cannot clear it.
- The startup error names the variable and has no link: which agreement it links is not decided.

## Suggested next steps

Push, update draft #10872, review it with `reviewing-pull-requests`, watch CI. The private repository's CI has to set `INFRAHUB_TESTING_LICENSE_AGREEMENT` before its submodule moves to this change.

## Erratum (2026-12-08)

- On 2026-12-07 the 30-day arithmetic, the Root record, the accepted values, the banner rule and the
  startup log line moved to the replacing edition, and the license object became generic. See
  [plan.md](plan.md) for the current design.
- These tests in the evidence table are no longer on the branch: `tests/unit/license/test_status.py` and
  `tests/component/license/test_evaluation_start.py`. The Root save part of the latter is now
  `backend/tests/component/core/test_root.py`. The other listed files were rewritten for the generic
  license object, so their counts differ.
