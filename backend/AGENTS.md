# AGENTS.md - Backend

## Overview

FastAPI backend with GraphQL API, Neo4j database, and async-first architecture.

## File Structure

- `infrahub/` – Main application
  - `api/` – REST endpoints
    - `api/admission/` – Priority-aware API backpressure (load shedding) — see [dev/knowledge/backend/api-backpressure.md](../dev/knowledge/backend/api-backpressure.md)
  - `auth/` – Authentication (password, SSO, LDAP) and auto-create groups (`auth/auth_groups/`)
  - `graphql/` – GraphQL schema, mutations, resolvers
  - `core/` – Domain logic (nodes, schemas, branches, diff)
  - `branch/` – Branch lifecycle enforcement (`BranchStatusChecker`, merge mutation checker)
  - `database/` – Database utilities
  - `workers/` – Background tasks
- `tests/` – Test suites (unit, integration, functional, benchmark)
- `templates/` – Jinja2 code generation templates

## Commands

```bash
uv run invoke backend.test-unit        # Unit tests
uv run invoke backend.test-integration # Integration tests (needs Neo4j)
uv run invoke backend.format           # Format with ruff
uv run invoke backend.lint             # Lint with ruff + ty
uv run invoke backend.generate         # Regenerate schemas/protocols
```

## Coding Standards

See `dev/guidelines/backend/python.md` for detailed coding standards — load it before writing or
reviewing backend Python, including:

- Async-first patterns
- Imports
- Pydantic models
- Docstring conventions
- Naming conventions
- Query patterns

Typing lives in `dev/guidelines/backend/typing.md` — load it when a type checker flags your change,
when narrowing a union or an optional, when reviewing code that does, or when clearing a
`pyproject.toml` suppression.

Exception handling lives in `dev/guidelines/backend/exceptions.md` — load it when writing or
reviewing a `try`/`except` or suppressing ruff's blind-except rule (catch the narrowest types the
call path actually raises).

When planning, implementing or reviewing a backend feature, also walk
`dev/guidelines/backend/checklist.md` — migrations, query efficiency (set-based, no N+1),
permissions, error handling.

### Neo4j/Cypher Queries

When writing or modifying Cypher queries, **read `dev/knowledge/backend/database-schema.md`** first. It documents:

- Vertex types (Root, Branch, Node, Relationship, Attribute, AttributeValue)
- Edge types and properties (branch, from, to, status)
- Temporal branching rules and valid path patterns
- Example queries for common operations

Also see `dev/knowledge/backend/query-pattern.md` for the Query class pattern used to execute Cypher queries.

Write every query so that Cypher 5 and Cypher 25 both accept it: put a `WITH` between a write clause and the `CALL` or `MATCH` after it, and use no clause or function that only Cypher 25 has (`LET`, `FILTER`, `coll.*`). The databases that the Helm charts create use Cypher 5: `dev/knowledge/backend/cypher-language-version.md`.

When a query selects vertices or edges by a property (a value, a name, a time window on `from` or `to`), check that an index on that property exists and add it in the same change: `dev/knowledge/backend/database-indexes.md`.

When a write query writes vertices that another write query also writes, lock them in the same order in both: `dev/knowledge/backend/write-lock-order.md`.

When the result of a read query depends on row order (`head(collect())` after an `ORDER BY`, a `LIMIT` that keeps the first rows), put the `ORDER BY` directly before the clause that uses the order, and run its tests on the parallel runtime locally before you push. Never commit a test or a fixture that sets the parallel runtime: `dev/knowledge/backend/cypher-runtimes.md`.

Inside a `CALL` subquery of a query that can run after a write in the same transaction, do not let a `LIMIT` end a read that sorts on one indexed property alone, or that reads the value of an indexed property without sorting, because the query can then fail on the pipelined runtime: sort on a second key that no index holds together with the first, or keep the first row with `head(collect())`. This applies to read and write queries: `dev/knowledge/backend/cypher-runtimes.md`.

Before writing a write query that writes under a condition for each row, read what write subqueries and `Eager` operators cost on the pipelined runtime: `dev/knowledge/backend/cypher-runtimes.md`.

## Testing

See `dev/knowledge/backend/testing.md` for the test infrastructure; read it before writing a
class-scoped fixture, anything that touches Prefect (task manager setup, the two test servers), or
a test that swaps in an adapter.

Testing standards live in `dev/guidelines/backend/testing.md` — load it before adding, moving, or
deleting a test: which tier the logic needs, what not to test, and how to find the coverage that
already exists.

## Boundaries

### Always Do

- Use async/await for all I/O
- Type hint all function parameters and returns
- Use Pydantic models for data structures
- Use Query class pattern for database operations
- Make sure a CodSpeed benchmark covers a change that adds or alters a database query or changes how much work a request does: `dev/guides/backend/writing-benchmarks.md`
- Create changelog fragments with `towncrier create` — never hand-write the file. Use the `creating-changelog-entries` skill.
- Declare a new `INFRAHUB_*` environment setting in the `environment:` blocks of both `docker-compose.yml` and `development/docker-compose.yml` — compose forwards only declared variables, so a missing entry silently ignores the setting in that stack
- In application code, take a lock from the lock registry (`lock.registry.get()`, or a registry method such as `global_graph_lock()`), never by building an `InfrahubLock` — a lock built directly is not replaced when a test installs its own registry, and one built from the registry's connection before startup is a local lock with no error. The registry itself, and a test of the lock on a connection the test supplies, build an `InfrahubLock` directly

### Ask First

- Ask before making a backend change listed under *Name in the summary* in `REVIEW.md`: new database
  indexes, core schema definitions, new GraphQL queries or mutations, new REST endpoints
- Serve SDK/client needs through existing GraphQL queries before adding a REST endpoint: every REST
  endpoint is a second public contract that ripples into `schema/openapi.json` and the generated
  frontend REST types

### Never Do

- Make a change listed under *Never accept* in `REVIEW.md`, such as a Cypher query with user input in
  its text or synchronous I/O on the event loop
- Edit files in `infrahub/core/schema/generated/`

## See Also

### Guidelines

- `dev/guidelines/backend/python.md` - Python coding standards — load before writing or reviewing backend Python (imports, data structures, docstrings)
- `dev/guidelines/backend/naming.md` - Naming — load when naming a variable, a parameter, an attribute or a method, or reviewing code that does
- `dev/guidelines/backend/calls-per-item.md` - Calls made once per item — load before writing or reviewing code that makes the same call for several items, or moves a loop body into a function that runs once per item
- `dev/guidelines/backend/typing.md` - Typing — load when a checker flags your change, when narrowing a union or reviewing code that does, or when clearing a ty suppression
- `dev/guidelines/backend/exceptions.md` - Exception handling — load when adding, changing or reviewing a `try`/`except`, or when ruff flags a blind except
- `dev/guidelines/backend/testing.md` - Testing standards — load before adding, moving, or deleting a test (tier choice, what not to test, finding the coverage that already exists)
- `dev/guidelines/backend/asgi-middleware.md` - ASGI middleware — load when adding, changing or reviewing middleware in `server.py`
- `dev/guidelines/backend/prefect-payloads.md` - Prefect payloads — load when adding, changing or reviewing a `@flow` or `@task`, or passing data across one (return values, task arguments, subflow parameters)
- `dev/guidelines/backend/component-design.md` - Component design and dependency injection — load before adding a backend class, adding a loop or a filter over data to a `@flow` or endpoint, reshaping responsibilities, or reviewing a change that does; construct collaborators at the entry point and inject them, including the node manager and the repository
- `dev/guidelines/backend/supported-python-versions.md` - Supported Python versions — load before changing the Python versions a package supports, writing code that `python_testcontainers` uses, or writing a Python version into a doc, a skill or a comment
- `dev/guidelines/backend/checklist.md` - feature checklist — walk when planning, implementing or reviewing a backend feature (migrations, query efficiency, permissions)
- Use the `creating-changelog-entries` skill - Changelog fragment creation

### Knowledge (How the system works)

Each entry says *when* to load it — open the doc before working in that area.

- `dev/knowledge/backend/architecture.md` - Backend architecture overview; read first for layer responsibilities and entry points
- `dev/knowledge/backend/query-pattern.md` - Read/write Query classes, return-shape, pagination, read-vs-write routing; read before writing or changing any DB access
- `dev/knowledge/backend/query-shape-from-data.md` - Where a lookup that decides the text of a query runs (a builder or planner, never the query), which Cypher helpers not to call, and how to choose the start of a filtered read; read before a query runs another query, before building Cypher from a schema class, or before changing where a list read starts
- `dev/knowledge/backend/database-schema.md` - Neo4j temporal graph (vertices, edges, branch/time metadata); read before writing Cypher
- `dev/knowledge/backend/database-indexes.md` - Which indexes exist, how to add one (no migration needed) or drop one (migration needed), and the read shape that uses it; read before writing a query that selects vertices or edges by a property
- `dev/knowledge/backend/write-lock-order.md` - Which writes take a Neo4j write lock, the order in which write statements lock the vertices they share, and how to lock a vertex before reading its status; read before writing or changing a write query that writes vertices another write query also writes, or that reads a status another statement can change
- `dev/knowledge/backend/cypher-language-version.md` - Which databases use Cypher 5 and which use Cypher 25, the syntax that only one of them accepts, and how to check a query in both; read before writing or changing a query, or the Neo4j settings of a Compose file or a test container
- `dev/knowledge/backend/cypher-runtimes.md` - Which Cypher runtime a query runs on, which query shapes the parallel runtime reorders, which `ORDER BY` on one indexed property with `LIMIT`, inside a `CALL` subquery, can fail on the pipelined runtime after a write in the same transaction, what write subqueries for each row and `Eager` operators cost on the pipelined runtime, and how to run its tests on the parallel runtime locally without committing it; read before writing or changing a read query that uses `ORDER BY`, `head(collect())` or `LIMIT`, or its test, before writing an `ORDER BY` on one indexed property with `LIMIT` inside a `CALL` subquery of any query, and before writing a write query that writes under a condition for each row
- `dev/knowledge/backend/schema-definitions.md` - Defining nodes/relationships (cardinality, `on_delete`, constraints); read before changing the core schema
- `dev/knowledge/backend/schema-export.md` - How `GET /api/schema/export` builds a schema file (field visibility, the `BRIEF` reduction loop, `keep_in_export` marks, properties kept from generics); read before changing the exporter, schema processing, or a write-visible field definition
- `dev/knowledge/backend/schema-changes.md` - Stored schema changes: the records, their edges and indexes, the repository and reader queries, what a rebase writes, the deletion of a branch and the other deletions, and the reads; read before changing the records, the rebase, the branch deletion or the `InfrahubSchemaChange` query
- `dev/knowledge/backend/schema-change-recording.md` - How a schema load records its schema change while it runs, the order of the migrations of a step, how the planned migrations of a staged schema change are counted and which are not, when each status is set and what leaves a record `running`, the order in which the statements lock the records, and the versions and parents; read before changing the schema load, the migration flow, the order of the migrations, the counts of a migration or a statement that writes the records
- `dev/knowledge/backend/schema-change-candidates.md` - How a schema load, a check and a dropdown/enum mutation build their operations and their schema, and how a load checks its operations; read before changing the operation builder, the applier or the candidate comparison
- `dev/knowledge/backend/schema-change-staging.md` - How a schema change is staged on a branch without being applied: the staging request, the calculation of the impact and its lock, the invalid operations and the schema error, `out_of_date`, the discard, and the statements that write and read a staged schema change and its impact, their locks, and the field combinations an impact refuses; read before changing `POST /api/schema/stage`, the impact calculation, the discard, `SchemaChangeStagedImpactCalculate`, `SchemaChangeStagedDiscard`, the `impact` fields of the `InfrahubSchemaChange` query, `SchemaChangeRepository.stage_schema_change`, `SchemaChangeImpactRepository` or their queries
- `dev/knowledge/backend/schema-change-data-changed.md` - How `data_changed` of a staged impact tells whether the branch or the global branch changed a node of the impact's kinds after the calculation: the kinds read, the edges that count as a change, the query that starts from the edge indexes, and the edge limit that makes it null, and what `data_changed` of a pre-merge result reads; read before changing `StagedImpactDataChangeReader`, `StagedDataChangeChecker`, `BeforeMergeDataChangeReader`, `ChangedEdgeQuery` or one of its subclasses, or the edges that a write of the data graph creates or ends
- `dev/knowledge/backend/schema-change-staged-view.md` - How `staged=true` on `GET /api/schema`, `/api/schema/summary` and `/api/schema/{schema_kind}` describes the schema that the staged schema change of a branch would produce: what it is built from, how it differs from the schema after the apply, its cache in each process and the broadcast that clears it; read before changing the staged schema view, `StagedSchemaProvider`, its cache or `RefreshRegistryStagedSchema`
- `dev/knowledge/backend/schema-change-apply.md` - How a staged schema change is applied: the request, the steps and their timestamps, the cancellations, the locks, the refusals while an apply runs or after it stopped, the recovery of a stopped apply, the merges refused while a change is staged and the schema changes refused unless forced, and the records of an apply; read before changing the apply, `SchemaChangeStagedApply`, the apply lock, the detection or the recovery of a stopped apply, the refusal of a merge of a branch with a staged change or the `force` of a schema change
- `dev/knowledge/backend/schema-change-merge.md` - How a merge applies the schema changes of both branches: the plan and its refusals, the checks before the first write, the steps, the final check, the copies on the default branch, the statuses of a merge application and what a failed merge writes; read before changing the merge of a branch with schema changes or its records
- `dev/knowledge/backend/schema-change-causes.md` - How a schema load links each migration and validation to the operations that caused it: the derivation records that steps of schema processing return, how the linker finds stated and derived causes, the tests that catch a missing record, the refusal text, and where the causes travel; read before adding or changing a step of schema processing, the path rewrite of the applier, the linker or the refusal text of a schema load or check
- `dev/knowledge/backend/schema-load.md` - How a schema load treats a `null`, a missing key and a missing `optional`: the payload walk, the clearer and its warnings, and how merge and rebase keep a value the branch cleared; read before changing what a schema file means or how a merge candidate schema is built
- `dev/knowledge/backend/graphql-execution.md` - How graphql-core resolves fields and why each query resolver opens its own database session; read before adding a GraphQL query resolver or middleware
- `dev/knowledge/backend/mutations.md` - GraphQL mutation flow, upsert and HFID derivation; read before adding or overriding a mutation
- `dev/knowledge/backend/permissions.md` - Global/object permission model, checker pipeline, change check, `applies_to` and the account group tree; read before touching authorization or replacing the change check
- `dev/knowledge/backend/ownership.md` - How the owners and the sources of a node and of its fields are stored, written, resolved and migrated; read before touching `core/ownership/` or an owner or source edge
- `dev/knowledge/backend/ownership-graphql.md` - The owner and source inputs of a mutation and their checks, the `ownership` and `sources` reads, the owner and source list filters, and the activity log entries; read before touching one of them
- `dev/knowledge/backend/ownership-given-sources.md` - The sources that profiles and object templates give: where they are stored, how a node takes them, the profile refresh and the copy from a template; read before touching the source lists of the profile applier or of a create from a template
- `dev/knowledge/backend/api-backpressure.md` - Priority-aware load shedding (admission middleware, CoDel, slot pool) and the database-stress signal; read before touching the admission layer or request prioritization
- `dev/knowledge/backend/database-sessions.md` - Why code runs queries only on a session it opened, never on the database object a process shares; read before calling `get_database()`, or passing a database object to a component
- `dev/knowledge/backend/database-priority-routing.md` - Whether the read sessions of each request priority run on the Neo4j cluster leader or on a reader (single driver, writer reads); read before changing how sessions open, the session mode of a code path, or how a request or flow run gets its priority
- `dev/knowledge/backend/authentication.md` - Authentication flow, SSO group resolution, auto-create groups; read when touching login, SSO, or LDAP
- `dev/knowledge/backend/branch-status.md` - Branch status enforcement (`BranchStatusChecker`, middleware allowlists, permission integration); read when touching branch lifecycle or write-protection
- `dev/knowledge/backend/merge-failure-recovery.md` - Failed-merge detection and range rollback, and the invariants that make a blind range revert correct; read before changing merge locking, write scoping, timestamping, or vertex metadata handling
- `dev/knowledge/backend/diff-conflicts.md` - What `resolvable` means on a diff conflict and which resolutions a rebase honors; read before gating a merge or rebase on conflict state
- `dev/knowledge/backend/merge-schema-checks.md` - Which data the schema checks of merge and rebase read (branch view vs merge view) and which constraints run in each; read before adding a constraint checker or query, or changing what merge or rebase validates
- `dev/knowledge/backend/events.md` - Events system; read when adding or changing an event
- `dev/knowledge/backend/changelog-enrichment.md` - Node changelogs and their display label and HFID enrichment for mutations, merge and rebase; read when touching `core/changelog/` or the node event payload
- `dev/knowledge/backend/async-tasks.md` - Prefect workflows, priority lanes, failure/best-effort handling; read before creating or changing a workflow
- `dev/knowledge/backend/task-workers.md` - How task workers poll, reserve, claim and start flow runs; read before changing the worker or diagnosing a run that waits before it starts
- `dev/knowledge/backend/task-manager-retention.md` - Task history and event retention settings, the task history cleanup job, stuck runs, the Prefect event-type list; read before touching Prefect's cleanup, the retention settings or the cleanup commands
- `dev/knowledge/backend/task-manager-settings.md` - How Infrahub's Prefect plugin derives the `PREFECT_*` variables from the configuration in every process, the precedence of explicit Prefect settings, the import order it needs; read before adding, changing or reading a Prefect setting, an `ENV PREFECT_*` line, or the start of the task manager
- `dev/knowledge/backend/message-bus.md` - Message bus system; read when adding or changing a message
- `dev/knowledge/backend/observability.md` - Traces, logs and Prometheus metrics (trace propagation, sampling and the temporary ratio, span masking, multiprocess gauge modes); read before adding a span, a log field or a metric, changing how processes start, or upgrading FastAPI, Prefect or an OpenTelemetry package
- `dev/knowledge/backend/telemetry.md` - Anonymous usage telemetry (categories, windowing, retention, degradation); read when adding or changing telemetry metrics or the collection window
- `dev/knowledge/backend/licensing.md` - The license service an edition replaces, the license status it reports, and the surfaces that show it; read when touching the license service, a license surface, or `INFRAHUB_LICENSE_AGREEMENT`
- `dev/knowledge/backend/webhooks.md` - Webhook delivery and failure classification; read when touching webhook delivery
- `dev/knowledge/backend/computed-attributes.md` - Jinja2 and Python-transform computed attributes, their automations and recompute paths; read when touching either
- `dev/knowledge/backend/display-labels-and-hfid.md` - Display-label and human-friendly-id derivation; read when touching either
- `dev/knowledge/backend/templates.md` - Object template generation and application; read when touching templates
- `dev/knowledge/backend/code-generation.md` - Generated-file pipeline (protocols, schema, SDK); read before/after changing event, schema, CLI, or config code
- `dev/knowledge/backend/git-sync.md` - Remote branch import/mapping, the first import of a new repository, imports that stop partway, and git error surfacing; read when touching repository sync or debugging branch-import behavior
- `dev/knowledge/backend/git-push-queue.md` - The push queue of a read-write repository: delivery, retry, abandon, the imports that wait, the regeneration barrier; read when touching the push of a merge or a path that imports the default branch
- `dev/knowledge/backend/user-checks.md` - User checks: check instances, the selection and cleanup in a proposed change, the locks and their order, the runs on the default branch and through the run mutation, definitions without a fingerprint or a query, the first runs after the upgrade; read before changing where or how a user check runs
- `dev/knowledge/backend/repository-git-state.md` - How the API server reads a repository's commit log from a worker's clone (reader protocol, factory, warm-up, `fetched_at`/`checked_at`, the git cache keys); read before changing the resolver, the reader or the read-only refs check

### Guides (How to do X)

- `dev/guides/backend/creating-events.md` - Creating new events
- `dev/guides/backend/creating-async-tasks.md` - How to create an async task, with a pre-submit checklist. Load when adding a `@task`/`@flow`.
- `dev/guides/backend/creating-messages.md` - Creating message bus messages
- `dev/guides/backend/creating-migrations.md` - Choosing a migration base class, `GRAPH_VERSION` bookkeeping, batching, transaction retry, and error handling. Load when adding a graph or schema migration, renumbering one after a rebase, or fixing data a migration got wrong.
- `dev/guides/backend/creating-permission-checkers.md` - Adding a checker to the GraphQL permission pipeline: category, registration, permission report, denial message, tests. Load when enforcing a permission that object permissions cannot express.

### ADRs (Why we decided)

- `dev/adr/0002-events-system.md` - Events system design
- `dev/adr/0003-asynchronous-tasks.md` - Async tasks design
- `dev/adr/0004-message-bus.md` - Message bus design
