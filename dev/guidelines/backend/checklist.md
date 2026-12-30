# Backend Development Checklist

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](./python.md), [Testing Standards](./testing.md)

Key questions to consider when planning and implementing new backend features. Use this checklist during feature planning, design discussions, and implementation to ensure all critical aspects are addressed.

## Database & Schema

### Will this feature require a database migration?

Consider whether the feature will:

- Add, remove, or modify node/relationship properties in ways that the schema migrations can't resolve
- Drop or replace an index, or change a constraint (adding an index needs no migration — see [Database Indexes](../../knowledge/backend/database-indexes.md))
- Alter the graph structure or schema definitions
- Modify how data is stored in Neo4j

Plan to create a migration in `backend/infrahub/core/migrations/graph/` if any of these apply.

When adding a new migration:

- Bump `GRAPH_VERSION` in `backend/infrahub/core/graph/__init__.py` to match the new migration number
- Set the migration's `minimum_version` to the previous `GRAPH_VERSION`
- Run `uv run pytest backend/tests/unit/core/graph/test_graph_version.py` to verify consistency between `GRAPH_VERSION` and the migrations
- Batch any migration that deletes or rewrites an unbounded number of nodes, and collect failures per item instead of aborting on the first one — see [Creating Migrations, Step 3](../../guides/backend/creating-migrations.md#step-3-batching-large-datasets)

### Does this feature add or change a step of schema processing?

A step of `SchemaBranch.process` that writes a value it calculated from another value of the schema
returns a derivation record for it, so that the migration or validation of that value is linked to
the operation of the load that caused it (see
[Schema Change Causes](../../knowledge/backend/schema-change-causes.md#a-step-of-schema-processing-returns-its-derivation-records)):

- Return `list[SchemaDerivation]`, with a record for each value the step changes that has a migration
  or a validation, or that another step reads to calculate one, and add the result to the list that
  the phase returns
- Add a case to `backend/tests/unit/core/schema_change/cause_matrix_cases.py` for the property the
  step reads
- Name a step that derives nothing in `STEPS_THAT_DERIVE_NOTHING` of
  `backend/tests/unit/core/schema/test_schema_branch_processing_step_guard.py`

### How will this feature maintain graph integrity?

Design the feature to ensure:

- **Constraints are validated** before writing to the database
- **Relationship cardinality** is enforced (e.g., required relationships exist)
- **Unique constraints** are respected
- **Data consistency** is maintained across branches
- **Lock order** - a write statement locks the vertices that another write statement also writes in the same order, so the two cannot deadlock — see [Write Lock Order](../../knowledge/backend/write-lock-order.md)

## Performance & Scalability

### How many database queries will this feature require at different scales?

Plan for query efficiency and data volume by considering:

- **Database round-trips** - design to use batch queries when operating on multiple nodes; when queries cannot be merged, follow the [order of preference](calls-per-item.md#several-queries-of-the-same-shape-one-query-then-parallel-a-loop-last); keep dependent queries and queries in a caller’s transaction sequential
- **N+1 query patterns** - operate set-based in both directions: load related data in bulk, and update/delete by condition in one query instead of mutating each fetched node individually
- **Data volume per query** - avoid overquerying by fetching only necessary fields and relationships
- **Reuse loaded data** - read attributes off a node already loaded for the request instead of querying again
- **Memory footprint** - consider how much data will be held in memory during processing
- **Pagination and streaming** - plan to process large result sets incrementally when appropriate
- **Scalability testing** - consider how the feature behaves with 10, 100, 1000+ nodes
- **Benchmarks** - when the feature adds or alters a query, or changes how much work a request does, plan for a CodSpeed benchmark that covers it, added in the same change when none does — see [Writing benchmarks](../../guides/backend/writing-benchmarks.md)
- **Query optimization** - plan to use EXPLAIN in Neo4j to validate query performance; when choosing between two texts of a query, compare their elapsed time and not only their database hits — see [Compare two texts of a query](../../guides/backend/writing-benchmarks.md#compare-two-texts-of-a-query)
- **Conditional writes for each row** - plan to write them with `FOREACH`, not with one `CALL` subquery per condition, and to count the `Eager` operators of the plan — see [What write subqueries and `Eager` operators cost on the pipelined runtime](../../knowledge/backend/cypher-runtimes.md#what-write-subqueries-and-eager-operators-cost-on-the-pipelined-runtime)
- **Indexes** - when a new or modified query selects vertices or edges by a property, check that an index on that property exists for every label or edge type it reads, and declare the missing index in the same change; adding an index needs no migration — see [Database Indexes](../../knowledge/backend/database-indexes.md)

## Security & Access Control

### What permissions will be needed to restrict access to this feature?

Plan the access control requirements:

- **Authentication requirements** - will this require a logged-in user?
- **Role-based access control** - should only certain roles have access?
- **Object-level permissions** - should users only access/modify their own resources?
- **Branch permissions** - are branch-specific restrictions needed?

## Configuration

### Does this feature add a setting to `infrahub.config.Settings`?

A new setting must be reachable from every Compose entry point, and the two files are maintained
differently:

- The root `docker-compose.yml` env block is **generated** from the `Settings` classes and
  CI-validated — regenerate it with `uv run invoke release.validate-dockercomposeenv`
- `development/docker-compose.yml` forwards each `INFRAHUB_*` variable through a **hand-maintained**
  anchor that nothing generates or validates — add the mapping yourself, or the setting is
  documented but untunable in the dev stack

## Error Handling & User Experience

### How will users be informed when the feature fails?

Plan error handling to include:

- **Meaningful exceptions** with clear error messages
- **Appropriate logging** - use structured logging for debugging
- **User-friendly messages** - avoid exposing internal implementation details
- **Actionable guidance** - help users understand how to resolve the issue

## Branching & Multi-Tenancy

### How will this feature behave with branch-agnostic nodes?

Branch-agnostic nodes exist across all branches. Plan for:

- **Cross-branch impact** - will changes affect all branches or only the current branch?
- **Branch-specific overrides** - should these be allowed or prevented?
- **Merge behavior** - how should merges handle branch-agnostic data?
- **UI indicators** - how will users understand branch-agnostic behavior?

## Documentation & SDK

### What documentation will this feature require?

Plan for documentation updates:

- **New features or APIs** - plan to document in `docs/`
- **Behavior changes** - identify existing docs that need updates
- **GraphQL schema changes** - plan to regenerate schema docs
- **Configuration options** - document in relevant guides

### Will this feature require SDK changes?

Consider SDK implications:

- **New API endpoints or custom GraphQL queries/mutations** - plan to expose in Python SDK
- **Request/response models** - identify SDK types that need updates
- **Authentication flow changes** - plan SDK auth updates
- **New mutations** - design SDK helper methods

The Python SDK is in `python_sdk/` (Git submodule).

## Testing & Code Quality

### How will this feature be tested?

List the ways the change can break, and plan a test for each one that no existing test detects:

- **Tier** - use the smallest tier that detects the failure; do not repeat the test at each tier
- **Edge cases** - plan error conditions, empty data and large datasets that the changed code handles
- **Branch scenarios** - plan the default branch and a user branch when the changed code reads or
  writes data per branch

See [Redundant coverage](./testing.md#redundant-coverage).

### How will naming align with existing code patterns?

Plan to follow established patterns:

- **Existing naming conventions** - review similar functions before implementing
- **Consistent verb patterns** - use `create_`, `update_`, `delete_`, `get_`, `list_`
- **Standard parameter names** - use `db`, `node_id`, `branch_name` consistently
- **Domain language** - choose names that match terminology from the domain model

## Telemetry

<!-- Extracted from specs/infp-631-resource-telemetry on 2026-10-08 -->
### Does this feature change the telemetry payload?

The receiving service already ingests the payload and charts some fields over time, so a change
must keep every existing reading valid:

- **Never change what an existing field means**, even when its key and type stay the same. Narrowing
  what a count covers breaks the series built on it.
- **Put new information in new blocks** that follow the existing convention, for example a block
  with its own `total` and `active` next to `workers`, rather than new fields that redefine an old
  block.
- **Raise `payload_format` only after the receiving service confirms** it accepts the change; until
  then the additions ship under the existing version.
- **Report `null` for a figure that could not be read**, never `0` and never a fallback that could
  overstate it.

See [ADR 0021](../../adr/0021-resource-allocation-telemetry.md) and
[Telemetry](../../knowledge/backend/telemetry.md).

## See Also

- [Python Coding Standards](./python.md) - Python coding conventions
- [Testing Standards](./testing.md) - Testing patterns and best practices
- [Backend Architecture](../../knowledge/backend/architecture.md) - Backend architecture overview
