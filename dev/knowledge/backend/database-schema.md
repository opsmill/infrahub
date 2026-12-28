# Neo4j Database Schema

> Part of: `dev/knowledge/backend/` | Related: [Query Pattern](query-pattern.md), [Architecture](architecture.md)

Infrahub uses a temporal graph database with branch support. All queries target a specific branch and point in time.

## Branches

Every Infrahub instance has at least two branches:

| Branch | Name | Description |
|--------|------|-------------|
| Default | typically `"main"` | Source for all user branches; target for all merges |
| Global | `"-global-"` | Branch-agnostic data (user accounts, tokens); no branching/merging |

**User branches** fork from the default branch and include all default branch data at creation time (tracked by `branched_from`). Maximum depth is 2 (default + user branch).

## Vertices

### Root

Single vertex anchoring the graph.

| Property | Type | Description |
|----------|------|-------------|
| `uuid` | string | UUID |
| `graph_version` | integer | Current graph version |
| `default_branch` | string | Name of default branch |

### Branch

Represents a branch. Linked to Root via `IS_PART_OF` edge.

| Property | Type | Description |
|----------|------|-------------|
| `name` | string | Branch name |
| `branched_from` | timestamp | When branch split from default (ISO format: `2025-05-07T12:47:40.208184Z`) |

### Node

Application data nodes. Labels: `Node`, `CoreNode`, `{kind}`, plus inherited schema kinds.

| Property | Type | Description |
|----------|------|-------------|
| `uuid` | string | UUID |
| `kind` | string | Concrete node kind (also in labels) |
| `branch_support` | string | `"aware"`, `"local"`, or `"agnostic"` |

The `kind` property always holds the *concrete* kind; generic kinds exist only as labels. A Cypher
filter on `n.kind` therefore never matches a generic — it silently returns zero rows. Match
generics via labels, and remember a label-based sum double-counts nodes that inherit several of the
requested generics. When a query input must be concrete-only, accept `list[NodeSchema]` and derive
the kind strings internally, so passing a `GenericSchema` fails type-checking instead of returning
a silent zero at runtime.

### Relationship

Links two Node vertices. Label: `Relationship`.

| Property | Type | Description |
|----------|------|-------------|
| `uuid` | string | UUID |
| `name` | string | Relationship name |
| `branch_support` | string | `"aware"`, `"local"`, or `"agnostic"` |

### Attribute

Stores attribute metadata. Label: `Attribute`.

| Property | Type | Description |
|----------|------|-------------|
| `uuid` | string | UUID |
| `name` | string | Attribute name |
| `branch_support` | string | `"aware"`, `"local"`, or `"agnostic"` |

### Vertex Metadata

`Node`, `Relationship`, and `Attribute` vertices support optional metadata (set only on default/global branches):

| Property | Type | Description |
|----------|------|-------------|
| `created_by` | string? | UUID of creating user (or `"__system__"`) |
| `updated_by` | string? | UUID of last updating user (or `"__system__"`) |
| `created_at` | timestamp? | When added to default/global branch |
| `updated_at` | timestamp? | When last updated on default/global branch |

### AttributeValue / AttributeValueIndexed

Stores attribute values. Labels always include `AttributeValue`. Labels include `AttributeValueIndexed` if the value is indexed. An interrupted run of migration 084 can leave the temporary label `AttributeValueKeyPending` on values that have no `value_key`, and the next run of the migration removes it.

| Property | Type | Description |
|----------|------|-------------|
| `value` | any | The attribute value (`"NULL"` for null) |
| `is_default` | boolean | Whether this is a default value |
| `value_key` | string? | Only on values of large kinds, without `AttributeValueIndexed`: the MD5 hex digest of the serialized value |

**Sharing via `MERGE`**: `AttributeValue` nodes are de-duplicated on `value` + `is_default`. Any two attributes with identical serialized values reference the same node. Migrations that modify values must create new nodes and transfer `HAS_VALUE` edges rather than updating in place, or they risk corrupting unrelated attributes.

**Finding an existing value**: an indexed value is found through the RANGE index on `AttributeValueIndexed(value)`. Values of large kinds (TextArea, JSON, List) can exceed the size of an index entry, so they are found through the RANGE index on `AttributeValue(value_key)`, a hash computed in Python, with a single `MERGE` on `value_key`, `value` and `is_default`. A lookup on `value` alone, or one that excludes `AttributeValueIndexed` without the key, reads every `AttributeValue` vertex. Cypher cannot compute the hash, so a query that creates such a value from stored data gets the keys from Python first. Concurrent writes can leave two equal values, and a `MERGE` then returns both, so a query that links an attribute to the value it found keeps one row with `LIMIT 1`.

### Boolean

Stores boolean values for Boolean attributes and `IS_PROTECTED` metadata edges. Label: `Boolean`.

| Property | Type | Description |
|----------|------|-------------|
| `value` | boolean | `true` or `false` |

### LineageSet / NoOwner

A `LineageSet` holds the owners that have no `Node` or `Attribute` vertex to start from, the sources of a
relationship of a node, and the sources that a profile or an object template gives. `NoOwner` holds no owner: it
is the end vertex of every `HAS_OWNER` edge that means "no owner". They have no `IS_PART_OF` edge and no branch data: the edges to and
from them carry the branch and the time. See [Owners and Sources](ownership.md).

| Vertex | Property | Description |
|--------|----------|-------------|
| `LineageSet` | `identifier`, `direction` | The relationship whose owners and sources the set holds, or the relationship that a profile or an object template gives owners and sources to |
| `LineageSet` | `attribute` | The attribute that a profile or an object template gives owners and sources to |
| `LineageSet` | none | The owners and the sources that a profile or an object template gives to its nodes |
| `NoOwner` | `uuid` | Always `"no-owner"`. One vertex for the whole database |

## Edges

### Common Edge Properties

All edges have:

| Property | Type | Description |
|----------|------|-------------|
| `branch` | string | Branch name |
| `branch_level` | integer | `1` = default/global, `2` = user branch |
| `from` | timestamp | When edge became valid |
| `to` | timestamp? | When edge became invalid (`NULL` if still valid) |
| `status` | string | `"active"` or `"deleted"` |
| `from_user_id` | string? | UUID of creating user (or `"__system__"`) |
| `to_user_id` | string? | UUID of deleting user (only if `to` is set) |

Some edge types carry payload properties beyond these (`IS_RESERVED` holds the reservation's `identifier`). A query that recreates an edge on a new vertex — a migration moving edges — copies the old edge wholesale (`SET new_edge = properties(old)`), then overrides only the properties that must differ on the new edge. Rebuilding the edge from the standard branch-property map drops every payload property, including any the edge type gains later.

A rebase adds one temporary property to the edges of its branch: `rebase_previous_from`
(`REBASE_PREVIOUS_FROM_PROPERTY` in `core/query/branch.py`) holds the `from` that an edge had before the rebase set
its `from` to the rebase time. The rebase removes the property from every edge before it sets the branch `OPEN`, and a
rebase that is undone sets `from` back from the property and removes it. Only a branch that holds `rebase_started_at`
has edges with this property, so a branch whose status is `OPEN` has none: see
[Branch Status](branch-status.md#status-during-a-rebase).

### Edge Types

| Type | Pattern | Description |
|------|---------|-------------|
| `IS_PART_OF` | `(:Node)-[:IS_PART_OF]->(:Root)` | Links Node to Root |
| `IS_RELATED` | `(:Node)-[:IS_RELATED]->(:Relationship)<-[:IS_RELATED]-(:Node)` | Links two Nodes via Relationship |
| `HAS_ATTRIBUTE` | `(:Node)-[:HAS_ATTRIBUTE]->(:Attribute)` | Links Node to Attribute (one per schema-defined attribute) |
| `HAS_VALUE` | `(:Attribute)-[:HAS_VALUE]->(:AttributeValue)` | Links Attribute to value (exactly one active per branch/time) |
| `IS_PROTECTED` | `(:Attribute)-[:IS_PROTECTED]->(:Boolean)` | Protection flag for Attribute or Relationship (default: `false`) |
| `HAS_SOURCE` | `(:Node\|Attribute\|LineageSet\|Relationship)-[:HAS_SOURCE]->(:Node)` | Links a Relationship to its source Node (optional, for provenance). From a `Node`, an `Attribute` or a `LineageSet`: one edge for each source |
| `HAS_OWNER` | `(:Node\|Attribute\|LineageSet)-[:HAS_OWNER]->(:Node\|NoOwner)` | Links an Attribute, a Node or a `LineageSet` to an owner Node (optional): one edge for each own owner, or one edge to `NoOwner` when it has no owner and does not inherit owners. A Relationship has no owner |
| `HAS_LINEAGE_SET` | `(:Node)-[:HAS_LINEAGE_SET]->(:LineageSet)` | Links a Node to the owners and the sources of one of its relationships |
| `HAS_TARGET_LINEAGE_SET` | `(:Node)-[:HAS_TARGET_LINEAGE_SET]->(:LineageSet)` | Links a profile or an object template to the owners and the sources that it gives |
| `HAS_OWNER_SOURCE` | `(:Node\|Attribute\|LineageSet)-[:HAS_OWNER_SOURCE]->(:Node)` | The owners of the `Node`, `Attribute` or `LineageSet` are a copy from this object template |
| `IS_RESERVED` | `(:Node)-[:IS_RESERVED]->(:Attribute)` | Links a resource pool to what it accounts for (see [Resource Pool Reservations](#resource-pool-reservations)) |

### Attribute/Relationship Metadata Edges

`Attribute` and `Relationship` vertices have additional metadata edges:

```cypher
// Flag properties (link to Boolean vertices, mandatory)
(attr:Attribute)-[:IS_PROTECTED]->(protected:Boolean)

// Node properties (link to Node vertices, optional)
(attr:Attribute)-[:HAS_SOURCE]->(source:Node)
(attr:Attribute)-[:HAS_OWNER]->(owner:Node)
```

Same patterns apply to `Relationship` vertices:

```cypher
(rel:Relationship)-[:IS_PROTECTED]->(protected:Boolean)
(rel:Relationship)-[:HAS_SOURCE]->(source:Node)
```

| Edge | Target | Default | Purpose |
|------|--------|---------|---------|
| `IS_PROTECTED` | `Boolean` | `false` | Marks the value as protected; no permission or constraint check reads it |
| `HAS_SOURCE` | `Node` | none | Tracks data provenance (where data came from) |
| `HAS_OWNER` | `Node` or `NoOwner` | none | Tracks ownership (who is responsible for data) of an `Attribute` only. An edge to `NoOwner` means "no owner" |

A `Relationship` vertex has no `HAS_OWNER` edge: a write drops the owner given to a link, and graph migration 087
closes the owner edges that links had before. An `Attribute` vertex can have several, or one
edge to `NoOwner` for "no owner": a query that reads "the owner" of an attribute ends the edge at `(:Node)`, and
returns the owner only when exactly one such edge is active. An `Attribute` vertex can also have several active
`HAS_SOURCE` edges, and a query that reads "the source" of an attribute returns it only when exactly one is active.
The owner edges of nodes, attributes and `LineageSet` vertices, and the `HAS_SOURCE` edges of nodes, attributes and
`LineageSet` vertices, are described in [Owners and Sources](ownership.md).

### Resource Pool Reservations

A resource pool records what it accounts for with an `IS_RESERVED` edge. There are three target
shapes, one per pool kind:

| Pool kind | Pattern | What the record claims |
|-----------|---------|------------------------|
| `CoreNumberPool` | `(pool)-[:IS_RESERVED]->(:Attribute)` | The pool accounts for whatever number that attribute holds |
| `CoreIPAddressPool` | `(pool)-[:IS_RESERVED]->(:BuiltinIPAddress)` | The pool allocated that address object |
| `CoreIPPrefixPool` | `(pool)-[:IS_RESERVED]->(:BuiltinIPPrefix)` | The pool allocated that prefix object |

Write every record on the global branch (`-global-`), whichever branch the allocation was made on: an
allocation consumes the resource for the whole graph, so no other branch can be handed the same one.

An IP pool decides which values are free from the prefixes and addresses in its namespace, not from its
`IS_RESERVED` records. A value is taken while the namespace exists on at least one live branch and a node
holds the value on at least one live branch (`core/query/ipam.py::_build_allocated_values_in_windows_query`).
The pool's `resources` and `ip_namespace` relationships are branch-agnostic, so they return linked peers
from every live branch, but an allocation on a branch uses only the linked namespace and resources that
exist on that branch: the new prefix or address is created there, and its branch-aware `ip_namespace` and
its parent prefix must exist there too. A namespace missing on that branch raises `ResourceNotFoundError`,
and a pool with no resource on that branch raises `PoolExhaustedError`
(`core/node/resource_manager/ip_pool_branch.py`).

A number pool decides which numbers are free from its own `IS_RESERVED` records only. It does not look at
values objects hold outside those records, so a number set on an object without the pool stays free to
that pool until it is attached. On a unique attribute the uniqueness check refuses such a number, and saving a pool range that
overlaps another pool's range over the same kind and unique attribute is refused.
On top of the common edge properties a record carries:

| Property | Type | Description |
|----------|------|-------------|
| `identifier` | string | UUID of the object the allocation was made for |
| `allocated_values` | list of integers? | Number pools only: every number the pool allocated to that attribute, on any branch. A row of the in-use list reads `"allocated"` when its branch-resolved value is in the list and `"provided"` otherwise; an absent list reads `"allocated"` for every value |

A number pool's record carries the account that wrote it like any other edge: `from_user_id` when it
opens, `to_user_id` when it closes. Because the record is global, every write that opens or closes one
of a pool's records is a global-branch change to that pool, so the write also stamps the pool's `Node`
vertex (`updated_at` / `updated_by`) and moves the stamp it replaces into `previous_updated_at` /
`previous_updated_by` (`core/query/vertex_metadata.py`). The snapshot is what lets a merge rollback
restore the pool when a schema migration allocates numbers inside a merge window — invariant 5 in
[Merge Failure Recovery](merge-failure-recovery.md). A write that keeps a pool's live record unchanged
stamps nothing; one that closes another pool's record stamps that pool too.

Never change `allocated_values` in place: the list grows only when the pool holding the record
allocates a number it does not list yet, and that write closes the record and creates one with the
longer list, so the history is kept and the pool is stamped like any other record change. Nothing
removes a member, because the label is read only for a row whose branch-resolved value matches, so a
number the attribute no longer holds stays listed and stays inert. The label is per record and value,
not per branch, so it cannot tell a number the pool allocated on one branch from the same number a user
provided on another: both rows read `"allocated"`.

A read of the pool tracking an attribute follows the attribute's active `-global-` `IS_RESERVED` edge
and takes the pool's uuid from it, with the provenance of the value the branch holds read from
`allocated_values` as above. The read does not check that the pool node is live: a live edge implies a
live pool, because deleting a pool ends every edge it holds.

Deleting a number pool ends every live `IS_RESERVED` edge it holds in the same transaction as the
delete (`pools/number_pool_repository.py::NumberPoolRepository.delete_pool`): each edge gets `to` and
`to_user_id` set and keeps `status = "active"`, the attribute keeps its number, and no branch reports
the pool any more. Both delete paths use it, the pool delete mutation under the pool lock and the
schema synchronizer removing the pool of a `NumberPool` attribute kind. The IP pools keep their edges
on delete.

A number pool's record stores no value. Every read resolves it forward instead — from the attribute
to the values its object holds — so a record whose object holds no value in range reports nothing.
The read carries no branch filter, which is what makes a number taken while *any* branch holds it:
every live value counts, whichever branch wrote it. That forward resolution is also what frees a
number, not deleting the record — deleting the object, changing the number, or deleting the branch
that held it each free it with no cleanup write.

A change that moves an object onto a new vertex — a schema rename of the attribute, or an object
conversion — never closes the record on the old vertex, on any branch, the default branch included.
Every branch that has not taken the change, including one created before a change on the default
branch, still holds its value through the old vertex. The change writes a new global record on the new
vertex, leaves the old one open, and never writes an `IS_RESERVED` edge on a user branch. Each record
counts while it resolves to a live value, so the old one stops counting once no branch holds a value
through it.

An attribute vertex carries at most one open record. When an object conversion finds the new vertex
already held by another pool's open record, it closes that record before writing its own. Records are
global, so the attribute moves to the converting pool on every branch at once.

A pool's `IS_RESERVED` edge is closed once no branch can reach its attribute vertex — not the default
branch, not any non-deleting branch, and not a branch created before the change, which reaches the
vertex through its fork point. No separate query closes the edge: the branch-agnostic retirement queries
(`RetireNodeAgnosticFieldsQuery`, `RetireBranchAgnosticFieldsQuery`, and `AttributeRenameQuery`,
which ends with `CLOSE_UNRETAINED_AGNOSTIC_FIELDS`) also take as candidates the attributes carrying an open `-global-`
`IS_RESERVED` edge, whatever their branch support, and run the same predicate
(`core/query/agnostic_retention.py`). They close every open `-global-` edge on an unretained field; on
a branch-aware attribute the `IS_RESERVED` edge is the only one. They run where an attribute can
become unreachable: an object delete (a conversion included, since it deletes the converted object),
a merge that carries a delete across, a rebase that carries a delete or a default-branch attribute
rename across, an attribute rename, and a branch delete.

A branch delete removes only the branch's own edges, so an attribute whose every other edge is on the
deleted branch would be left holding nothing but its `-global-` `IS_RESERVED` edge: an object created
on that branch, or the new vertex of an attribute renamed on it. `BranchDataDeleter` therefore deletes
those attributes outright with `DeleteBranchReservedAttributesQuery`, alongside the other branch-only
peers and before the branch's edges are removed. Every edge except an `IS_RESERVED` edge must be on the
deleted branch; a `-global-` owning or value edge is data on every branch and keeps the vertex.

Renaming a
branch-agnostic attribute is not handled yet: the old vertex's global edges stay open for branches
that have not taken the rename, and nothing retires it once no branch uses the old name, so its
`IS_RESERVED` edge stays open. A rename also leaves the pool's `node_attribute` naming the old
attribute, and the pool's used and free reads match its reserved attributes by that name, so a value
held through the renamed vertex is unaccounted for until the pool is pointed at the new name.

## Determining Edge Activity

An edge is **active** for a query (branch + timestamp) when ALL conditions are met:

### 1. Temporal Range

```cypher
r.from < $time AND (r.to IS NULL OR r.to >= $time)
```

### 2. Status

```cypher
r.status = "active"
```

### 3. Branch Scope

| Query Branch | Branches Included | Time Used |
|--------------|-------------------|-----------|
| Default | `{"-global-", default_branch}` | Query time |
| User | `{"-global-", default_branch}` | `branched_from` time |
| | `{"-global-", user_branch}` | Query time |

### 4. Priority Resolution

When multiple edges match, select winner then validate status:

```cypher
ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
LIMIT 1
```

1. Highest `branch_level` (user branch overrides default)
2. Most recent `from` timestamp
3. `status ASC` tiebreaker (`"active"` before `"deleted"`)

### Example Query

```cypher
MATCH (n:Node)-[r:IS_PART_OF]->(root:Root)
WHERE (
    (r.branch IN ["-global-", $default_branch]
     AND r.from < $branched_from_time
     AND (r.to IS NULL OR r.to >= $branched_from_time))
    OR
    (r.branch IN ["-global-", $user_branch]
     AND r.from < $time
     AND (r.to IS NULL OR r.to >= $time))
)
WITH n, r
ORDER BY r.branch_level DESC, r.from DESC, r.status ASC
LIMIT 1
WITH n, r
WHERE r.status = "active"
RETURN n
```

Implementation: `Branch.get_query_filter_path()` in `backend/infrahub/core/branch/models.py`.

## Graph Patterns

### Node with Attributes

```cypher
(n:Node)-[:HAS_ATTRIBUTE]->(attr:Attribute)-[:HAS_VALUE]->(val:AttributeValue)
```

### Relationships Between Nodes

**Bidirectional** (default for different node types):

```cypher
(n1:Node)-[:IS_RELATED]->(r:Relationship)<-[:IS_RELATED]-(n2:Node)
```

**Unidirectional** (required for same node type):

```cypher
(n1:Node)-[:IS_RELATED]->(r:Relationship)-[:IS_RELATED]->(n2:Node)
```

Outbound on `n1`, inbound on `n2`.

A node is never its own relationship peer: instance-level self-loops (`n1` = `n2`) are unsupported.
Same-kind relationships between two distinct nodes are the supported case (the unidirectional form).

### Node Existence

```cypher
(n:Node)-[:IS_PART_OF]->(root:Root)
```

## Temporal and Branch Rules

### Soft Deletes

A writer ends an edge in one or both of two ways:

- **Close**: set `to` on a `status="active"` edge that belongs to the writer's own branch
- **Shadow**: add a `status="deleted"` edge with `from` = deletion time, so the branch no longer sees an edge that another branch owns

The two are not exclusive. Which a writer does depends on the writer:

- **Close and add a `deleted` edge, on every branch**: the data delete queries and the migrations that remove data. The `deleted` edge exists even when the closed edge is on the same branch, except for node and attribute removal over an edge that starts at the migration's timestamp (see below).
  - `NodeDeleteQuery` for the node's `IS_PART_OF` edge
  - `AttributeDeleteQuery` for the `HAS_ATTRIBUTE`, `HAS_VALUE`, `IS_PROTECTED` and `HAS_SOURCE` edges of an attribute
  - `RelationshipDeleteAllQuery` for the `IS_RELATED`, `IS_PROTECTED` and `HAS_SOURCE` edges of a relationship
  - the node removal migration (`node_remove.py`)
  - the attribute removal migrations: the node attribute removal and the profile and template attribute removal, which share `AttributeRemoveQuery`
  - the node kind update, for the edges of the old node vertex (`NodeDuplicateQuery`)
- **Close the edge of the writer's own branch, and add a `deleted` edge only over an edge of another branch**:
  - the attribute rename migration, except for `IS_RESERVED` edges, which stay global
  - the attribute kind update migration, for the `HAS_VALUE` edge
  - the relationship removal migration
- **Close the edge of the write branch, and add a `deleted` edge over an inherited edge or on the global branch**:
  `OwnerStateWriteQuery`, which replaces the owners or the sources of a node, an attribute or a `LineageSet`, and
  `NodeOwnerEdgesCloseQuery`, which the delete of a node runs for the owner edges of the node, of its attributes and
  of its `LineageSet` vertices. The `deleted` edge goes over an edge that the branch inherits, also when the branch
  has its own edge to the same peer. On the global branch, the closed edge also gets a `deleted` edge. See
  [Owners and Sources](ownership.md).

Some queries read the `deleted` `IS_PART_OF` edge to skip or find a deleted node:

- `NodeDeleteQuery` and `NodeUpdateMetadataQuery` skip a node that has one on their branch
- the relationship queries that match a source node or a node property peer skip a node that has one
- `BulkMergeNodeExistenceQuery` skips a node that has both an active and a `deleted` `IS_PART_OF` edge on the source branch
- the node count in `path_details.py` skips a node that has one
- `NodesToCheckForGlobalEdgesQuery` selects the nodes that have one on the branch within a time window, to check their branch-agnostic edges

Node removal and attribute removal only close an edge on the migrating branch that starts at the migration's timestamp, and add no `deleted` edge over it, because a `deleted` edge from the same time as the closed edge would give two paths with the same start time between the same vertices. Two writers create such an edge before these migrations run: an earlier migration of the same schema load, since all the migrations of a load run at one timestamp, and the graph merge of a branch merge, which writes the destination branch's edges at the merge timestamp and then runs the schema migrations at that same timestamp. A rebase moves the start of the branch's edges to the rebase timestamp and runs each schema step at a later timestamp of its own, so those edges do not match. Attribute removal, including its profile and template variants, applies this rule only to the five attribute edge types and leaves every other edge of the attribute vertex untouched. Node removal gives every other edge a `deleted` edge. The node kind update has no such exception.

A `status="deleted"` edge is never re-opened, and it keeps `to: NULL`, with one exception. When an owner or a source write adds back a peer that a `deleted` edge of its branch hides over an inherited edge, the write sets `to` on that `deleted` edge and creates no edge, so the branch reads the inherited edge again (see [Owners and Sources](ownership.md)). Every other writer sets `to` only to close a `status="active"` edge.

### Branch Deletion

Hard-deletes all edges on the branch and the `Branch` vertex.

### Edge Constraints

For any vertex pair:

- One edge per `(edge_type, branch, status)` combination
- At least one `status="active"` edge required
- `status="deleted"` edge requires prior `status="active"` edge on same branch OR on default branch before `branched_from`

### Valid Path Rules

- Edges must be on same branch or deeper (`branch_level` >= preceding edges)
- If any edge has `status="deleted"`, all following edges must also be deleted

## Node Lifecycle

### Creation

```cypher
// Creates IS_PART_OF edge
{status: "active", from: $creation_time, to: NULL}
```

### Deletion

```cypher
// Adds IS_PART_OF edge (sets to on existing active edge if same branch)
{status: "deleted", from: $deletion_time, to: NULL}
```

### Branch-agnostic fields on branch-aware Nodes

A `branch_support="agnostic"` Attribute or Relationship writes all of its edges on the global branch, which every branch reads. If the field is on a branch-aware Node, then deletion requires special handling because we need to check if the field is still accessible on any branch. If and only if the field is completely inaccessible, we must close the branch-agnostic field's edges on the global branch.

**Rule: every code path that can stop an object being readable must re-evaluate whether its branch-agnostic fields are still retained**, and close their global edges when they are not. This includes direct object deletion, attribute and field remove schema migrations, branch merge, branch rebase, and branch delete. If the branch-agnostic field is not reachable on any branch, then it must be closed. If the field is accessible from any branch, then it must be kept open to make sure that the object is still valid on that branch.

The predicate lives once, in `core/query/agnostic_retention.py` (`UNRETAINED_AGNOSTIC_FIELD_PREDICATE`) — reuse it, don't re-derive it. It reads the branches itself, so a query that evaluates candidates in batches (`CALL … IN TRANSACTIONS`) reads them once outside the batches into a `branch_windows` list and runs `UNRETAINED_AGNOSTIC_FIELD_EVALUATION` — the predicate without its branch read — inside each — otherwise every batch re-reads the branches, and collecting every candidate first to call the whole predicate once is what exhausted the transaction memory pool on a large branch delete. Current call sites: `Node.delete`, `AttributeRemoveQuery`, `node_relationship_remove`, `DiffMerger.merge_graph`, branch rebase (`core/branch/tasks.py`), branch delete (`core/branch/data_deleter.py`), plus migration `m078` for the pre-existing backlog. Adding a seventh deletion path means adding a seventh call site.

Take a call site's candidates from the graph unless it applies a diff: merge re-evaluates the removals its own diff carries; rebase queries the nodes whose default-branch `IS_PART_OF` edge turned `deleted` between the branch's previous fork point and the rebase, plus those owning an attribute with an open `IS_RESERVED` edge whose default-branch `HAS_ATTRIBUTE` edge a schema migration closed in the same window (`NodesToCheckForGlobalEdgesQuery`), since a rename closes that edge in place and deletes no node; branch delete queries the nodes live on the deleted branch, plus those it read from the default branch at its fork point whose existence edge has closed since. The base-branch diff is scoped to the fields the branch changed, so it omits the default-branch deletions of any node the branch did not touch.

Every call site closes edges on the global branch — that is where the field's edges live. `DiffMerger.merge_graph` is the merge-specific call site: it re-evaluates fields for nodes whose deletions the merge carries to the target and closes their global edges at the merge's `$at`. Schema-removal migrations can make the same global-branch closures during the merge window. That is why merge-failure recovery has to roll back the global branch as well as the target, and why it matches the exact `$at` there rather than the merge-start range it uses on the target branch — see [merge-failure-recovery.md](merge-failure-recovery.md).

## Attribute Updates

- Attributes are per-Node (not shared)
- Value updates modify only `(:Attribute)-[:HAS_VALUE]->(:AttributeValue)`
- `(:Node)-[:HAS_ATTRIBUTE]->(:Attribute)` changes only on Node deletion or schema updates
- Multiple Attributes can reference the same AttributeValue

## Schema Migration (Name/Namespace/Inheritance)

When a NodeSchema's `name`, `namespace`, or `inherit_from` changes, labels must be updated while preserving history.

**Node labels include:** `Node`, `CoreNode`, `{kind}`, plus all inherited GenericSchema kinds.

**Migration process:**

1. Create new Node vertices with same UUID but updated labels
2. Set all edges on old Node vertices to deleted
3. Create active edges on new Node vertices

**Result:** Multiple Node vertices with same UUID exist, but only one is active per branch/time.

**Important:** A query that reads one branch filters for the active vertex. A query that reads several branches at once finds both vertices active, because a branch created before the migration still reads the old one, so when it aggregates per node it groups by `uuid`, not by the vertex variable.

## Finding Active Nodes on Default/Global Branch

When querying for Node vertices that are active on the default or global branch (e.g., to update metadata), you must verify that the relevant edges are active. This is especially important when multiple Node vertices with the same UUID may exist due to schema migrations.

### Pattern: Active Node via Edge Path

To find Nodes that are currently active on `branch_level = 1`:

1. Filter edges by `branch_level = 1`
2. Order by `from DESC, status ASC` to get the latest edge
3. Take the first result with `LIMIT 1`
4. Verify the edge has `status = "active"` and `to IS NULL`

### Example: Active Peer Nodes for a Relationship

When a Relationship vertex may have IS_RELATED edges to more than 2 Node vertices (due to schema migrations), find only the active peer nodes:

```cypher
// Get distinct peer nodes connected via branch_level = 1 edges
CALL (rl) {
    MATCH (peer:Node)-[r_rel:IS_RELATED]-(rl)
    WHERE r_rel.branch_level = 1
    RETURN DISTINCT peer
}
WITH rl, peer
// For each peer, verify IS_RELATED edge is active
CALL (peer, rl) {
    MATCH (peer)-[r_rel:IS_RELATED]-(rl)
    WHERE r_rel.branch_level = 1
    ORDER BY r_rel.from DESC, r_rel.status ASC
    LIMIT 1
    WITH peer, r_rel
    WHERE r_rel.status = "active" AND r_rel.to IS NULL
    // Also verify IS_PART_OF edge is active (node exists)
    MATCH (peer)-[r_part:IS_PART_OF]->(:Root)
    WHERE r_part.branch_level = 1
    ORDER BY r_part.from DESC, r_part.status ASC
    LIMIT 1
    WITH peer, r_part
    WHERE r_part.status = "active" AND r_part.to IS NULL
    // Node is confirmed active, safe to update
    SET peer.updated_at = $at, peer.updated_by = $user_id
}
```

### Key Points

- **Two-edge validation**: Verify both the connecting edge (e.g., IS_RELATED) AND the IS_PART_OF edge to Root
- **DISTINCT first**: When multiple vertices may match, get DISTINCT nodes first, then validate each
- **Order then filter**: Always `ORDER BY ... LIMIT 1` first, then `WHERE status = "active"` to handle the case where the latest edge is a deletion. Do not sort on one indexed property alone before the `LIMIT`: see [Cypher Runtimes](cypher-runtimes.md#what-the-pipelined-runtime-can-fail-after-a-write-in-the-same-transaction)
- **No `to` timestamp**: `to IS NULL` ensures the edge is currently valid (not expired)

These filters apply to *any* query whose contract mentions "active" or "current" state — detection/audit queries and test helpers included; an unfiltered edge match silently counts tombstoned rows as live.

## Transaction Retry

Neo4j rejects some writes with errors that are safe to replay on a fresh transaction (a lock contention deadlock, or an entity that a concurrent transaction removed mid-statement). Infrahub retries these at the transaction layer with the `retry_db_transaction` decorator.

`retry_db_transaction(name=...)` wraps an `async` method that owns its transaction. On a retriable error — `is_retriable_db_error` accepts `TransientError` (deadlock, lock timeout) and `ClientError` with code `Neo.ClientError.Statement.EntityNotFound`, nothing else — it re-runs the whole method after an exponential backoff with jitter, configured by the `INFRAHUB_DB_RETRY_*` settings; a non-retriable error propagates immediately.

**A new session escapes the caller's transaction.** `start_transaction()` carries the current session forward, but `start_session()` builds a fresh session straight from the driver — writes made through it commit on their own, whatever transaction the caller holds, so a caller rollback keeps them. Code handed a `db` runs its queries on that `db`; a helper that opens per-task sessions for concurrency must fall back to running sequentially on the caller's `db` when `db.is_transaction`.

**The retry must run at the transaction owner.** A method decorated with `retry_db_transaction` opens the transaction it retries. Code running *inside* that transaction (a query loop, a nested helper) must let a retriable error propagate to the owner rather than catching it and returning a failed result: a caught error still leaves the transaction poisoned, so the commit fails with a non-retryable `TransactionError` and the replay never happens. Only paths that run outside any transaction (they skip the transaction wrapper and have no owner to replay them) record the error as a failure instead. Gate that choice on `db.is_transaction`.

The corollary for subclasses: the decorator is applied to a specific method, so overriding a decorated method discards it. A subclass that overrides the base's transaction-owning method and opens its own transaction has to reapply the decorator; one that delegates back to `super()` inherits the retry and must not.

This transaction-layer retry is distinct from Prefect task retry (see [Async Tasks — Failure handling](async-tasks.md#failure-handling)): a task retry re-runs the failed task with no delay between attempts, so a batch of concurrent tasks that deadlock on the same nodes retry at the same time and deadlock again. Transient database errors belong to the transaction-layer retry, which spaces replays with backoff and jitter so contending writers separate.

## See Also

- [Query Pattern](query-pattern.md) - How to write database queries
- [Architecture](architecture.md) - Backend architecture overview
- [Creating Graph Migrations](../../guides/backend/creating-migrations.md) - Transaction-owning migrations and retry
