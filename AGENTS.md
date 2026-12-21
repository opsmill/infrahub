# Infrahub

Infrahub is a graph-based infrastructure data management platform by OpsMill. It combines Git-like branching and version control with a flexible graph database (Neo4j) and a modern UI/API layer.

This file is a router: it carries repo-wide facts and points to the per-area AGENTS.md and `dev/` docs for depth.

Style: be direct and substantive. Challenge flawed approaches and ask before guessing intent.

## Tech Stack

Exact versions: `pyproject.toml` (Python) and `frontend/pnpm-workspace.yaml` / `frontend/package.json` / `frontend/app/package.json` (frontend; `frontend/package.json` also pins pnpm via `packageManager`).

- **Backend:** Python (supported versions: `dev/guidelines/backend/supported-python-versions.md`), FastAPI, Neo4j 2026.10 (driver 6), Pydantic 2
- **Frontend:** TypeScript 6, React 19, Vite 8, Tailwind CSS 4
- **Testing:** pytest 9, Vitest 5, Playwright
- **Linting:** ruff, ty, Biome 2
- **Package Managers:** uv (Python), pnpm (Frontend; corepack applies the pinned version only when pnpm runs inside `frontend/`, so never run it from the repo root or pass `--pm-on-fail=ignore`)
- **Task Runner:** Invoke 2

## File Structure

- `backend/` – Python backend (FastAPI, GraphQL, core logic) - see [backend/AGENTS.md](backend/AGENTS.md)
- `frontend/app/` – React frontend - see [frontend/app/AGENTS.md](frontend/app/AGENTS.md)
- `docs/` – External customers documentation by Docusaurus, deployed at https://docs.infrahub.app/ - see [docs/AGENTS.md](docs/AGENTS.md)
- `dev/` – Internal developer documentation - see [dev/README.md](dev/README.md)
- `python_sdk/` – Python SDK (Git submodule)
- `tasks/` – Invoke task definitions
- `schema/` – JSON/GraphQL schema definitions
- `changelog/` – Towncrier changelog fragments

## Commands

### Setup

```bash
uv sync --all-groups                  # Install Python dependencies
cd frontend/app && pnpm install       # Install frontend dependencies
```

### Testing

```bash
uv run invoke backend.test-unit       # Backend unit tests
uv run invoke backend.test-integration # Backend integration tests
cd frontend/app && pnpm test          # Frontend unit tests
uv run pytest -c tests/e2e/pytest.ini tests/e2e  # E2E tests (pytest, testcontainers)
```

Component tests (`backend/tests/component/`) start their backing services via testcontainers, so
they need a running Docker daemon (set `INFRAHUB_USE_TEST_CONTAINERS=false` to reuse an
already-running database instead).

#### Debugging e2e tests with `--pdb`

**Always run `tests/e2e/` tests with `--pdb` when debugging locally.**
Re-running the suite just to attach a debugger after a failure wastes minutes
per iteration (stack boot + data load); with `--pdb` a failure freezes the
session at the failure line with the testcontainers stack, the SDK clients,
the browser page and every fixture still alive. If the test passes, `--pdb`
costs nothing.

```bash
uv run pytest -c tests/e2e/pytest.ini tests/e2e/<node_id> -s --pdb
```

While paused, inspect the live stack from a second shell:

```bash
docker ps --filter name=infrahub-test          # the session's compose project
PROJECT=$(docker ps --format '{{.Label "com.docker.compose.project"}}' | grep infrahub-test | head -1)
docker compose -p $PROJECT port infrahub-server-lb 8000   # API/UI address on localhost
docker compose -p $PROJECT logs infrahub-server task-worker --tail 100
```

When running through a non-interactive shell (background job, agent tool),
prefix the command with `sleep infinity |` so pdb's stdin stays open instead
of hitting EOF and exiting (which tears the stack down):

```bash
sleep infinity | uv run pytest -c tests/e2e/pytest.ini tests/e2e/<node_id> -s --pdb 2>&1 | tee /tmp/pdb.log
```

Pytest then stays paused indefinitely on failure (`-s` keeps pdb's output
unbuffered through the pipe). Inspect with docker/curl from a separate shell,
then kill the process once done — pdb cannot receive commands over the dummy
stdin. Match the node id, not the literal shell line (a bare
`pkill -f <pattern>` kills your own shell if the pattern appears in its
command line). Killing pytest skips the fixture teardown. Ryuk, the
testcontainers cleanup container, then removes the stack once every client has
disconnected from it and its reconnection timeout (10 seconds by default) has
passed. Any other client connected to Ryuk's published port delays the removal
until it disconnects, and Ryuk stores each line that client sends as a filter;
each filter Docker rejects adds about 30 seconds of retries. So when
`docker ps --filter name=$PROJECT` still lists the stack, remove it with
`docker compose -p $PROJECT down -v --remove-orphans`.

See `tests/e2e/README.md` for the suite architecture and data fixtures.

### Linting & Formatting

```bash
uv run invoke format                  # ruff format + fix on all Python code except python_sdk and .specify (same scope as CI)
uv run invoke lint                    # yamllint; ruff and ty on all Python code except python_sdk and .specify (same scope as CI)
cd frontend && pnpm biome:fix         # Format/lint frontend (app + packages/*)
uv run invoke docs.lint               # Lint documentation
```

### Build

```bash
uv run invoke dev.build               # Build Docker containers
cd frontend/app && pnpm build         # Build frontend
cd docs && npm run build              # Build documentation
```

### Run a released version

To start a released version next to the stacks already running (for example to reproduce a report on
that version), change its ports and remove only that stack, follow
`dev/guides/running-a-released-version.md`.

## Submodules

- `python_sdk/` → [opsmill/infrahub-sdk-python](https://github.com/opsmill/infrahub-sdk-python)
- `frontend/packages/schema-visualizer/` → [opsmill/infrahub-schema-visualizer](https://github.com/opsmill/infrahub-schema-visualizer)

The `python_sdk` submodule tracks the SDK branch **named after** the current
Infrahub branch, not the SDK's own same-named branch:

- Infrahub `develop` → SDK `infrahub-develop`
- Infrahub `release-x.y` → SDK `infrahub-release-x.y`
- Infrahub `stable` → SDK `stable`

The SDK repo also has its own `develop` branch. It is **not** the counterpart of
Infrahub `develop` — do not use it to update the submodule. When updating
`python_sdk` from Infrahub `develop`, pin `origin/infrahub-develop`; from Infrahub
`release-x.y`, pin `origin/infrahub-release-x.y`.

You can modify code inside a submodule, but the changes live in a separate
repository. Before opening a PR on this repository, push the submodule commit
upstream and open a separate PR on the submodule repo first. Only once that is
merged (or the commit is otherwise available upstream) should the submodule
pointer bump land here — a pointer to an unpushed commit breaks every other
checkout.

## Coding Standards

- Checks pipeline: `dev/guidelines/checks-pipeline.md` — load before planning, changing, or reviewing Infrahub's proposed-change checks or CI pipeline; assess other validator/check types and shared layers before choosing scope
- Constants and literals: `dev/guidelines/constants.md` — avoid magic numbers; load before writing or reviewing code that introduces or uses domain limits, defaults, thresholds, other policy values, or a pattern for an identifier format; create named constants and reuse existing owners
<<<<<<< HEAD
- Backend: `dev/guidelines/backend/python.md` (load before writing or reviewing backend Python — imports, data structures), `dev/guidelines/backend/calls-per-item.md` (load before writing or reviewing code that makes the same call for several items, or moves a loop body into a function that runs once per item), `dev/guidelines/backend/typing.md` (load when a type checker flags your change, or when you narrow a type or review code that does), `dev/guidelines/backend/exceptions.md` (load when writing or reviewing a `try`/`except`), `dev/guidelines/backend/testing.md` (load before writing, changing or reviewing backend tests), `dev/guidelines/backend/component-design.md` (load before adding a backend class, adding a loop or a filter over data to a `@flow` or endpoint, reshaping responsibilities, or reviewing a change that does), `dev/guidelines/backend/prefect-payloads.md` (load when adding, changing or reviewing a `@flow`/`@task`, or passing data across one), `dev/guidelines/backend/supported-python-versions.md` (load before changing the Python versions a package supports, writing code that `python_testcontainers` uses, or writing a Python version into a doc, a skill or a comment) and `dev/guidelines/backend/checklist.md` (feature-planning checklist)
=======
- Backend: `dev/guidelines/backend/python.md` (load before writing or reviewing backend Python — imports, data structures), `dev/guidelines/backend/naming.md` (load when naming a variable, a parameter, an attribute or a method, or reviewing code that does), `dev/guidelines/backend/typing.md` (load when a type checker flags your change, or when you narrow a type or review code that does), `dev/guidelines/backend/exceptions.md` (load when writing or reviewing a `try`/`except`), `dev/guidelines/backend/testing.md` (load before writing, changing or reviewing backend tests), `dev/guidelines/backend/component-design.md` (load before adding a backend class, adding a loop or a filter over data to a `@flow` or endpoint, reshaping responsibilities, or reviewing a change that does), `dev/guidelines/backend/prefect-payloads.md` (load when adding, changing or reviewing a `@flow`/`@task`, or passing data across one), `dev/guidelines/backend/supported-python-versions.md` (load before changing the Python versions a package supports, writing code that `python_testcontainers` uses, or writing a Python version into a doc, a skill or a comment) and `dev/guidelines/backend/checklist.md` (feature-planning checklist)
>>>>>>> origin/stable
- Frontend: `frontend/app/AGENTS.md`
- Docstrings and comments: `dev/guidelines/code-doc-style.md` — load before writing or reviewing a docstring or comment
- Git workflow: `dev/guidelines/git-workflow.md`
- Pull request title and description: `dev/guidelines/pull-requests.md` — load before writing or updating a PR description, by hand or with the `pr` skill; it takes precedence over a skill's own PR body template
- Markdown formatting: `dev/guidelines/markdown.md`
- Internal docs (`dev/`, the `AGENTS.md` files, `.agents/`): `dev/guidelines/documentation.md` — load *Writing Style → For Internal Docs* and the *Don't* list before writing, editing or reviewing one

## Generated Files (Do Not Edit)

- `backend/infrahub/core/schema/generated/` – Schema definitions
- `backend/infrahub/core/protocols.py` – Protocol definitions
- `backend/infrahub/generators/graphql_queries/*.py` – Pydantic types generated from `.gql` query files
- `backend/infrahub/computed_attribute/graphql_queries/*.py` – Pydantic types generated from `.gql` query files
- `frontend/app/src/shared/api/graphql/generated/` – GraphQL types
- `frontend/app/src/shared/api/rest/types.generated.ts` – REST types
- `schema/schema.graphql` - GraphQL schema of the Core Schema
- `schema/openapi.json` - OpenAPI schema for the REST API
- `docs/docs/reference/{infrahub-cli,schema,infrahub-events}/`, `docs/docs/reference/{dotinfrahub,message-bus-events,configuration}.mdx` – Reference docs rendered from backend source (CLI, schema, events, repository config, message-bus events, configuration)
- `docker-compose.yml` – The root compose file's env block is rendered from the backend settings

Regenerate backend (offline): `uv run invoke backend.generate`
Export GraphQL schema: `uv run invoke schema.generate-graphqlschema`
Export OpenAPI schema: `uv run invoke schema.generate-jsonschema`
Regenerate frontend GraphQL types (offline, reads `schema/schema.graphql` and the `graphql()` queries in `frontend/app/src/`): `cd frontend/app && pnpm codegen && pnpm codegen:graphql` — `pnpm codegen` writes `frontend/app/src/shared/api/graphql/generated/types.ts`, and `pnpm codegen:graphql` writes the gql.tada files `graphql-env.d.ts` and `graphql-cache.d.ts` in the same directory, which the `frontend-validate-graphql-types` CI job checks
Regenerate frontend REST types (offline, reads `schema/openapi.json`): `cd frontend/app && pnpm codegen:openapi`, which writes `frontend/app/src/shared/api/rest/types.generated.ts`; the `frontend-validate-openapi-types` CI job checks it
Regenerate reference docs (offline): `uv run invoke docs.generate`
Regenerate the root compose env block: `uv run invoke release.gen-config-env --update-docker-file` (without the flag it renders nothing)

CI validates that all generated files are committed — the `validate-generated-documentation` job runs `uv run invoke docs.validate` and fails when a generated doc is stale. After changing event classes, schema models, CLI commands, or config, regenerate and commit the affected files. See `dev/knowledge/backend/code-generation.md` for the full pipeline.

## Boundaries

### Always Do

- Before tracking down a bug, reviewing a change or modifying code in any domain, read the relevant docs in `dev/knowledge/` for that domain. The architectural intent (which layer owns a concern) is often the answer to the bug — don't reason from code alone
- Before you open an issue, branch or pull request for a vulnerability fix or a security report, read *How We Prepare and Release Security Fixes* in `SECURITY.md`: for Infrahub's own code, severity decides whether the work is public or stays in the private repository; already-published third-party vulnerabilities are handled in a public pull request regardless of severity
- Investigate test timeouts for avoidable work and optimize the measured bottleneck while preserving assertions and isolation; follow [Investigating test timeouts](dev/guides/backend/investigating-test-timeouts.md) before increasing a deadline.
- Make sure a CodSpeed benchmark covers any change that adds or alters a database query, or changes how much work a request does; [Writing benchmarks](dev/guides/backend/writing-benchmarks.md) says when an existing benchmark is enough, which changes are excluded, where a new benchmark goes and how to write it
- Run formatters before committing (`uv run invoke format`, `pnpm biome:fix`)
- Write tests for new functionality
- Add a towncrier changelog fragment for any user-visible change, UI styling included (use the `creating-changelog-entries` skill). `housekeeping` is not a catch-all: internal maintenance gets a fragment only when a user could still notice the change (the skill draws the boundary on user visibility) — agent-doc, CI-config, and test-only tweaks are the typical cases a user never notices, so they get none. Judge visibility against the dependency versions `uv.lock` pins, which the container image installs and every documented install uses: a fix that only changes behavior under a version the lockfile does not pin (a newer release that a later upgrade brings in, or what `pip install` resolves without the lockfile) gets no fragment
- Use type hints for Python (backend) and TypeScript types (frontend)
- In `tasks/*.py`, use the shared helpers for project-scoped Docker Compose operations rather than hard-coding `docker compose` or service names: build the command with `get_compose_cmd` (it selects the required `--profile`/`--ansi never` options) plus `get_env_vars`, run it through `execute_command` (which handles `sudo`), and reference named services via the shared constants (e.g. `SERVICE_WORKER_NAME`). Literal `docker compose` is acceptable only for genuinely global, project-agnostic discovery commands.
- Before pushing, run the lint commands under *Linting & Formatting* for the areas you changed and `uv run invoke docs.validate` (CI fails if a generated doc is stale), then remind the user to run `/pre-ci` (`$pre-ci` in Codex): it runs the locally-executable CI checks for the areas you changed, and only the user can start it
- After opening a pull request, pass its URL to the `reviewing-pull-requests` skill, which runs the built-in review with the rules in `REVIEW.md`; skip this when the `PR_REVIEW` hook has already started that review. When the session's skill list does not offer the skill, read `.agents/skills/reviewing-pull-requests/SKILL.md` and follow it
- Before writing a changelog fragment, PR description, ADR, setting description, `dev/knowledge` statement, or spec-kit critique/summary row, grep the actual diff/code for every specific claim it makes — an identifier, metric, or config default, and equally the condition under which the behavior applies ("when X is omitted", "also deletes Y", "never serves Z"). State what landed, scoped exactly as the code scopes it, not what the plan intended. When a later fix changes a figure — or reverses a decision — that a spec-kit doc set already stated, grep the whole `dev/specs/<feature>/` directory for the old value or decision and update every file that repeats it in the same commit

### Ask First

- Database schema or migration changes
- GraphQL schema modifications
- New dependencies
- CI/CD workflow changes
- Authentication/authorization changes
- Edits to files installed from another repository (`.agents/skills/speckit-*`, the skills in `skills-lock.json`, `.specify/extensions/`) — the next upgrade or install overwrites them. Make the change upstream; when this repository needs it sooner, open the upstream issue and list the local patch in the upgrade PR

### Never Do

- Skip, quarantine, mark as expected failure, or deselect a test to address flakiness. Keep its assertions active; when the cause is unknown, collect diagnostics and report the unresolved failure.
- Commit secrets, API keys, or credentials
- Edit generated files manually
- Skip linting in CI
- Force push to `stable` or `develop`

## Navigation

| Question | Location |
|----------|----------|
| How does the system work? | `dev/knowledge/` |
| How do I do X? | `dev/guides/` |
| Why was this decided? | `dev/adr/` |
| What are we building? | `dev/specs/` |
| How should I write code? | `dev/guidelines/` |
| What commands are available? | `.agents/commands/` |
| What skills are available (`/pre-ci`, `creating-changelog-entries`, ...)? | `.agents/skills/` |

## Component Maps

- Backend: `backend/AGENTS.md`
- Frontend: `frontend/app/AGENTS.md`
- Documentation: `docs/AGENTS.md`
- Grafana dashboards: `development/grafana/AGENTS.md`
- Python SDK: `python_sdk/AGENTS.md`
