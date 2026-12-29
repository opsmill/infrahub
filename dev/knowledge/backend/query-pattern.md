# Query Pattern

> Part of: `dev/knowledge/backend/` | Related: [Architecture](architecture.md)

All database access in Infrahub goes through Query classes that encapsulate Cypher queries with proper parameterization, branch-awareness, and temporal versioning. Queries return typed dataclass results for type safety and clear API contracts.

## Accessing schema: inject `SchemaManager`, else `db.schema`, never `registry`

The `registry` is a legitimate in-memory cache (schemas, branches, node classes) but a global singleton imported across ~150 modules — a source of circular imports and coupling. Encapsulate and inject it instead. Preference order:

1. **Inject `SchemaManager`** into the constructor, built at the entry point (task/flow/API/CLI) — never import `registry` inside a component.
2. **`db.schema`** when injection isn't practical — temporally correct against the operation's branch/time; `registry.schema` is not.
3. **`registry.schema`** — avoid.

```python
# ✅ Best - inject SchemaManager, constructed at the entry point
class MyComponent:
    def __init__(self, schema_manager: SchemaManager) -> None:
        self.schema_manager = schema_manager

# ✅ OK - db.schema when injection isn't practical (temporally correct)
schema = db.schema.get(name="MyNode", branch=branch)

# ❌ Avoid - global singleton, loses temporal flexibility
schema = registry.schema.get(name="MyNode")
```

Components already accept `schema_manager` (the merge orchestrator, diff calculator, schema update coordinator, …); entry points still pass `registry.schema`, concentrating the access at the boundary.

Exception: `registry` stays for hot (per-request) in-memory reads where a DB round-trip is a real regression (e.g. `registry.branch`); cold paths (daily tasks) use the DB. New-code preference — don't sweep existing call sites.

When a read must reflect what a branch itself defines (a branch that removed a kind must not see it), pass `check_branch_only=True` to `schema.get`. Without it the lookup silently falls back to the default-branch schema and returns stale definitions.

## Query Lifecycle

### Initialization

Build the text of a new query in `__init__` and create the query with its constructor:

```python
query = MyQuery(branch=branch, node_id=node_id)
```

Older queries build their text in `query_init()` and are created with `await MyQuery.init(db=db, branch=branch, **kwargs)`, which calls the constructor and then `query_init()`. Do not write `query_init()` in a new query: the base method raises `NotImplementedError`, so `init()` fails on a query that builds its text in `__init__`.

Neither `__init__` nor `query_init()` sends a query to the database. When the text depends on a lookup, see [Queries Whose Shape Depends on a Lookup](query-shape-from-data.md).

### Building

Queries are built by adding Cypher clauses:

```python
def __init__(self, node_id: str, **kwargs):
    super().__init__(**kwargs)
    self.params["node_id"] = node_id
    self.add_to_query("MATCH (n:Node { uuid: $node_id })")
    self.add_to_query("WHERE n.status = 'active'")
    self.add_to_query("RETURN n.uuid AS node_uuid, n.name AS node_name")
    self.update_return_labels(["node_uuid", "node_name"])
```

| Method | Purpose |
|--------|---------|
| `add_to_query(str)` | Append Cypher clause(s) |
| `add_subquery(str, alias)` | Wrap in `CALL (alias) { }` block |
| `update_return_labels(list)` | Add labels to RETURN clause |

Constructors take primitives (ids, names, ranges, kinds) — not domain objects like a `Node` subclass. A query that reads fields off a node instance creates a two-way dependency between the query layer and the node layer; compute the primitive values at the call site and pass them in. Some legacy queries (e.g. the number-pool family) still take node objects — follow this rule for new queries rather than the sibling precedent.

### Execution

```python
await query.execute(db=db)

# Use typed results
for item in query.get_data():
    print(item.uuid)  # IDE autocomplete works
```

### Query Preview

Useful for debugging:

```python
query = MyQuery(branch=branch, node_id="abc123")
print(query.get_query())  # Preview generated Cypher
print(query.get_query(var=True, inline=True))  # With variables substituted
await query.execute(db=db)  # Execute when ready
```

## Reads must not write

Neo4j routing is selected by the **database session**, not by `QueryType`: `db.start_session(read_only=True)` opens a session with `READ_ACCESS` (which a clustered deployment can route to any replica), while a normal session uses `WRITE_ACCESS` (the primary). `QueryType.READ` / `QueryType.WRITE` drives Query execution behavior and metrics, not server selection. A read session of some request or workflow priorities can run on the writer instead: see [Database Routing by Request Priority](database-priority-routing.md).

The sessions share no bookmark, so a read-only session has no causal link to a commit made in another session or process. When a read decides to skip work after such a commit, for example a flow that runs after a merge, use a normal session so that the read goes to the primary. The profile refresh after a merge or a rebase is an example ([merge-recompute.md](merge-recompute.md#profile-refresh-after-a-merge-or-a-rebase)).

Because a read-shaped operation may run inside a read-only session, it must never write. This is a separate invariant that holds at every layer: a method named `get_*` (or any read-shaped accessor) must not create or mutate as a side effect — e.g. a `get_global()` that lazily materializes a missing row. Return a "not set" sentinel or `None`, and let the dedicated write path (a mutation, a `Repository.save`) be the only thing that creates.

## Core Patterns

### Query Naming

Each query must have a unique `name` attribute, using lowercase with dashes:

```python
class MyCustomQuery(Query):
    name = "my-custom-query"  # Unique, lowercase, dash-separated
    type = QueryType.READ
```

### Parameter Binding

All user input must be parameterized to prevent Cypher injection and enable query caching:

```python
# Good: Parameterized
self.params["uuid"] = user_provided_id
self.add_to_query("MATCH (n:Node { uuid: $uuid })")

# Bad: String interpolation (security risk)
self.add_to_query(f"MATCH (n:Node {{ uuid: '{user_provided_id}' }})")
```

### Keep Cypher readable inline

Readability of the raw query outranks deduplication. Do not extract repeated Cypher blocks into shared Python string-building helpers or fragment formatters just to avoid duplication — a query assembled from indirected fragments is much harder to read, review, and paste into a Neo4j console. Duplicating a few similar Cypher blocks inline is the accepted trade-off.

The bar for a shared fragment constant is a substantial body with several consumers: a predicate of dozens of lines composed into three or four queries earns a named constant, while a few-line `MATCH` used twice is pasted into both call sites — especially when the copies are not quite identical anyway.

A fragment that encodes a rule every consumer must apply the same way is shared even when the copies would be short, because two copies that drift apart give different answers to the same question. The branch window clauses and predicates are the case in point: which branches are live, each branch's window, and when an edge is visible or outranks another are rendered once by `backend/infrahub/core/query/branch_windows.py`, and a new query that answers across live branches uses it (see [Answer across every live branch](#answer-across-every-live-branch-use-branch_windowspy)).

### Return Labels

The RETURN clause is automatically generated from `return_labels`. Call `update_return_labels()` to specify what to return.

**Never assign a shared module-level list to `return_labels`.** `update_return_labels()` *appends* to `self.return_labels`, so assigning a module-level constant (`self.return_labels = _RETURN_LABELS`) makes every instance mutate the same list and leak labels across queries. Assign a copy: `self.return_labels = list(_RETURN_LABELS)`.

**Important:** Only return the specific properties you need, not entire nodes or relationships. This reduces data transfer and memory usage.

```python
# Good: Return only needed properties
self.add_to_query("MATCH (n:Node)-[r:REL]->(p:Peer)")
self.add_to_query("RETURN n.uuid AS node_uuid, r.branch AS rel_branch, p.uuid AS peer_uuid")
self.update_return_labels(["node_uuid", "rel_branch", "peer_uuid"])

# Avoid: Returning entire nodes transfers unnecessary data
self.update_return_labels(["n", "r", "p"])  # Returns all properties of n, r, p
```

To write the RETURN clause directly in your query, set `insert_return = False`:

```python
class MyQuery(Query):
    name = "my-query"
    type = QueryType.READ
    insert_return = False  # Disable automatic RETURN generation

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.add_to_query("MATCH (n:Node)")
        self.add_to_query("RETURN n.uuid AS uuid, n.name AS name")  # Only needed properties
        self.updated_return_labels(["uuid", "name"])
```

### Pagination

Pagination (`LIMIT`/`OFFSET`) is automatically appended based on constructor parameters, with the bounds bound as the `$query_limit` and `$query_offset` parameters rather than written into the text, so every page of a query shares one cached plan (`Query.render()` returns the text together with the parameters it needs, leaving `self.params` untouched); a query that keeps automatic pagination must not use those two parameter names for anything else. Pass `limit` and `offset` through to `super().__init__()`: `render()` appends the clause from the base `self.limit`/`self.offset`, so a subclass that keeps its own copies gets no clause.

For automatic pagination, set `order_by` on `Query` to a unique key (add `elementId(n)` as a tiebreaker when the sort property is not unique). `Query.render()` appends `ORDER BY` after `RETURN` and before the automatic `SKIP`/`LIMIT`. Without a total order, pages can skip or repeat rows. For pagination in the query text, sort directly before the relevant `SKIP`/`LIMIT`; later clauses can change an earlier order.

`CoreValidator.checks(failed_first: true)` puts failed results before other results before pagination, retaining UUID order within each group. The resolver passes an internal `OrderModel.priority` to the relationship query, which resolves the conclusion through the usual branch/time-aware attribute lookup. The argument is available on the shared validator interface and every concrete validator type. It defaults to `false` and cannot be combined with an explicit `order`; other relationship reads retain their existing ordering.

To write pagination directly in your query, set `insert_limit = False`:

> **List reads default to a page limit (e.g. `Branch.get_list` defaults to `limit=1000`).** Any check that must reason over *all* matching rows — "is any branch merging?", "are there duplicates?" — must not rely on an unbounded read of a default page. Narrow the query with a filter (a status/kind predicate) or paginate explicitly; otherwise the check silently ignores everything past the first page once the table grows.
>
> Two corollaries:
>
> - **Never derive a count with `len()` on a list read.** `len(Branch.get_list(...))` caps at the page limit and silently under-reports. Use the dedicated count method (`Branch.get_list_count`) or add one — a count query is also far cheaper than materializing the rows.
> - **A "pick the newest/best from a filtered list" reduction must page through *all* results first.** This applies to any paginated API, not just our Query classes (e.g. Prefect artifact listings): reducing over only the first page silently returns a stale or missing winner once results exceed the page size.

```python
class MyQuery(Query):
    name = "my-query"
    type = QueryType.READ
    insert_limit = False  # Disable automatic LIMIT/OFFSET

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.add_to_query("MATCH (n:Node)")
        self.add_to_query("RETURN n.uuid AS uuid, n.name AS name LIMIT 100")  # Manual pagination
```

#### Paginating a query that expands each row

The automatic clause is appended *after* the `RETURN`, so it bounds the rows a query returns, not the work it does to produce them. When a query expands each matched row — a per-row `CALL` subquery, a `collect()` over a traversal — that expansion has already run for every match by the time the automatic `LIMIT` applies, and an `ORDER BY` there forces every expanded row to be materialized before sorting. A query that must bound *that* work takes its page in the body, before the expansion:

```python
class PagedNodeFieldsQuery(Query):
    name = "paged_node_fields"
    type = QueryType.READ
    insert_limit = False

    def __init__(self, limit: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = limit
        self.params = {"page_offset": self.offset or 0, "page_limit": self.limit}
        self.add_to_query("""
        MATCH (n:Node)
        WITH n
        ORDER BY n.uuid, elementId(n)
        SKIP $page_offset
        LIMIT $page_limit
        CALL (n) {
            OPTIONAL MATCH (n)-[:HAS_ATTRIBUTE]->(a:Attribute)
            RETURN collect(DISTINCT a.name) AS attr_names
        }
        """)
        self.return_labels = ["n.uuid AS node_uuid", "attr_names"]
```

Three details make this correct:

- Type the page size as `limit: int`, not `int | None`: a query that pages itself has no meaningful unpaged mode, and a required constructor parameter says so at the call site instead of failing later.
- Read the bounds from the base class's `self.limit` and `self.offset` rather than adding parallel attributes, and bind them as query parameters. Reusing the base fields keeps one source of truth for the page size; parameters rather than interpolated literals let every page reuse one compiled plan.
- Order strictly. `SKIP`/`LIMIT` over an unordered match can return one row on two pages and another on none; `elementId(n)` breaks ties when the sort property is not unique.

`GetPathDetailsBranchQuery` in `backend/infrahub/core/migrations/query/path_details.py` is the reference implementation, driven by the caller loop in `backend/infrahub/core/migrations/helpers/attribute_recompute.py`.

#### A read without a limit runs once

`Query.execute()` runs a READ query once. With neither `limit` nor `offset`, the query has no `SKIP`/`LIMIT` and returns every row. The database layer collects every row into one list before `execute()` returns, so the whole result is in memory. Paging a read has a cost: each page after the first runs the whole query again to skip the rows before it, so a read of N rows costs about N / page size runs of the query. Page a read only to bound the work or the memory of one run, with the recipe above.

`CountingInfrahubDatabase` in `backend/tests/helpers/db_query_counter.py` counts executions and rows by query name, so a test can assert how many queries a read issues.

### Branch-Aware Edge Resolution

Every edge in the graph has branch/temporal properties (`branch`, `branch_level`, `from`, `to`, `status`). When traversing multiple edges in a single query, filter each edge independently to resolve the correct active version:

```cypher
MATCH (n:Node)-[:HAS_ATTRIBUTE]->(attr:Attribute)
CALL (n, attr) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(attr)
    WHERE %(branch_filter)s
    RETURN r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
WITH n, attr, r
WHERE r.status = "active"
```

The ordering prefers the most specific, most recent, active edge; `LIMIT 1` elects the winner, and the outer `WHERE` excludes soft-deleted edges. Get `branch_filter` via `self.branch.get_query_filter_path(at=self.at)`; pass `variable_name="r_custom"` to bind the filter to a specific edge variable. `NodeGetByHFIDQuery` chains three such subqueries (`IS_PART_OF`, `HAS_ATTRIBUTE`, `HAS_VALUE`) to resolve the active attribute value; `NodeGetListByAttributeValueQuery` chains two (`HAS_VALUE`, then `HAS_ATTRIBUTE`).

On a branch other than the default branch, rank every edge of the field, then compare the winner's target with the value you filter on. A branch that changes a value adds its own edge and leaves the default branch's edge to the old value open, so a subquery that only matches edges leading to the filter value elects that old edge on the branch. Keep the value-first form for a branch-agnostic read: its branch filter does not scope by branch, so ranking every edge would elect another branch's value. `ranks_latest_value` in `backend/infrahub/core/query/subquery.py` holds this condition.

```cypher
// ❌ on a branch: ranks only the edges to the matched value vertex
CALL (av, attr) { MATCH (av)<-[r:HAS_VALUE]-(attr) ... LIMIT 1 }
// ✅ on a branch: ranks every value edge of the attribute, then compares
CALL (attr) { MATCH (attr)-[r:HAS_VALUE]->(latest_av) ... RETURN r, latest_av ... LIMIT 1 }
WITH n, av, r, latest_av
WHERE r.status = "active" AND latest_av.value = av.value
```

The outer `MATCH` returns one row per matching edge, and the graph keeps one `HAS_ATTRIBUTE` edge per branch that touched the attribute — so an attribute edited on three branches yields three rows, and the `CALL` subquery then runs three times to elect the same winning edge. Add `WITH DISTINCT <keys>` before the `CALL` and group at the natural cardinality: an Attribute has exactly one active AttributeValue per branch/time, so group by `(n, attr)` and re-apply value predicates after the subquery. Keep the outer edge anonymous (`-[:HAS_ATTRIBUTE]->`) while you are there — binding a variable you never read does not change the row count, but it does collide with the subquery's own edge variable (see below). See [Database Schema — Key Points](database-schema.md#key-points).

The same granularity rule holds when one query reads several attribute names for a node: `UNWIND` the names and run the electing subquery once per `(node, name)` pair, so at most one row per name comes back. Matching every name in one pass without a per-name election returns each active edge it finds; with a duplicate-active bug, a reader that keys the rows by name keeps whichever arrived last instead of surfacing the fault.

Read an attribute off a node the caller already loaded at a branch and time instead of querying it again. A second query must apply the same scope: without the branch filter it matches edges on every branch, and without a time filter it matches every point in history. Run a query without these filters only from an entry point that receives no branch, such as a lookup by storage identifier.

### Cross-branch grouped attribute read

The section above resolves one branch's view. When a read needs the *same* attributes as *many* branches resolve them - a per-branch status table, a cross-branch integrity check - do not loop the single-branch query once per branch. Drive the branch set through the statement as a parameter, so the query count stays flat as branches are added:

```cypher
MATCH (n:Node) WHERE n.uuid IN $node_ids
MATCH (n)-[:HAS_ATTRIBUTE]->(a:Attribute)
WHERE a.name IN $attribute_names
WITH DISTINCT n, a
UNWIND $branch_names AS branch_name
MATCH (br:Branch {name: branch_name})
WITH n, a, branch_name,
     CASE WHEN br.branched_from < $at THEN br.branched_from ELSE $at END AS default_window
CALL (n, a, branch_name, default_window) {
    MATCH (n)-[r:HAS_ATTRIBUTE]->(a)
    WHERE (r.branch IN [branch_name, $global_branch_name] AND r.from <= $at AND r.to IS NULL)
       OR (r.branch IN [branch_name, $global_branch_name] AND r.from <= $at AND r.to > $at)
       OR (branch_name <> $default_branch_name AND r.branch = $default_branch_name
           AND r.from <= default_window AND r.to IS NULL)
       OR (branch_name <> $default_branch_name AND r.branch = $default_branch_name
           AND r.from <= default_window AND r.to > default_window)
    RETURN r
    ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
    LIMIT 1
}
```

Four things carry the pattern:

1. **`UNWIND` over the branch names, joined to `Branch`.** The row set becomes the cross product of the branch list and the matched attributes, and every branch-dependent value the election needs is read off the `Branch` node in the same pass. Index `Branch.name` (`node_indexes` in `core/graph/index.py`) before shipping such a query: without it the `MATCH (br:Branch {name: branch_name})` under the `UNWIND` compiles to a `NodeByLabelScan` under an `Apply` and rescans every branch once per unwound name, which is quadratic in the branch-set size.
2. **`WITH DISTINCT` before the election subqueries, and the node match before the `UNWIND`.** Deduplicate for the same reason as the single-branch case - one `HAS_ATTRIBUTE` edge exists per branch that touched the attribute - since the cardinality is otherwise multiplied by the branch list, running the election `branches x edges` times instead of once per `(node, attribute, branch)`. Match the nodes *above* the `UNWIND` rather than below it: a node match that sits after it shares no variable with `branch_name`, so the planner drives it as the right side of a cartesian `Apply` and repeats the uuid seek and the attribute expansion once per branch. Profiled over 200 branches, one repository and three attributes, hoisting it cut that subtree from 8,960 to 3,068 dbHits for an identical 600-row result.
3. **The per-branch visibility predicate and its fork-point window.** A branch sees edges on itself, edges on the global branch at query time, and default-branch edges as of the fork point. Substitute the fork point only when it is *earlier* than the requested time - `Branch.get_branches_and_times_to_query_global` guards the same substitution with `at > branched_from`. For a time before the branch existed the requested time is already the tighter bound, and widening the window forward to the fork would expose default-branch writes made after the time asked for. That helper additionally skips the substitution for a branch whose deprecated `is_isolated` flag is false; nothing creates such a branch any more, so a new query does not read the flag, but until the flag is removed platform-wide a query that must match the standard read byte for byte on a pre-existing branch would have to. Copy the comparison operators off `Branch.get_query_filter_path`'s branch loop - non-strict `from <=` with strict `to >` - not off the `branch_agnostic` shortcut higher in that method, whose strict `from <` drops an edge written exactly at the query time or exactly at a branch's `branched_from`.
4. **Backfill the missing branches in Python.** A branch that resolved nothing produces no row at all; there is no null row to find. Iterate the branch list you asked for and look each one up in the grouped result, rather than iterating the rows that came back.

A trap worth knowing when reasoning about what a branch "should" see: for a node kind marked `AGNOSTIC`, `BaseAttribute.get_create_data` writes an `AGNOSTIC` or `LOCAL` attribute on the **global** branch at creation time, but they diverge afterwards. An `AGNOSTIC` attribute stays global for every later write on such a node, because `get_branch_based_on_support_type` returns the global branch for it. (On an `AWARE` node it is a deletion that differs: `get_branch_for_delete` makes that edge branch-scoped.) A `LOCAL` attribute is global only at creation; its later updates land on the branch being written on. An `AWARE` attribute is global at neither - it lands on the current branch even on an `AGNOSTIC` node, at creation as at every later write. Global edges are visible from every branch regardless of fork point, so a node created *after* a branch forked still resolves the **creation** values of its global attributes on that branch; what the fork point windows is the later writes of a `LOCAL` attribute, and an `AWARE` attribute throughout. Two attributes of the same kind can therefore answer differently on the same branch purely because one is declared `LOCAL` and the other `AWARE`, so check the declared branch support before concluding a value is wrong.

Two earlier queries hold halves of this shape, and are the ones to read alongside a new instance:

- `_check_duplicate_attributes` (`infrahub/database/validation.py`) - the per-branch election with the `branched_from` window and the `branch_level DESC, from DESC, status ASC / LIMIT 1` subquery. It derives its branch set from the graph instead of taking one as a parameter, and its default-branch arm uses a strict `from <`.
- `DiffCountChanges` (`backend/infrahub/core/query/diff.py`) - the grouped read over a `branch_names` list in one statement, and the Python-side backfill: `get_num_changes_by_branch` walks `self.branch_names` and fills `0` for every branch the statement returned no row for.

### Answer across every live branch: use `branch_windows.py`

When a query asks whether *any* live branch still holds something (an allocated value, a branch-agnostic field), build its branch windows with `backend/infrahub/core/query/branch_windows.py` instead of collecting the branches inline. The module holds the one definition of a live branch and its window, so every such query agrees on it, and its predicates return false, never NULL, for the default branch's window, so they stay correct inside `none()` and `NOT`. Group the result per node by `uuid`, not by vertex: a kind migration leaves several vertices for one node (see [Schema Migration](database-schema.md#schema-migration-namenamespaceinheritance)).

```python
# ✅ one shared window definition
windows_query, windows_params = build_branch_windows_query(at=self.at, enabled=True)
visible = render_window_filter(edge="r")  # use inside any(window IN branch_windows WHERE ...)
# ❌ an inline MATCH (b:Branch) ... collect(...) that redefines which branches count
```

Read `_build_allocated_values_in_windows_query` in `backend/infrahub/core/query/ipam.py` for a complete query built this way.

### Keep a collected list out of the keys of a `DISTINCT`, a `UNION` or a grouping

Keep the list of branch windows, and any other list you collect, out of the keys of a `DISTINCT`, a `UNION` or a grouping that has many distinct rows or groups. Neo4j counts the memory of all the keys for each of them, so the memory grows with their number times the length of the list. Make the rows distinct in a subquery that does not import the list, or leave the list out of the `WITH DISTINCT` and read it again later. Inside a `COLLECT` subquery, leaving the list out is not enough: the subquery can read every outer variable, and Neo4j can add the list to the keys of a `DISTINCT` or a grouping, depending on the statistics of the graph. Make the rows distinct there in a `CALL` subquery that does not import the list, and group them with list expressions. A `UNION` in a subquery compares its rows on the imported variables too, so use `UNION ALL` there and make the rows distinct afterwards.

```cypher
// ❌ the list is a key of the DISTINCT
MATCH (n)-[:HAS_ATTRIBUTE]->(attr)
WITH DISTINCT n, attr, branch_windows
// ✅ the list stays available after the subquery, and no row is compared on it
CALL () {
    MATCH (n)-[:HAS_ATTRIBUTE]->(attr)
    RETURN DISTINCT n, attr
}
```

### Query performance

`AttributeValueIndexed` values are stored natively typed (a number attribute's `av.value` is an integer). Compare `av.value` directly in `WHERE` predicates — wrapping the property in a function (`toInteger(av.value) >= $x`) prevents Neo4j from using the index, so the query scans every row of the kind instead of seeking the matching range.

The `uuid` and `kind` indexes of a node vertex are declared on the `Node` label (`node_uuid`, `node_kind` in `backend/infrahub/core/graph/index.py`), not on its kind label. A `MATCH` anchored on a kind label alone — `MATCH (pool:%(kind)s { uuid: $pool_id })` — cannot use them and scans every vertex of that kind. Include the `Node` label too: `MATCH (pool:Node:%(kind)s { uuid: $pool_id })`, and check the plan with `EXPLAIN` when in doubt.

Every attribute with the same value and the same `is_default` flag links to one shared value vertex (see [Database Schema — AttributeValue](database-schema.md#attributevalue--attributevalueindexed)). Once a query has bound the nodes it checks, match their attributes from those nodes. A `MATCH` that names an `AttributeValueIndexed` vertex with its value lets the planner start from an index seek on that vertex and expand every attribute in the database that holds the value, even when the node in the same pattern is already bound. The cost then grows with the number of nodes sharing the value, not with the nodes being checked. Only `AttributeValueIndexed` has an index on `value`: values of the `TextArea`, `JSON`, and `List` kinds have only the `AttributeValue` label and no index. `UniquenessValidationQuery` (`core/validators/uniqueness/query/validation.py`) starts only its first subquery from the value or the peer; later subqueries check the attribute or relationship from the nodes the first one found.

When writing or modifying a query that selects vertices or edges by a property, follow [Database Indexes](database-indexes.md): check the existing indexes for each label or edge type and property, and declare only the missing indexes in the same change. Adding an index needs no migration. For selective reads across several labels, edge types, or properties, use separate hinted reads and verify their execution plans.

A read that can start from every node of a kind or from the indexed vertex of a filter chooses between them with a count: see [Start a filtered read from the filter only when a count shows it reads less](query-shape-from-data.md#start-a-filtered-read-from-the-filter-only-when-a-count-shows-it-reads-less).

A write query that writes under a condition for each row writes with `FOREACH`, not with one `CALL` subquery per condition, and keeps the `Eager` operators of its plan few: see [What write subqueries and `Eager` operators cost on the pipelined runtime](cypher-runtimes.md#what-write-subqueries-and-eager-operators-cost-on-the-pipelined-runtime).

### Cypher Variable Shadowing (Neo4j 5+)

Inside `CALL (var1, var2) { ... }` subqueries, Neo4j 5+ rejects re-declaring an imported variable:

```cypher
// ERROR: "Variable `r` already declared in outer scope"
CALL (r) {
    MATCH (a)-[r:REL]->(b)  // r is shadowed
    RETURN r
}
```

Either use different variable names inside the subquery, or return a fresh reference:

```cypher
CALL (attr) {
    MATCH (attr)-[r:HAS_VALUE]->(av)
    RETURN r
}
```

### Batched writes: server-side or driver-side

Use `CALL { ... } IN TRANSACTIONS` when the rows to write come from the graph: a `MATCH` streams the candidates and each batch commits on its own, so the transaction memory a run needs is bounded by the batch size and the fan-out of its rows, not by the dataset; a row that reaches many edges or attributes, such as `DETACH DELETE` on a high-degree vertex, still holds all of them in its batch. The branch-agnostic retirement, the rollback and the `delete_all_nodes` helper are written this way. Neo4j accepts it only in an auto-commit transaction, so a query that may run inside a caller's transaction needs a plain fallback when `db.is_transaction` is set, and Memgraph does not support it at all.

The `MATCH` that produces the rows stays outside the subquery — transform the input first, then `CALL` only the write operations:

```cypher
UNWIND $updates AS update
MATCH (attr:Attribute)-[old_r:HAS_VALUE]->(old_av)
WHERE elementId(old_av) = update.element_id
CALL (update, attr, old_r, old_av) {
    // write operations here
} IN TRANSACTIONS OF 500 ROWS
```

Add `IN n CONCURRENT TRANSACTIONS` when the batches write disjoint subgraphs, with no vertex two batches would both lock, such as a root. Add `ON ERROR RETRY THEN FAIL` when those concurrent batches can still deadlock on an incidental shared vertex, a parent link or a peer: the server replays the failed batch instead of failing the statement and leaving the client to re-run everything. Committed batches stay committed whichever `ON ERROR` mode is chosen. Per-batch progress is only visible afterwards through `REPORT STATUS AS s`, which Neo4j accepts only with `ON ERROR CONTINUE` or `ON ERROR BREAK`, so a `THEN FAIL` form rules it out.

Do not use it to push the content the batches write. A parameter that only names the rows, as in the example above, stays small, but a payload carrying every value to write travels as one parameter and sits in the outer transaction's memory before the first batch runs, and the concurrency stays inside that one statement. Driver-side batches, one `db.start_session()` per batch under a semaphore with each batch wrapped in `retry_db_transaction`, stream small messages and overlap Python parameter building with database work. They need the same caller-transaction guard: when `db.is_transaction` is set, run the batches on the caller's database one after the other, since a batch on its own session commits independently and the caller's transaction never sees it. For the diff save they were roughly twice as fast as the concurrent server-side form, whose parameter transfer alone took as long as the whole driver-side save.

## Result Dataclass Pattern

All queries must expose results through frozen dataclasses. This provides type safety, IDE autocompletion, and a clear API contract between queries and callers.

### Basic Structure

```python
from typing import Generator
from dataclasses import dataclass
from infrahub.core.query import Query, QueryResult, QueryType

@dataclass(frozen=True)
class MyQueryResult:
    """Result from MyQuery."""
    uuid: str
    name: str

class MyQuery(Query):
    name = "my-query"
    type = QueryType.READ

    def __init__(self, node_id: str, **kwargs):
        super().__init__(**kwargs)
        self.params["node_id"] = node_id
        self.add_to_query("MATCH (n:Node { uuid: $node_id }) RETURN n.uuid AS node_uuid, n.name AS node_name")
        self.update_return_labels(["node_uuid", "node_name"])

    def get_data(self) -> Generator[MyQueryResult, None, None]:
        """Yield results as typed dataclass instances."""
        for result in self.get_results():
            node_uuid = result.get_as_type("node_uuid", str)
            node_name = result.get_as_type("node_name", str)
            yield MyQueryResult(uuid=node_uuid, name=node_name)
```

### Naming Conventions

| Element | Convention | Example |
|---------|------------|---------|
| Result dataclass | `{QueryName}Result` | `NodeGetListQueryResult` |
| Query method | `get_data()` | Yields typed results as a Generator |

### Reading values out of a result

Every shape follows the same `get_data()` loop; only the accessor changes. Pick it by the column's
shape and let it do the typing, rather than indexing the raw record and casting:

| Column shape | Accessor |
|---|---|
| A scalar | `get_as_type("uuid", str)` |
| A scalar that may be absent | `get_as_optional_type("description", str)` |
| A string (shorthand, returns `str \| None`) | `get_as_str("node_uuid")` |
| A `collect(...)` list | `get_as_list_of_type("related_uuids", str)` |
| A list whose elements the caller checks one by one | `get_list("attributes")` |
| A whole node | `get_node("n")` |
| A node that may be null, such as one from an `OPTIONAL MATCH` | `get_optional_node("owner")` |
| A relationship | `get_rel("r")` |
| A `collect(...)` of nodes or of relationships | `get_node_collection("peers")`, `get_rel_collection("rels")` |

The node, relationship and list accessors raise `ValueError` when the column holds another shape.
`get("n")` returns the column unchecked, typed as `CypherValue` (every type the driver can return), so
the type checker rejects any use that assumes one shape: use it only to pass a value on unchanged.

```python
@dataclass(frozen=True)
class NodeWithPeers:
    uuid: str
    description: str | None
    peer_uuids: tuple[str, ...]  # tuple, so the dataclass can stay frozen

def get_data(self) -> Generator[NodeWithPeers, None, None]:
    for result in self.get_results():
        yield NodeWithPeers(
            uuid=result.get_as_type("uuid", str),
            description=result.get_as_optional_type("description", str),
            peer_uuids=tuple(result.get_as_list_of_type("peer_uuids", str)),
        )
```

For a query expected to yield at most one row, return `MyQueryResult | None` from a
`self.get_result()` check instead of a generator.

### Guidelines

- **Return only necessary data:** Never return entire nodes (`RETURN n`) when you only need specific properties (`RETURN n.uuid AS uuid`). This significantly reduces data transfer and memory usage.
- Use `@dataclass(frozen=True)` for immutability and hashability (NOT Pydantic)
- Flatten aggressively: replace `node.get("prop")` chains with simple attributes
- Only include fields actually used by callers
- Use tuples instead of lists for collection fields (frozen dataclass requirement)
- Use `get_as_str()`, `get_as_type()` for scalars, `get_as_optional_type()` for nullable values
- Use `Generator` return type since `get_results()` returns a generator

Use `elementId(n) AS db_id` when you need the database ID, rather than returning the full node just
to access `node.element_id` (see [Return Labels](#return-labels) for why whole-node returns waste
bandwidth and memory).

## Internals

This section documents internal implementation details. External callers should use the typed dataclass pattern above.

### Query Base Class

**Location:** `backend/infrahub/core/query/__init__.py`. The constructor also takes `branch`, `at`, `limit`/`offset`, `order_by`, `branch_agnostic` and `user_id`.

| Attribute | Purpose |
|-----------|---------|
| `query_lines` | List of Cypher clauses being built |
| `params` | Dictionary of parameterized values (`$name` → value) |
| `return_labels` | Labels to include in RETURN clause |
| `results` | List of `QueryResult` after execution |
| `branch` | Branch context for the query |
| `at` | Timestamp for time-travel queries |

### QueryResult (Internal)

> **Note:** QueryResult is for internal query implementation. Use it only inside `get_data()` methods. External callers must use typed dataclass results.

Wraps Neo4j records and provides typed access methods:

| Method | Returns | Purpose |
|--------|---------|---------|
| `get(label)` | `Neo4jNode \| Neo4jRelationship` | Get item by label |
| `get_node(label)` | `Neo4jNode` | Get node with type checking |
| `get_rel(label)` | `Neo4jRelationship` | Get relationship with type checking |
| `get_as_type(label, type)` | `type` | Get scalar as specific type |
| `get_as_optional_type(label, type)` | `type \| None` | Get optional scalar |
| `get_nodes()` | `Generator[Neo4jNode]` | Iterate all nodes |
| `get_rels()` | `Generator[Neo4jRelationship]` | Iterate all relationships |
| `get_node_collection(label)` | `list[Neo4jNode]` | Get collected nodes |

### Query Element Builders

Helper dataclasses for building Cypher patterns:

```python
# Node pattern: (n:Node:Label { uuid: $uuid })
QueryNode(name="n", labels=["Node", "Label"], params={"uuid": "$uuid"})

# Relationship pattern with direction: -[r:IS_PART_OF]->
QueryRel(name="r", labels=["IS_PART_OF"], direction=QueryRelDirection.OUTBOUND)
```

### Query Types

| Type | Enum Value | Purpose |
|------|------------|---------|
| READ | `QueryType.READ` | Select-like operations, no side effects |
| WRITE | `QueryType.WRITE` | Create/Update/Delete operations |

### Domain-Specific Queries

Specialized base classes for different domains:

| Base Class | Location | Purpose |
|------------|----------|---------|
| `NodeQuery` | `node.py` | Node CRUD with node resolution |
| `RelationshipQuery` | `relationship.py` | Relationship operations |
| `AttributeQuery` | `attribute.py` | Attribute value management |
| `DiffQuery` | `diff.py` | Change detection between branches/times |
| `StandardNodeQuery` | `standard_node.py` | Simple non-graph node CRUD |

### Design Decisions

**Database Object in Initialization:** The `InfrahubDatabase` object is passed to `query_init()` for the two reasons below, not to run queries:

1. **Schema access via database proxy:** Enables temporal queries using previous schema versions — see [Accessing schema: inject `SchemaManager`, else `db.schema`, never `registry`](#accessing-schema-inject-schemamanager-else-dbschema-never-registry).

2. **Database type abstraction:** Contains database-specific functions

   ```python
   id_func = db.get_id_function_name()  # Returns "elementId" for Neo4j
   ```

## Key Locations

| Component | Location |
|-----------|----------|
| Base classes | `backend/infrahub/core/query/__init__.py` |
| Node queries | `backend/infrahub/core/query/node.py` |
| Relationship queries | `backend/infrahub/core/query/relationship.py` |
| Attribute queries | `backend/infrahub/core/query/attribute.py` |
| Diff queries | `backend/infrahub/core/query/diff.py` |
| Subquery filters | `backend/infrahub/core/query/subquery.py` |
| Live branch windows | `backend/infrahub/core/query/branch_windows.py` |
| IPAM queries | `backend/infrahub/core/query/ipam.py` |
| Branch queries | `backend/infrahub/core/query/branch.py` |
| Standard node queries | `backend/infrahub/core/query/standard_node.py` |

## See Also

- [Database Schema](database-schema.md) - Neo4j vertex/edge structure and temporal branching rules
- [Database Indexes](database-indexes.md) - When a query needs an index, how to add one, and the read shape that uses it
- [Backend Architecture](architecture.md) - Overall backend structure
- [Testing](testing.md) - Query testing patterns
- [Python Coding Standards](../../guidelines/backend/python.md) - Dataclass conventions
