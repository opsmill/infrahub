<!-- markdownlint-disable MD013 -->
# Infrahub e2e suite (pytest-playwright + infrahub-testcontainers)

This is the Python e2e suite that replaced the legacy TypeScript Playwright
suite (formerly `frontend/app/tests/e2e/`, removed once this suite reached
parity). It drives the same browser flows with
[`pytest-playwright`](https://playwright.dev/python/docs/test-runners) but:

- spins up Infrahub with **infrahub-testcontainers** instead of
  `invoke dev.start dev.load-infra-schema dev.load-infra-data
  dev.infra-git-import dev.infra-git-create`, and
- loads the dataset through **composable pytest fixtures**, so every test
  declares exactly the data it needs.

This suite runs in CI as the `E2E-testing-pytest-playwright` job. The legacy
TypeScript job (`E2E-testing-playwright`) ran side by side until parity was
reached and has since been removed.

## Running

```bash
# Default: infrahub-testcontainers boots a fresh stack and the fixtures load data.
# Requires a local image: `uv run invoke dev.build`, then point testcontainers at it.
INFRAHUB_TESTING_IMAGE_VER=local INFRAHUB_TESTING_DOCKER_PULL=false \
  uv run pytest -c tests/e2e/pytest.ini tests/e2e

# Headed / debugging
INFRAHUB_TESTING_IMAGE_VER=local INFRAHUB_TESTING_DOCKER_PULL=false \
  uv run pytest -c tests/e2e/pytest.ini tests/e2e --headed --browser chromium

# Against an already-running, already-provisioned Infrahub (e.g. one started
# the old way with `invoke dev.start dev.load-infra-*`). Start that stack with
# INFRAHUB_ALLOW_ANONYMOUS_ACCESS=true on an empty database: the suite reads
# data without logging in and uses the "Anonymous User" role. The container is NOT
# booted and the data fixtures become no-ops. The repo-dependent specs
# (artifacts, proposed-changes, CoreGraphQLQuery, breadcrumb) additionally
# require `invoke dev.infra-git-import dev.infra-git-create`, since the no-op
# demo_edge_repo fixture will not register the repository for you.
INFRAHUB_ADDRESS=http://localhost:8000 \
  uv run pytest -c tests/e2e/pytest.ini tests/e2e
```

`-c tests/e2e/pytest.ini` is required: it isolates this suite from the root
`pyproject.toml` pytest config (coverage, xdist, asyncio-auto, global timeout).

Run **single-process** (no `pytest -n`): the Infrahub stack is a session-scoped
fixture, so each `pytest-xdist` worker would boot its own container. The legacy
TS suite ran 4 workers against one shared server; the equivalent here is one
process driving one stack.

### Local verification

Build the image under a custom tag (so it can't clash with other local work that
uses the default `:local` tag) and point the suite at it:

```bash
INFRAHUB_IMAGE_VER=e2e-pytest uv run invoke dev.build
INFRAHUB_TESTING_IMAGE_VER=e2e-pytest INFRAHUB_TESTING_DOCKER_PULL=false \
  uv run pytest -c tests/e2e/pytest.ini tests/e2e/<domain>
```

CI builds and uses its own `local-<runner>-<sha>` tag.

The stack runs the message bus on its Valkey `cache` service and has no
RabbitMQ, so it needs an Infrahub image that contains the Redis message bus
driver.

### Response-delay mode

Set `INFRAHUB_TESTING_RESPONSE_DELAY=1` to add a deliberate 1s delay to every
GraphQL request, surfacing UI loading-state races — parity with what the
legacy TS suite's CI job did. In CI it is applied to the main pytest run only on
PRs that touch `tests/e2e/**` (gated on the `e2e_pytest_tests` files-changed
output); locally:

```bash
INFRAHUB_TESTING_IMAGE_VER=e2e-pytest INFRAHUB_TESTING_DOCKER_PULL=false \
  INFRAHUB_TESTING_RESPONSE_DELAY=1 \
  uv run pytest -c tests/e2e/pytest.ini tests/e2e
```

A delay active during the demo-data load (thousands of mutations) would blow the
CI budget. So the suite uses a separate signal, `INFRAHUB_TESTING_RESPONSE_DELAY`,
and the `response_delay_enabled` fixture loads the full dataset first, then enables
the delay at runtime: `InfrahubDockerCompose.set_server_response_delay` POSTs to
the `/api/response-delay` endpoint, which broadcasts the value over the message bus
to every API worker process across the server replicas (no restart), and then
verifies with timed GraphQL probes that the delay is active. Do **not** set
`INFRAHUB_MISC_RESPONSE_DELAY` directly — that slows the boot-time data load. The
`expect` timeout also widens to 60s for delay runs.

## Architecture

```
tests/e2e/
  pytest.ini          # dedicated config (browser, artifacts, junit, maxfail)
  conftest.py         # stack + client + data fixtures + auth + role pages
  constants.py        # credentials, admin token, base-schema file list
  helpers.py          # login(), generate_random_branch_name(), BranchAPI, Deadline
  data/               # the demo dataset as composable async-SDK fixtures
                      # (one module per slice + parity dump tool, see below)
  test_login.py       # ported login.spec.ts
  branches/           # ported branches/*.spec.ts
  objects/            # ported objects/**/*.spec.ts
```

The suite lives at the repo root (`tests/e2e/`) and **not** under
`backend/tests/` on purpose: `backend/tests/conftest.py` has autouse session
fixtures that start an in-process backend, which we must not inherit.

### Fixture catalog

The harness is fully **async**: pytest-playwright-asyncio drives the browser,
the async Infrahub SDK client (`InfrahubClient`) loads the data, and
pytest-asyncio hosts everything on ONE session-scoped event loop (playwright
objects and httpx clients are loop-bound, so fixtures and tests must share the
loop — configured in pytest.ini). Two consequences worth knowing:
`request.getfixturevalue` does not work for async fixtures (lazy lookups are
expressed as direct dependencies or env-conditional fixture definitions — see
`response_delay_enabled`), and blocking calls inside async code stall the
loop (use `await asyncio.sleep`, never `time.sleep`). No external script or
`infrahubctl` subprocess is involved: the dataset is loaded by the composable
slices in `tests/e2e/data/`.

| Fixture | Scope | Replaces | Notes |
|---|---|---|---|
| `infrahub_app` / `infrahub_address` | session | `invoke dev.start` | One stack for the whole session. Honors `INFRAHUB_ADDRESS` if set. |
| `infrahub_client` | session | — | Admin async `InfrahubClient` (all SDK calls are awaited). |
| `schema_base` | session | `invoke dev.load-infra-schema` (schema) | Loads all `models/base/*.yml` as one set. |
| `infrastructure_menu` | session | `invoke dev.load-infra-schema` (menu) | Loads `models/base_menu.yml` via the SDK `MenuFile` (what `infrahubctl menu load` calls). |
| `infrastructure_data` | session | `invoke dev.load-infra-data` | The full demo dataset (medium profile: 5 sites, 6 devices/site, BGP mesh, 3 scenario branches) via the `tests/e2e/data/` SDK slices — parity with `models/infrastructure_edge.py` proven by a structural dump diff (`data/parity.py`). |
| `data_rbac` / `data_locations` / `data_org_registry` / `data_profiles_groups` / `data_ipam_pools` / `data_patch_template` / `data_sites` / `data_topology` / `data_scenario_branches` | session | — | The individual dataset slices (each returns a typed handle, see `data/handles.py`); tests can depend on just the slice they need. |
| `infrastructure_data_monolith` | session | — | The legacy `infrahubctl run models/infrastructure_edge.py` loader, kept ONLY as the reference for the parity dump (`INFRAHUB_E2E_PARITY=monolith`). |
| `demo_edge_repo` | session | `invoke dev.infra-git-import dev.infra-git-create` | Registers + syncs the `demo-edge` repo via the SDK `GitRepo` helper. |
| `check_device_instances` | session | — | Waits until the `demo-edge` import has run the `check_device` check definition on `main` for every member of its `core_router` target group, so a branch cut afterwards starts with a check instance for each member. Depends on `demo_edge_repo`. |
| `demo_edge_copy_location` | session | — | Location of an unregistered copy of the `demo-edge` fixture repository, for specs that register a repository through the UI. Falls back to the public GitHub repository against an externally provisioned stack. |
| `branch_api` | function | `tests/e2e/utils/graphql.ts` | Create/merge/delete throwaway branches via the API. |
| `page` | function | anonymous Playwright page | Unauthenticated; base URL points at the stack. |
| `admin_page` / `read_write_page` / `read_only_page` | function | `test.use({ storageState })` | Logged-in pages; storage states are built once per role by `login()` (port of `auth.setup.ts`). The read-write/read-only roles need only the `data_rbac` slice (their accounts), not the full dataset. |

#### Dataset slices and parity (`tests/e2e/data/`)

The monolithic `models/infrastructure_edge.py` load is decomposed into
session-scoped async-SDK fixtures, one module per slice, wired as pytest
plugins from `conftest.py`. Slice DAG: `rbac` / `locations` / `org_registry` /
`profiles_groups` / `ipam_pools` / `patch_template` (leaves) → `sites` →
`topology` → `scenario_branches` (terminal — requesting it loads everything).
Each fixture returns a frozen handle of name→id maps replacing the script's
in-process `client.store` state; every slice is idempotent and no-ops in
pre-provisioned (`INFRAHUB_ADDRESS`) mode.

Known, deliberate deviations from the script (all parity-diff verified):

- the `ord1-add-upstream` and `jfk1-update-edge-ips` scenario branches are
  dropped (no test references them); their resource-pool consumption is
  replayed on main so deterministic allocations (e.g. `203.111.0.248/29`)
  hold — the two ballast prefixes are visible on main,
- circuit ids are deterministic (md5 of the script's seed string) instead of
  `PYTHONHASHSEED`-salted `hash()`.

To re-check parity after changing a slice (or the script), dump both modes
and diff (see `data/parity.py` for the exact commands):
`INFRAHUB_E2E_PARITY=monolith|fixtures uv run pytest -c tests/e2e/pytest.ini
tests/e2e/data/test_parity_dump.py`.

A test depends only on the fixtures it needs:

- `merge-branch` needs no demo data → uses `branch_api` + `admin_page` only.
- `login` (token refresh / initial-page redirect) needs the tag `blue` and the
  `atl1-delete-upstream` branch → depends on `infrastructure_data`.
- `object-list` needs tags/groups/devices → depends on `infrastructure_data`.

## Porting a TypeScript spec — recipe

1. **Locate the data dependency** (see taxonomy below) and pick the fixtures.
   Self-contained spec → `branch_api` + a role page. Needs demo objects →
   add `infrastructure_data`. Needs the repo/artifacts → add `demo_edge_repo`.
2. **Pick the page**: `test.use({ storageState: ADMIN })` → `admin_page`;
   READ_WRITE → `read_write_page`; READ_ONLY → `read_only_page`; no
   `storageState` → the default `page`.
3. **Translate the calls** (Playwright TS → Python):

   | TypeScript | Python (async) |
   |---|---|
   | `page.getByRole("button", { name: "x", exact: true })` | `page.get_by_role("button", name="x", exact=True)` |
   | `page.getByText("x")` / `getByLabel` / `getByTestId` | `page.get_by_text("x")` / `get_by_label` / `get_by_test_id` |
   | `page.locator("#id")` | `page.locator("#id")` |
   | `await page.goto(...)` / actions / value queries | `await page.goto(...)` — every action and value-returning query is awaited |
   | `await expect(loc).toBeVisible()` | `await expect(loc).to_be_visible()` |
   | `.not.toBeVisible()` / `.toBeDisabled()` / `.toContainText()` | `.not_to_be_visible()` / `.to_be_disabled()` / `.to_contain_text()` |
   | `loc.first()` | `loc.first` (builders are NOT awaited) |
   | `page.route(url, async route => …)` | `await page.route(url, handler)` (`async def` handler) |
   | `route.fetch()` / `route.fulfill({json})` / `route.fallback()` | `await route.fetch()` / `await route.fulfill(json=…)` / `await route.fallback()` |
   | `context.waitForEvent("page")` | `async with context.expect_page() as info: …; await info.value` |
   | `{ timeout: 5*60*1000 }` | `to_be_visible(timeout=5 * 60 * 1000)` |
   | `createBranchAPI(request, name)` | `await branch_api.create(name)` |

4. **Branch lifecycle**: replace `beforeAll`/`afterAll` branch create/delete
   with a function-scoped fixture (see `TestObjectList.branch_name`).
5. **Naming**: one `Test…` class per `test.describe`, one `test_…` method per
   `test(...)`. Keep `test.step` blocks as inline comments.
6. Run `uv run ruff check tests/e2e && uv run ruff format tests/e2e`, then the spec.

### Gotcha: serial specs (`test.describe.configure({ mode: "serial" })`)

pytest's default collection runs tests in definition order, but that order is
**not contractual**: parametrized higher-scope fixtures regroup tests (e.g. a
second `--browser` option parametrizes the session-scoped `browser_name` and
reshuffles every class), and pytest-randomly / pytest-xdist break it outright.
So prefer not to depend on one test's side effects in another. Make each test
self-contained: create the branches/objects it needs in its own fixture (or
inline via `branch_api`) and clean them up in a `finally`/fixture teardown. A
legacy setup-only "test" (no assertions, just `createBranchAPI`) becomes inline
setup rather than a separate test. Where a port keeps a legacy serial chain
(documented per-file), it relies on definition-order collection: the suite must
run single-process, single-browser, without random ordering.

### Gotcha: regex locators (`get_by_role(name=re.compile(...))`)

Playwright serializes a regex name matcher into a `/.../`-delimited selector, so
a literal `/` in the pattern must be escaped as `\/` — otherwise it ends the
regex early (`InvalidSelectorError`). The TS source already writes `\/`; keep it
when porting, e.g. `re.compile(r"10\.0\.0\.0\/16.*IP Prefix")`.

## Data-dependency taxonomy (from the legacy suite)

- **(a) Self-contained** — create+delete their own branch and objects
  (`branches/merge-branch`, most `objects/list/*`, `object-template/*`,
  `role-management/*`, `objects/hierarchy/*`, `file-upload`). Need only the
  stack + `branch_api`.
- **(b) Branch-isolated but rely on common seeded objects** — devices
  `atl1-*`, tags `blue/green/red`, prefixes `10.x`, ASNs (most `objects/*`,
  `ipam` pool specs). Need `infrastructure_data`.
- **(c) Depend on specific pre-seeded branches** — `atl1-delete-upstream`,
  `den1-maintenance-conflict`, `platform-conflict` (`branches/*`, `breadcrumb`,
  `login`, `activities/global-activities-filters`, `proposed-changes_*`). Need
  `infrastructure_data`.
- **(d) Mutate main / leave residue** — `objects/profiles/multi-profiles`,
  `resource-manager/resource-pool`, `webhook`, `triggers`, docs tutorials.
  Order/isolation matters; prefer their own branch or run last.
- **(e) External / heavy infra** — `repository/repository-objects` (registers a
  local copy of the demo-edge repository), `objects/artifact*`,
  `proposed-changes` checks/diff. Need `demo_edge_repo` and async-effect polling.

## Migration status

Done:

- **`branches` (5/5)** — `merge-branch`, `branch-details`, `branch-selector`,
  `branches` (create/delete), `merged-branch-permissions`.
- **`object-template` (4/4 specs, 10/10 tests)** — create instance from a
  template (with profile), and templates allocating from an IP pool, a number
  pool, and a profile. Verified against a stable image.
- **`ipam` (9/9 specs)** — prefix/address lists, filters, IPAM tree, pool
  allocations (incl. `ip-prefix-create`'s full create→child→address flow), and
  the serial namespace flow.
- **`role-management` (5/5 specs)** — account, role, group, global-permission
  and object-permission CRUD on throwaway branches. The `roles` and
  `object-permissions` specs depend on `infrastructure_data` (the `Administrator`
  role and the `object:*:*:any:allow_all` permission are created by the demo
  data, not bootstrap); the other three use bootstrap RBAC objects only.
  Verified 5/5 against a stable image.
- **`schema` (2/2 specs, 8/8 tests)** — schema visualizer (redirect, help menu,
  filter, graph view, NumberPool attribute) and the attribute/relationship
  shortcut modal. **`menu` (1/1)** — open the Location menu (+ 500-response
  guard). **`tasks` (1, skipped)** — `test.describe.fixme` in the source,
  preserved as skipped.
- **`groups` (2/2 specs, 3/3 tests)** — Standard Group create + add Builtin Tag
  members, and the internal-groups filter toggle. Verified against a stable image.
- **root-level `search` + `search-parent-prefixes` (9/9 tests)** — the
  search-anywhere modal (open/close/shortcut, menu/node/IPAM results, UUID
  lookup) and the parent-prefix lookup. Verified against a stable image.
- **`objects`** — top-level (`object-details`, `object-details-delete`,
  `object-update`, `object-dropdown-creation`, `object-filters`, `object-groups`,
  `object-metadata`, `object-relationships`, `object-list`), `list/*` (bulk
  delete/edit, select-range, search), `hierarchy/*` (crud, navigation, tree-list,
  relationship-input), `profiles/*` (multi/on-generic/profiles), `convert`,
  `file-upload`, `CoreGraphQLQuery`. ~67 tests.
- **Repo-dependent group (via `demo_edge_repo`)** — `objects/artifact` +
  `artifact-definition` (3, async artifact generation), `proposed-changes` (3
  specs, 12 tests — validators/checks/diff; 2 `fixme` sub-tests skipped),
  `repository/repository-objects` (2, registers a local copy of the demo-edge
  repository; GitHub only against an externally provisioned stack), root
  `breadcrumb` (19), and `objects/CoreGraphQLQuery` (3). Verified against a
  stable image.
- **`activities` (9), `resource-manager` (9), `profile` (6), `form` (4),
  `webhook` (3), `triggers` (3), `events` (1)** — verified against a stable
  image. `events` (active test `fixme`) and `triggers` ("update the matches"
  `fixme`) are skipped.
These prove auth, the full branch lifecycle, CRUD, navigation, route mocking,
merged-branch read-only enforcement, RBAC, IPAM, templates/pools/profiles,
schema visualizer, search, activities, and both the no-data and full-data
fixture paths.

- **`tutorial` (5 specs, 8 tests + 3 skipped)** — getting-started
  tutorials (object/branch create-update-diff-merge, data lineage/metadata,
  schema, Git integration) and the resource-manager guide (`fixme`-skipped).
  Runs as a SEPARATE CI step / pytest invocation (its own stack) because
  tutorial-1 merges a branch into main and would pollute the other tests.

**All legacy e2e specs are now ported.** Run the main suite and tutorial
separately: `pytest -c tests/e2e/pytest.ini tests/e2e
--ignore=tests/e2e/tutorial` then `pytest -c tests/e2e/pytest.ini
tests/e2e/tutorial`.

CI shards the main suite across 4 parallel matrix jobs grouped by the deepest
data slice each file needs, selected with `-m shard_<name>` (design and
measured timings in `dev/specs/e2e-pytest-sharding.md`). Every test file
declares its shard with a module-level `pytestmark = pytest.mark.shard_<name>`
matching its data tier; a conftest collection hook requires exactly one shard
marker per test, so a new file without one fails every shard job instead of
silently never running. The tutorial suite runs unmarked in its own dedicated
shard job (a plain path invocation of `tests/e2e/tutorial`).

Skips preserved (each with a reason in-code): `tasks/tasks-view`,
`events/events-rules-actions`, `triggers` "update the matches",
`proposed-changes` comment + merge/delete (legacy `fixme`).

`ipam/ip-prefix-create` (2nd allocation), `objects/convert` and
`form/select-2-steps` (kind/parent selects) were previously skipped under a
"home-nav race / response-delay" rationale that turned out to be a misdiagnosis;
all three are now fixed and enabled:

- `ipam/ip-prefix-create` — react-toastify deduped the per-kind success toast
  (`alert-success-<kind>-created`) when two same-kind objects were created within
  the 5s autoClose window. Fixed by making the IPAM creation toast id per-node
  (`ipam-creation-form.tsx`), so each create renders its own confirmation.
- `objects/convert` and `form/select-2-steps` — `connected_endpoint` was
  unpopulated in the dataset: `find_and_connect_interfaces` (a SYMMETRIC peer
  relationship) relied on save ordering, which serialized loads
  (`INFRAHUB_MAX_CONCURRENT_EXECUTION=1`, required for load stability) broke.
  Fixed by setting both sides of the relationship in `models/infrastructure_edge.py`.
  `select-2-steps` additionally now reads the hydrated Kind combobox via
  `get_by_label("Kind")` (its accessible name becomes its value once populated).

Trace/video capture for authenticated tests is wired: the `admin_page` /
`read_*_page` fixtures build their context via pytest-playwright's `new_context`
factory (not `browser.new_context`), so failures produce a trace/video/screenshot
under `--output` (`test-results/`). Open a captured trace with the Playwright
trace viewer (the Python package ships the same CLI):

```bash
uv run playwright show-trace test-results/<test-dir>/trace.zip
```
