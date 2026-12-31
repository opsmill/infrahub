# Backend Architecture

> Part of: `dev/knowledge/backend/`

High-level overview of the Infrahub backend architecture.

## Tech Stack

- **Framework:** FastAPI (async-first)
- **Database:** Neo4j (graph database)
- **API:** GraphQL (primary) + REST
- **Python:** Python 3 with Pydantic

## Core Concepts

### Schema-Driven Architecture

Everything in Infrahub is defined by schemas. The schema system defines what nodes exist, their attributes, relationships, and constraints.

### Git-Like Branching

Infrahub provides version control for infrastructure data. Multiple branches can exist with different data states, and changes can be diffed and merged.

### Query Pattern

All database access goes through Query classes that encapsulate Cypher queries with proper parameterization. See [query-pattern.md](query-pattern.md).

### Database Schema

The Neo4j database uses a temporal graph structure with branch support. All vertices and edges include branch and timestamp metadata for version control. See [database-schema.md](database-schema.md).

### Proposed Changes

Similar to pull requests, proposed changes allow reviewing and approving data modifications before merging.

## Layer Responsibilities

| Layer | Responsibility | Key Directories |
|-------|----------------|-----------------|
| API | HTTP handling, serialization | `api/`, `graphql/` |
| Auth | Password/SSO/LDAP login, SSO group resolution, auto-create groups | `auth/`, `ldap_auth/` |
| Core | Business logic, domain models | `core/` |
| Database | Query execution, connection mgmt | `database/` |
| Workers | Async task processing | `workers/`, `task_manager/` |
| Events | Pub/sub, triggers | `events/`, `message_bus/` |
| Webhooks | HTTP notification delivery | `webhook/` |

## Entry Points

- **Server:** `server.py` - FastAPI application factory
- **Config:** `config.py` - Pydantic settings management
- **Database:** `database/__init__.py` - `InfrahubDatabase` client
- **Registry:** `core/registry.py` - Central in-memory registry (schemas, branches, node classes); `core/__init__.py` only re-exports it

## Browser Caching

The API server tells the browser what it can reuse, with the values in `http_caching.py`:

| Response | `Cache-Control` | Why |
|----------|-----------------|-----|
| `/assets`, hash in the file name | Reuse for one year without asking | The name changes when the content changes |
| `/assets`, no hash in the file name | Ask before each reuse | An upgrade can change the content and keep the name |
| `index.html` | Ask before each reuse | It names the files under `/assets`, which an upgrade replaces. With `no-store`, the browser could not restore the page and the text typed in it when the user goes back |
| `GET /api/schema` | Ask before each reuse, in the browser only | Infrahub can require authentication to read the schema, so no shared cache may keep it. While the entity tag matches, the API server returns status 304 without a body |

An open page can still need files that an upgrade removed: a tab can stay open during the upgrade, and with `no-cache` a browser reuses
its copy of `index.html` without asking when the user goes back to the page or when the browser restores its tabs. So the web interface reloads in two cases:

- **An error reaches the error page of the router**, for example because a file is missing. Before the error page appears, `load-new-version.ts` asks the server for `index.html` and reloads if it names another entry file.
- **The entry file does not load.** No code of the web interface runs, so an inline script in `index.html` reloads the page without checking for a new version.

Both share a limit of one reload in 10 seconds, because servers with different builds can answer in turn during a rolling upgrade.
A component with its own error boundary does not reload the page, which can hold text that the user has typed.
While the browser still has every file that a page needs, the previous version keeps running until the user reloads.

`get_schema` resolves the requested branch, checks the credentials, and then reads the schema of the branch or its [staged view](schema-change-staged-view.md).
`build_read_schema_entity_tag` uses the branch hash for nodes and generics, the stored hashes of profiles and templates,
the set of requested namespaces and the Infrahub version. A match lets the server return 304 before it collects or serializes the schema objects.

Schema hashes ignore list order. This keeps the tag stable when server processes read attributes or relationships in different orders.
For the same reason, a schema load that only reorders a list, such as `order_by` or `enum`, finds no difference and keeps the previous order.

GraphQL requests use `POST`, which a browser does not cache. The web interface keeps their data in memory instead.

## See Also

### Related Knowledge

- [Testing](testing.md) - Testing infrastructure and patterns
- [Authentication](authentication.md) - Login flow, SSO group resolution, auto-create groups
- [API Backpressure](api-backpressure.md) - Priority-aware load shedding (admission layer) and the database-stress signal
- [Observability](observability.md) - Traces, logs and metrics, and the rules that keep metrics correct across worker processes
- [Events System](events.md) - Event-driven architecture
- [Async Tasks](async-tasks.md) - Background task processing
- [Message Bus](message-bus.md) - Inter-service communication
- [Computed Attributes](computed-attributes.md) - Jinja2 evaluation paths and schema registry
- [Selective Post-Merge Regeneration](selective-merge-regeneration.md) - narrowing generator/artifact regeneration to the merge's affected set
- [Object Templates](templates.md) - Template generation, application, and resource pool integration

### Guidelines

- [Python Coding Standards](../../guidelines/backend/python.md) - How to write backend code
