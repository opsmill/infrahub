# Review instructions

These rules apply to every reviewer, human or automated. This file is the only place for review
rules. `dev/guidelines/` and `dev/knowledge/` explain why.

## Severity

- **Important**: the change breaks behavior or data, or breaks a rule under "Never accept" below.
  Examples: incorrect logic, a migration that is not backward compatible, a GraphQL or REST change
  that breaks existing clients, a missing permission check, a query that loses or duplicates rows.
- **Nit**: style, naming, refactoring, a missing docs update, a language problem. Report at most
  five Nits. List further small points at the end of the summary.

A finding about behavior cites `file:line` in the source, not an inference from a name.

## Scope

- Report what this pull request introduces or makes reachable. Do not report a defect in code the
  pull request does not change, unless the change makes it reachable or worse.
- List at most three older defects at the end of the summary, marked as older and never Important.

## Do not report

- What CI already checks: ruff, ty, mypy, Biome, rumdl, vale and stale generated files
- The generated files listed under "Generated Files" in `AGENTS.md`. CI fails when one of them
  differs from what the generator produces, so it catches a manual edit.
- Changes inside the `python_sdk/` and `frontend/packages/schema-visualizer/` submodules

## Name in the summary

Name any change that needs agreement before it merges:

- Database schema or migration changes, and new database indexes
- Core schema definition changes
- GraphQL schema changes, and new GraphQL queries or mutations
- New REST endpoints
- New dependencies
- CI/CD workflow changes
- Authentication or authorization changes
- Edits to files installed from another repository: `.agents/skills/speckit-*`, the skills in
  `skills-lock.json`, `.specify/extensions/`

Also name:

- A change to `cubic.yaml`, or to `REVIEW.md`, which Cubic reads from the pull request
- A graph migration that only creates a declared index, which the API server does when it starts.
  See [Database Indexes](dev/knowledge/backend/database-indexes.md#add-a-missing-index).
- A change that adds or alters a database query, or changes per-request work (a loop of database
  calls, batching, caching, or cost that grows with stored data), without a benchmark that covers
  the changed path, unless it only renames, moves or reformats a query. Accept a benchmark in
  `backend/tests/query_benchmark/` when the description says why it cannot run in CI. See
  [Writing benchmarks](dev/guides/backend/writing-benchmarks.md).

## Never accept (Important)

- A Cypher query that puts user input in its text instead of passing it as a parameter
  (`dev/knowledge/backend/query-pattern.md`). Labels, relationship types, path bounds and constants
  can be in the text.
- Synchronous I/O on the event loop (file or `/proc` reads, `psutil` calls) instead of
  `asyncio.to_thread`
- A test that is skipped, quarantined, marked as an expected failure or deselected to hide
  flakiness
- A secret, API key or credential in the change
- A submodule pointer to a commit that is not pushed to the submodule's repository

## Upgrades from the previous minor

Review the change as a customer who upgrades from the previous minor and keeps their data, API
clients and configuration: `.env`, Compose override file, Helm values and `infrahub.toml`. For each
setting, default, command or Compose value it changes or removes, search the previous minor:
`git grep <name> origin/stable -- docs docker-compose.yml` for a pull request into `develop`,
otherwise at its last tag. Customers still use the examples there, also those this change removes.
Follow each through the new code and report:

- An example that now has another effect, also when it sets only part of a group, such as a username
  without a host. Important, unless the upgrade guide says what to change first.
- A setting that stops having an effect without a log message naming its replacement.
- A matching change that the Helm chart or Enterprise Compose file needs.

## Backend checks

- **Migrations** (`dev/guidelines/backend/checklist.md`): a new graph migration bumps
  `GRAPH_VERSION` in `backend/infrahub/core/graph/__init__.py`, sets `minimum_version` to the
  previous version, and batches any deletion or rewrite of an unbounded number of nodes. A gap is
  Important.
- **Indexes** (`dev/knowledge/backend/database-indexes.md`): a new or changed query that selects
  vertices or edges by a property has an index on that property for every label or edge type it
  reads, declared in the same change.
- **Row order** (`dev/knowledge/backend/cypher-runtimes.md`): when a result depends on row order
  (`head(collect())` after `ORDER BY`, a `LIMIT` that keeps the first rows), the `ORDER BY` is
  directly before the clause that uses the order. A test or fixture that sets the parallel runtime
  is Important.
- **Kept rows**: a list that is cut to a maximum or stored for paging is sorted first, in Python as
  well as in Cypher.
- **Query cost**: a query that starts from a value many namespaces or branches share, or an index
  hint next to a label that lets Neo4j scan every vertex of that label.
- **Queries per item** (`dev/guidelines/backend/checklist.md`, "N+1 query patterns"): the same
  query made once per item in a loop, when one set-based query would do. Important when the loop
  is unbounded.
- **Database sessions** (`dev/knowledge/backend/database-sessions.md`): a query, also in a component,
  that runs on `get_database()`, `app.state.db` or `service.database` itself, not on a session.
- **Exceptions** (`dev/guidelines/backend/exceptions.md`): a bare `except:` or a broad
  `except Exception` without a comment that says why no narrower type works; an exception
  silenced with `pass`; `asyncio.CancelledError` counted as a success.
- **Failed runs** (`dev/knowledge/backend/async-tasks.md`): a caller that waits on a run receives its
  final state or its error, and nothing deletes the run first.
- **Settings** (`backend/AGENTS.md`): a new `INFRAHUB_*` setting is missing from the
  `environment:` block of `development/docker-compose.yml`. CI checks the root
  `docker-compose.yml`.
- **Permissions** (`dev/knowledge/backend/permissions.md`): a new mutation, query or endpoint that
  reads or changes data without the permission check its neighbors have. Important.

## Changes to several implementations

A new parameter, kind or fix reaches every implementation and caller of the same interface. Name a
missed one by `file:line`, even outside the diff. Important when this pull request creates the gap
and the gap breaks behavior.

## Tests

From `dev/guidelines/backend/testing.md`:

- New behavior has a test at the smallest tier that can detect the failure: unit, component,
  functional or integration. A database query and its result mapping are tested against the real
  database, not with fabricated `QueryResult` rows.
- A unit test that asserts the text of a Cypher query is a Nit, with the behavior to test instead.
- A test that only checks third-party behavior (Pydantic constraints, settings plumbing) is a Nit.
- A new test that detects only failures an existing test detects as clearly is a Nit. Name that test,
  and do not ask for tests like it.
- A test name, comment or docstring that cites an issue number, a GitHub URL or a Jira ticket is a
  Nit.

## Pull request

- A user-visible change, UI styling included, has a towncrier fragment in `changelog/`. Agent-doc,
  CI-config and test-only changes do not need one. A missing fragment is a Nit.
- The title follows `<type>: <short description> [<issue reference>]`
  (`dev/guidelines/pull-requests.md`). A wrong title is a Nit.

## Product and user impact

For a change users can see in the UI, API, CLI or docs, report:

- Product: the pull request does more than one thing, or leaves out something its linked issue asks
  for.
- User: an empty state, error message or permission denial that does not tell the user what happened
  and what to do next.

## Frontend checks

- A control shown on hover also works by touch and by keyboard, and an overlay does not block the
  link under it.
- Loading, error, signed-out and empty states are distinct. A refetch in progress keeps the
  loaded data on screen, and scrolling requests each page of results once.
- Typing or scrolling does not re-render every row of a list that has no size limit.
- A message states only what the response confirms, and appears where the user can see it.

## Repeated UI blocks

In a frontend change, look for a UI block that now exists more than once
(`dev/guidelines/frontend/component-patterns.md`):

- A new block that repeats an existing one with different values, such as another kind, action or
  tab. Report it as a Nit and name the existing one by `file:line`.
- A change to a block that other files repeat. Search for its test ID, label, class string and
  rarely imported components or hooks. Rate a missed copy like any other behavior finding, and the
  same edit made by hand in several copies as a Nit.

## Docs

For a change to `docs/` or to behavior a user can see, check the docs against the "Never Do" list of
`docs/AGENTS.md` and, when it is installed, against
`.agents/skills/opsmill-product-writing-infrahub-docs/rules/_checklist.md` and the rule files it
links. Skip checklist items about the writing workflow. Check factual claims, also those in
`dev/knowledge/`, `dev/guides/` and `dev/guidelines/`, against the code of the target branch with
this pull request's changes applied.

Give each docs finding a suggested correction, and a missing docs update the path of its page. Rank
a docs sentence that the code contradicts first, then a missing docs update, then language.
Three docs problems are Important:

- A missing `COPY` line in `development/Dockerfile` that breaks the container image build
- Customer or personal data in the docs
- A published page deleted or renamed without a redirect entry in `docs/redirects-pending/`
