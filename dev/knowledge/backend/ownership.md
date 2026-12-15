# Owners and Sources of Nodes

> Part of: `dev/knowledge/backend/` | Related: [Database Schema](database-schema.md), [Diff Conflicts](diff-conflicts.md)

How Infrahub stores, writes and reads the owners and the sources of a node and of its fields. The code is in
`backend/infrahub/core/ownership/`.

## Holders

A holder is the vertex that carries one list of owners or of sources. `HolderKey` (`core/ownership/models.py`)
names a holder with two values: `vertex` (`HolderVertex`) and `holds` (`HolderList`, `OWNERS` or `SOURCES`).

| Vertex | Vertex in the graph | Reached from the node by | Lists |
|---|---|---|---|
| `NODE` | the `Node` vertex | the node itself | owners, sources |
| `ATTRIBUTE` | the `Attribute` vertex | `HAS_ATTRIBUTE` | owners, sources |
| `FIELD_SET` | a `LineageSet` vertex with `identifier` and `direction` | `HAS_LINEAGE_SET` | owners, sources |
| `TARGET_SET` | a `LineageSet` vertex | `HAS_TARGET_LINEAGE_SET` | owners |

- `HolderKey` refuses sources on a `TARGET_SET`. It also gives the conversions of a holder: `for_field` and
  `field_name` between a holder and a field of a kind, `given` and `receiving` between a holder of a node and the
  holder of a profile or an object template, and `sources` from the owners to the sources of the same vertex.
- A relationship of a node has no vertex of its own, only each of its links has a `Relationship` vertex. So the
  owners and the sources of the relationship go on a `LineageSet`. The key of the set is the `identifier` and the
  `direction` of the relationship. The owners and the sources of one relationship use the same set. The sources
  belong to the whole relationship, not to each peer.
- A `TARGET_SET` holds the owners that a profile or an object template gives. Without a key, the owners go to the
  nodes. With `attribute`, or with `identifier` and `direction`, the owners go to that attribute or relationship of
  the nodes.

## Owner State

The active edges of a holder give its state (`StoredOwnerState`, `OwnerState`):

| Active edges of the holder | State |
|---|---|
| none | `INHERIT` |
| only a `HAS_OWNER` edge to `NoOwner` | `NO_OWNER` |
| one or more `HAS_OWNER` edges to owners | `OWNERS`. They win over an edge to `NoOwner` that a merge leaves active |
| `HAS_OWNER` edges, and `HAS_OWNER_SOURCE` | a copy from an object template. The state reads as `INHERIT`, the origin is `TEMPLATE` |

- "No owner" is a `HAS_OWNER` edge to the one `NoOwner` vertex (`uuid: "no-owner"`).
  `NoOwner` has no `Node` label. So a read of the owners of a holder skips this edge:
  - The read of the stored states drops the ID of `NoOwner` from the owners (`_stored_state` in
    `core/ownership/repository.py`). The diff, its labels and the changelog get their owner lists from this read.
  - A Cypher query that reads owners from a `HAS_OWNER` edge of a `Node`, `Attribute` or `LineageSet` vertex ends the
    edge at `(:Node)`, as the `owner` property of an attribute does (`NodeListGetAttributeQuery`). A query that ends
    it at any vertex returns `NoOwner` as an owner.
- The first start (`create_no_owner_vertex` in `first_time_initialization`) and the graph migration `m087` create the
  `NoOwner` vertex. The write query also has a `MERGE` for a database without it. The delete of a branch, the rebase of
  a branch and a rollback (`GraphRollbacker`) delete each vertex that keeps no edge, but not this vertex.
  `verify_graph` reports a graph that has no such vertex or more than one (`GraphCheck.NO_OWNER_VERTEX`).
- `HAS_OWNER_SOURCE` ends at the object template. Without a `HAS_OWNER` edge, the mark gives no
  state. The delete of the template, and the merge of a branch that deletes it, close the mark. The copied
  `HAS_OWNER` edges stay, so the holder then reads as its own state: `OWNERS`, or `NO_OWNER` for a
  copy of "no owner", with the origin `SELF`.
- The sources of a node are `HAS_SOURCE` edges from the `Node` vertex, the sources of an attribute are
  `HAS_SOURCE` edges from the `Attribute` vertex, and the sources of a relationship are `HAS_SOURCE` edges from its
  `LineageSet`. Sources have no "no owner" state: an empty list closes all source edges.
- The read gives the owner state of a `LineageSet` from its `HAS_OWNER` edges only. A set that holds only
  `HAS_SOURCE` edges gives no owner state, so the relationship inherits its owners
  (`OwnershipRepository.read`).
- A link has no owner. The save of a link writes no `HAS_OWNER` edge from its `Relationship` vertex, and an
  `owner` given to a link (`_relation__owner`) has no effect. The GraphQL schema marks `_relation__owner` and
  `properties { owner }` of a link as deprecated. The queries that read, diff, merge or delete a link do
  not read the `HAS_OWNER` edges of a `Relationship` vertex. The upgrade closes these edges on every branch (`m087`).
- The `HAS_SOURCE` edge of a `Relationship` vertex (the source of one link) keeps one target and is not part of this
  model. The upgrade keeps it.
  The merge of a branch that deletes a node closes the `HAS_SOURCE` edges from a `Relationship` or an `Attribute`
  vertex to that node. The `HAS_OWNER` edges from a `Node`, `Attribute` or `LineageSet` vertex and the `HAS_SOURCE`
  edges from a `Node` or `LineageSet` vertex stay, so that a list shows a deleted owner or a deleted source.
  The merge of a branch that deletes a node closes the owner edges and the source edges of its sets on the default
  branch (`BulkMergeNodeExistenceQuery`).
- A read applies one of two rules to the `HAS_OWNER` and `HAS_SOURCE` edges of a vertex:
  - From a `Node`, `Attribute` or `LineageSet` vertex, the read takes the latest edge for each peer, so several
    owners can be active together (`NodeOwnerStateReadQuery`, and the `owner` and `source` properties in
    `NodeListGetAttributeQuery`). The `HAS_SOURCE` edges of these vertices use this rule too.
  - From a `Relationship` vertex, the read takes the latest `HAS_SOURCE` edge, so the link has one source at most
    (`core/query/relationship.py`).
- The merge copies an owner edge of the branch also when its owner is deleted, and a source edge of a node or of a
  relationship also when its source is deleted, so the default branch reads the same list as the branch and the
  diff. The `HAS_OWNER_SOURCE` mark needs a live template, and the `HAS_SOURCE` edge of an attribute needs a live
  source (see Diff and Merge).
- The changelog of a merge records no change for an owner list or a source list that the default branch held just
  before the merge (`DiffChangelogCollector`). An attribute value and the source of one link have no such check: the
  changelog records them also when the default branch holds the same value.
- The diff reads the default branch changes of each node whose owners or sources changed on the branch
  (`DiffCalculator`). So a delete of the node on the default branch gives a node conflict that cannot be resolved.

## Writes

`OwnerStateWriteQuery` (`core/ownership/queries.py`) replaces the state of one holder. `NodeSourcesWriteQuery`
(`core/ownership/sources.py`) is the same query for the source edges of a node, of an attribute or of a
relationship.

- The query reads the edges with the branch of the request and writes on the write branch. The write branch is the
  global branch for a branch-agnostic node. For the owners and the sources of an attribute, the branch support of
  the attribute gives the write branch, whatever the branch support of the node.
- An edge of the write branch that is no longer in the list gets a `to` time. An edge that has a `to` time keeps
  it. A branch can read a global edge that is closed after the start of the branch, and a later `to` time would
  show the old owner again on the default branch.
- On the global branch, that edge also gets a `deleted` edge, as the delete of a node does. A branch reads a global
  edge that was open at the start of the branch, also after the global branch closes it. The `deleted` edge is later,
  so a branch made before the write reads the new state only. A later write that adds back the owner creates a new
  active edge, which is later than the `deleted` edge.
- An edge that the branch inherits gets a `deleted` edge on the branch, also when the branch has its own edge to the
  same owner. A read must apply the `deleted` edge, because the inherited edge stays open.
- The create of a branch-local attribute of a branch-agnostic node writes its edges on the global branch, and a later
  write of its value, owners or sources uses the branch of the request. So on the default branch, an owner edge or a
  source edge of the global branch on such an attribute also gets a `deleted` edge, and a branch made before the
  write still reads it. A write that adds this owner back creates an edge on the default branch.
  `verify_graph` reports the active edges of such an attribute on the default branch or on another branch
  (`GraphCheck.ATTRIBUTE_EDGE_BRANCH`), for the value, the owners and the sources alike.
- When a write adds back an owner, or the "no owner" state, that a `deleted` edge of the branch hides, the query
  gives the `deleted` edge a `to` time and creates no edge. The branch reads the inherited edge again, and a merge
  has no edge to copy. So the owner does not come back when the default branch removed it after the start of the
  branch.
- The create of an IP address, an IP prefix or a repository writes the owners in the transaction of the create, as
  the other creates do. The IPAM reconcile or the finalizer of the repository then saves the node again, and that save
  replaces the changelog that the event of the mutation reads. So these mutations copy the owner and source changes of
  the create to the changelog of that save (`copy_owner_changes` in `core/ownership/writer.py`).
- The query writes an edge to an owner only when the branch reads an `IS_PART_OF` edge of the owner vertex. Two
  rules then apply:
  - A write of a list that a user gives also needs that edge to be active, so it skips a deleted owner. The checks
    of Owner Kinds refuse a deleted owner, and a deleted source of an attribute, before the write.
  - A copy of a list that the graph stores keeps a deleted owner (`keep_deleted_owners`), because a deleted owner
    stays in the list. The object conversion (`store_owner_states`), the copy from an object template
    (`copy_from_template`) and the owner resolution of a merge (`DiffMerger._apply_owner_diff_resolutions`) use
    this rule.
- The query looks for the `LineageSet` with the same key on all branches and on each `Node` vertex of the UUID, and
  reuses it. So after a kind migration on one branch, the two branches write to the same set. It creates a set only
  for the first owner, the first "no owner" or the first source of the relationship. When the set goes back to
  inherit, or its sources are cleared, its edges close and the vertex stays. The sources stay when the relationship
  loses its last peer: only a write of `None` or of an empty list clears them.
- The query compares only the key properties of a set (`lineage_set_key_filter`), so another property on the vertex
  does not hide the set.
- The copy of the owner edges of a branch in a merge (`BulkMergeOwnershipEdgesQuery`) depends on the merge write
  block (`MergeWriteBlocker`, see [Merge Failure Recovery](merge-failure-recovery.md)), which refuses the other
  writes on the default branch and on the source branch during the merge.
- The attribute rename migration is the only other code that creates a set. It looks for the set with the new key
  in the same way, on all branches and on each `Node` vertex of the UUID. It gives no set to a node that is not
  active, with the same check of a later `deleted` `IS_PART_OF` edge as a write of owners.
- The owner queries and the attribute rename migration take no lock. So two transactions that write owners of one
  node at the same time can each read the holder before the other commits. This gives these known risks:
  - Two first writes with the same key create two sets. A read gives the owners of both sets, with no error.
    `verify_graph` reports the two sets.
  - Two writes of the same owner create two active edges to the owner. A later write closes only one of them, so
    the owner stays in the list.
  - Each write closes only the edges that it read. So two writes with different owners can leave the owners of
    both writes active. No test checks this case.
  - An owner write and a delete of the node can leave an open owner edge on the deleted node. `verify_graph`
    reports it.
  - The attribute rename migration can give a set to a node whose delete commits while the migration runs.
  - When two owner updates of one node run at the same time, and the update with the later time commits first, the
    check below refuses the other update with `QueryError`.
  - An update that runs at the same time as a delete of the node can write an active `HAS_VALUE` edge on a deleted
    attribute. `develop` has this risk too.
  - An update or a delete of a node that is already deleted raises no `NodeNotFoundError`.
- A lock that orders two owner writes must be a `SET` on a vertex that both writes change, such as the node vertex.
  Neo4j does not order two writes by the edges that they create: the create of an edge does not wait for a `SET` on
  either end vertex. An application lock (`InfrahubMultiLock`) in the mutation would not cover all the writers. Some
  writers do not run through a mutation: the IPAM reconciler writes inside the transaction of a create, after the
  create, and the migrations and the merge write with Cypher over many nodes.
- The query checks that the node is active, and then writes nothing when it is not, for every kind of holder. It
  raises `QueryError`, unless the caller sets `skip_inactive`. Only the owner resolution of a merge sets it: the
  merge skips the node and logs a warning (see Diff and Merge).
- The caller gives the write time, so a delete that commits before the query reads the node can have a later time
  than the write. The check also refuses the write when the node has a `deleted` `IS_PART_OF` edge after `$at`, on
  a branch that the branch of the query reads at `$at`. An isolated branch reads its origin branch at the start of
  the branch, so a later delete on the origin branch does not stop a write on the branch. In the same way, the check
  refuses the write when the holder has an owner edge with a `from` time after `$at` on such a branch: the write
  would not see that edge and would leave both lists active. The query does not read its own time, because each
  caller gives the time that its other writes use: the merge writes at the merge time, and a save writes the owners
  at the time of its other fields.
- `NodeOwnerEdgesCloseQuery` (the delete of a node) does not refuse a later edge. It also closes each open edge of
  the write branch with a `from` time after `$at`, so a delete with a time from its caller leaves no open owner
  edge. Such an edge gets a `to` time before its `from` time, and `verify_graph` reports it as written after the
  delete.
- `verify_graph` reports an open owner edge on a deleted attribute or on a set that its node no longer holds
  (`GraphCheck.ORPHANED_ACTIVE_EDGES`). It does not
  report a `HAS_OWNER` edge from a `Node`, `Attribute` or `LineageSet` vertex, or a `HAS_SOURCE` edge from a `Node`
  vertex, to a deleted node, also when a write adds the edge after the delete, because a copy of a list keeps a
  deleted owner. It reports such an edge from a `Relationship` vertex, and a `HAS_SOURCE` edge from an `Attribute`
  vertex, when a write adds it after the delete (`GraphCheck.EDGES_AFTER_NODE_DELETE`): the merge does not copy a
  `HAS_SOURCE` edge of an attribute to a deleted node.
- `verify_graph` reports a node that has two sets with the same key (`GraphCheck.DUPLICATE_LINEAGE_SETS`). A read
  gives the owners of both sets together, so this state gives owners that no write stored.

`OwnershipWriter` (`core/ownership/writer.py`) wraps the write of one holder of a saved node:

- It writes nothing when the holder already stores the state.
- It adds the old and the new owner IDs to the changelog of the node. The reserved field names are in
  [Diff Conflicts](diff-conflicts.md). For the owners of an attribute, the write and the merge use the same rule
  (`attribute_owners_change`): a change between one owner and none gives the `owner` property with the owner IDs, as
  the save of the `owner` property does. Any other change gives the `owners` property with the owner lists. The
  sources of an attribute follow the same rule with the `source` and the `sources` properties, also for a clear of
  several sources through the `source` property.
- It records `updated_at` and `updated_by` on the node vertex only when the write branch is the default branch or
  the global branch.
- `copy_from_template` gives a new node the owners that its object template gives, with the `HAS_OWNER_SOURCE` mark.

The save of an attribute with a new `owner` property calls the same write with one owner, so it replaces all own
owners of the attribute. A cleared `owner` property gives the inherit state. When the input of an attribute gives
`owners` and `owner` together, the attribute ignores `owner` (`Attribute.__init__` and `Attribute.from_graphql`), so
the mutation writes the owners once. The save of a new `source` property calls `NodeSourcesWriteQuery` with one
source in the same way, so it replaces all sources of the attribute, and a cleared `source` property closes all of
them. These saves call `OwnershipRepository.write`, not `OwnershipWriter`. When the input of an attribute gives
`sources` and `source` together, the attribute ignores `source` in the same way.

The `owners` and the `sources` that the input of a mutation gives next to the value of an attribute go through
`OwnerInputParser` (`core/ownership/input.py`) and `OwnershipWriter`. The parser reads `sources: []` as no source and
refuses `sources: null`. It refuses a `field_owners` or a `target_field_owners` entry for a field that the input
already gives owners to: an earlier entry, `owners` next to the value, or the deprecated `owner`. After the write of the owners or the sources of an attribute, `OwnershipWriter` sets the
`owner` or the `source` property of the attribute in memory, because the response of the mutation reads them there.

- A profile that sets the value of an attribute sets its `source` property to the profile
  (`profiles/node_applier.py`), so the sources of the attribute become the profile alone. When the profile stops
  giving the value, or a user changes the value, the clear of the `source` property closes all sources.
- When the single read of an attribute gives no owner or no source, the save reads the stored list, so that the
  changelog records the list that the write replaces (`_replace_stored_list` in `core/attribute.py`). A clear reads
  it for the owners and the sources, and a new single owner reads it too. A new single source does not read it (see
  Limits).
- On a branch, a clear can give an edge of the branch a `to` time and create no edge. The read of the update time of
  an attribute and of a node on a branch counts the `to` time of a closed edge too, so such a clear changes it
  (`_updated_edges_filter` in `core/query/node.py`).

The read of the `owner` property (`NodeListGetAttributeQuery`) gives the own owner of the attribute when it has
exactly one. It gives nothing when the attribute has several owners, no owner, or a copy from an object template: a
copy reads as inherit, so it is not an own owner. The read of the `source` property gives the source of the
attribute when it has exactly one, and nothing when it has several sources or none.

`Node.delete` closes the owner edges of the node, of its attributes and of its sets, and the edges to those sets, with
`NodeOwnerEdgesCloseQuery`. The query closes the `HAS_SOURCE` edges of the node vertex and of its sets, but not of
its attributes: the delete of an attribute (`AttributeDeleteQuery`) closes each source edge of the attribute. The query also closes each
`HAS_OWNER_SOURCE` edge that ends at the node, with the branch rules of a write: a `to` time for an edge of the write
branch, a `deleted` edge for an edge that the branch inherits. The write branch of the owner edges of a branch-aware
attribute is the branch of the query, as for a write, also when the node is branch-agnostic. A branch-agnostic
attribute of a branch-aware node uses the branch of the node, so its global owner edges stay open until the retirement
of the branch-agnostic attributes closes them. This is one more write query for each deleted node.
The query reads no holder when the node, its attributes and its sets have no owner edge, no source
edge and no template mark, and no `HAS_OWNER_SOURCE` edge ends at the node. This check reads the edges on all
branches and at all times, so a closed edge also makes the query read the holders.

## Owner Kinds

- An owner is an account or an account group (`OWNER_KINDS` in `core/ownership/input.py`). A repository is refused.
- A source in a `sources` input, of a node or of an attribute, is an account, an account group, a repository, a
  resource pool, a profile or an object template (`NODE_SOURCE_RULE`). The deprecated `source` property of an
  attribute can be a node of any kind, but it must be active (`SOURCE_RULE`).
- The create and the update of a node check the `owner` property of each attribute before the first write
  (`check_field_owner_kinds`), so a refused owner leaves the node unchanged also outside a transaction. The update
  also checks the `source` property of each attribute before the first write. The update checks only an owner or a
  source that the database does not hold yet, so a node that was deleted later does not stop the update. An owner of
  another kind, or an owner or a source that is not an active node, raises `ValidationError` with the path of the
  attribute, for example `color.owner` or `name.source`. The save of one attribute checks its own new owner or
  source too. The create of a node does not check a source.
- An owner or a source of a holder that writes on the global branch (`HolderKey.is_branch_agnostic`) must be a node
  that the branch of the request and the default branch both hold. The write query finds the node on the branch of
  the request, and the global edge is visible on all branches. On another branch, the input parser, the update check
  and the save of one attribute read the node on the default branch too. A node that only the branch holds raises
  `ValidationError` with "not found on the default branch". The create of a node with the deprecated `source` does
  not check this either.
- A link has no owner, so no write checks an `owner` given to a link.

## Resolution

`OwnershipResolver` (`core/ownership/resolver.py`) reads the nodes, their parents and their profiles. The pure
rules are in `core/ownership/resolution.py`.

- For `MAX_NODES_FOR_LINEAGE_WALK` nodes or fewer, the resolver runs one query with the walk, then one more read for
  each level of parents or profiles that the walk did not return. For more nodes, it runs one query for each level of
  parents, because the nodes of a page share their parents and the walk reads the parents again
  for each node.
- `LineageWalk` (`core/ownership/queries.py`) adds a walk to the start of `NodeOwnerStateReadQuery`. The walk goes
  from each node up to its parents. It stops at the depth limit, at a node with its own owners, and at a copy from an
  object template. It also finds the profiles of each node that takes owners from its profiles, the profiles of a
  template copy included. The query then reads the stored state of each node that the walk found.
- The walk and the read of one node find the parent with two different Cypher patterns. So the resolver checks the
  result: when a parent or a profile that the rules need is not in the result, the resolver reads it with one more
  query for each level (`_needed`). The results are then the same if the walk misses a node.
- A change of the rules must reach four places: `core/ownership/resolution.py`, `_needed`, `OwnerFilter`, and the
  walk. The first three give the result. The walk only reads ahead: it copies the rules so that one query reads all
  the nodes. When the walk misses a node that the rules need, `_needed` reads that node with one more query, so a
  walk that does not follow a change of the rules costs queries but does not change the result. `OwnerFilter` has
  no such fallback, so a change of the rules that it does not follow changes the result of the filter.

The owners that apply to a node come from the first level that has a state:

1. The own state of the node (`origin: SELF`).
2. Its profiles, in the order of `profile_priority`, then profile ID: the first profile that gives owners or
   "no owner" (`PROFILE`).
3. The copy from its object template (`TEMPLATE`).
4. Its parent, with the same order on the parent (`PARENT`). The parent is the peer of the relationship of kind
   `Parent`, otherwise the peer of the hierarchy relationship `parent`.

`OwnershipResolver.resolve_fields` gives the owners that apply to a field: its own state, its profiles by priority,
its copy from an object template, then the owners of its node (`OBJECT`, with the node as origin node). The owners
that a profile or an object template gives come from `resolve_target_ownership`, as the profile or the template
stores them.

The GraphQL `ownership` field of an attribute and of a relationship reads the owners of the field with one data loader
for the request (`graphql/resolvers/ownership.py`). A relationship of cardinality many gives each edge the reference of
the node that holds its link. Without `include_descendants`, that node is the node of the field, so the owners are read
once for the field. With `include_descendants`, the owners are read for each node that holds a link. The relationship
resolver starts the read of the owners of the field before it awaits a count or a read of the peers, so the fields of
all the parent nodes share one batch. With `include_descendants`, it starts this read early only when the query selects
`ownership` on the field, because the edges of the descendants hold other keys. A relationship of cardinality one that
asks only for `ownership` and `sources` reads no peer. The `ancestors` and `descendants` fields of a hierarchical
node share their GraphQL types with `children`, but they are not relationships and have no owners, so their
`ownership` is always null.

The GraphQL `sources` field of a node, of an attribute and of a relationship reads the stored sources with one data
loader for the request (`StoredOwnershipLoader`). The loader reads the attributes only for the `sources` of an
attribute. A field without sources, and `ancestors` and `descendants`, give an empty list. The relationship
resolvers start the read of the sources of the field early with the same rules as for `ownership`.

The `sources` of an attribute that a number pool tracks start with the pool, as the deprecated `source` does. The pool
is not a stored source: the read of the node gives it from the `IS_RESERVED` edge of the pool
(`MetadataOptions.TRACKING_POOL`), which a selection of `source` or `sources` on the attribute asks for. The
`<attribute>__source__id` filter, the diff and the `<attribute>__sources` entries of the activity log read only the
stored sources, so they do not show the pool. A client that writes back the `sources` it read stores the pool as a
source. The pool code does not clear that source, so it stays after the pool releases the number. While the pool
tracks the value, `sources` lists it once.

A profile in the `sources` of an attribute also marks its value as set by that profile: the read of the node takes
any active source edge to a profile as that mark (`is_from_profile`). If no profile of the node sets the attribute,
the profile applier of the next update resets the value to its default. The deprecated `source` input has the same
effect.

- The walk stops after `MAX_INHERITANCE_DEPTH` parents. A node with more parents and no state below the limit
  gets no inherited owner, and the resolver logs a warning with the ID of the node.
- A deleted owner stays in the list.
- `state` is always what the item itself stores, whatever the origin of the owners that apply.

## List Filters

`NodeGetListQuery` applies three filters before the pagination, so the count and the pages agree:

| Filter | Built by | Start of the Cypher |
|---|---|---|
| `node_metadata__owners__ids` | `OwnerFilter` (`core/ownership/filter.py`) | The given owners, then down to the nodes that inherit from them |
| `node_metadata__owners__isnull` | `OwnerFilter` | Every node that takes a live owner. With `true`, the nodes of the kind that are not in that set |
| `node_metadata__sources__ids` | `SourceFilter` (`core/ownership/sources.py`) | The given sources, or the nodes that the owner filter bound |

- A list query with one of these filters has no index start and no `USING SCAN` hint, because the filter binds the
  nodes first.
- `OwnerFilter` gives each node the answer of the resolver: the same parent for each kind, the same depth limit and
  the same order of profiles.
- A deleted owner does not count: the owner filter needs an active `IS_PART_OF` edge of the owner. A deleted source
  counts: the source filter checks only the source edge, as the `sources` field lists a deleted source with
  `is_deleted: true`.

## Diff and Merge

Each holder is one property of the diff, and its value is a JSON list of the sorted owner IDs or source IDs. The
owners of an attribute are the `HAS_OWNER` property of the attribute, and its sources are the `HAS_SOURCE` property.
The reserved names of the holders that are not attributes are in `core/ownership/fields.py` (see
[Diff Conflicts](diff-conflicts.md)).

- `DiffOwnerHoldersQuery` (`core/diff/query/ownership.py`) lists the holders whose owner edges changed on a branch.
  A kind migration links the old and the new `Node` vertex of a UUID to the same attribute or set. So the query keeps
  the row of the vertex whose `HAS_ATTRIBUTE`, `HAS_LINEAGE_SET` or `HAS_TARGET_LINEAGE_SET` link to the holder is the
  latest on the queried branch. The kind migration copies the owner edges and the source edges of the node to the
  new vertex, so for these holders the query keeps the row of the vertex whose `IS_PART_OF` edge is the latest on
  the queried branch. So the diff gives one node for each UUID. The query skips the `HAS_OWNER` edges to a
  repository: from the upgrade (`m087`), the reads hide a repository owner, so these edges give no change on any
  branch.
- `DiffOwnerHoldersQuery` reads the `HAS_SOURCE` edges of a node, of its branch-aware attributes and of the
  `LineageSet` of each relationship (`holder_edge_patterns` in `core/diff/query/ownership.py`). The queries that
  list the changes of the diff do not read the `HAS_OWNER` edges of an attribute, and `DiffQueryParser` skips the
  `HAS_SOURCE` paths of an attribute, so only the differ gives these properties.
- `OwnershipDiffer` (`core/diff/ownership_differ.py`) takes the field name of a set or of a node holder from the
  schema of the diff branch. For a change of the base branch, it uses the schema of the base branch when the schema
  of the diff branch does not have the kind. So after a kind migration on the base branch, different owner changes on
  both branches still give a conflict. An attribute whose only change is its owners or its sources shows as updated,
  because the attribute itself stays.
- `BulkMergeOwnershipEdgesQuery` (`core/diff/query/bulk_merge.py`) copies the owner edges of the branch as a set for
  each holder, edge type and owner. It writes the edges of a node to the `Node` vertex that is active on the target
  branch, which a kind migration on the target branch replaces. A `deleted` edge of the branch from a `Node` vertex
  closes the active edge on each `Node` vertex of the UUID. A `deleted` edge to a set (the removal of the field on
  the branch) also closes the open edges of the set on the target branch, as the merge closes the properties of a
  removed link. So an owner that the target branch added after the start of the branch does not stay open on a set
  that no node holds.
- The merge of the property edges of an attribute (`BulkMergeAttributePropertyEdgesQuery`) does not read
  `HAS_SOURCE`: `BulkMergeOwnershipEdgesQuery` copies the sources of an attribute as a set. It copies a `HAS_SOURCE`
  edge of an attribute only when the source is active on the target branch, because the merge of a node delete
  closes each edge from an attribute to that node as a source. The delete of a node, or the removal of its kind, on
  the default branch does not close these edges. So the sources of an attribute keep a node deleted on the default
  branch, and lose a node deleted on a branch once the branch merges. A deleted source of a node or of a relationship
  stays in the list.
- `ConflictsEnricher._have_same_value` (`core/diff/conflicts_enricher.py`) gives no conflict for an owner list or a
  source list with the same owner IDs on both branches, or with an update that keeps the same list.
- `core/graph/index.py` has a range index on `branch`, on `from` and on `to` of each of `HAS_OWNER_SOURCE`,
  `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`. The `HAS_OWNER` edges, "no owner" included, use the existing indexes
  `owner_branch`, `owner_from` and `owner_to`. The diff and the merge read these edges by branch,
  and the `from` and `to` indexes serve a read of the edges that changed in a time window. The server creates each
  missing index when it starts, so they need no migration.
- `OwnerDiffResolution` (`core/diff/merger/exclusion_plan.py`) is a holder whose owner conflict the branch side won.
  `DiffMerger._apply_owner_diff_resolutions` (`core/diff/merger/merger.py`) then writes the list of the branch on the
  holder, with `keep_deleted_owners` and `skip_inactive`. When the node is not active on the target branch, the merge
  skips the holder and logs a warning. For an attribute, this write records the user of the merge as the last change
  of the attribute. `DiffMergeMetadataQuery` runs after it and records the user of the change on the branch.

## Schema Changes and Kind Changes

- The kind migration (`core/migrations/query/node_duplicate.py`) copies each edge type between the node and each
  other vertex, so the owner edges and the source edges follow the node. The new `Node` vertex links to the same
  `Attribute` and `LineageSet` vertices, so the sources of the attributes and of the relationships stay. The query
  also moves each `HAS_SOURCE` edge that ends at the node, so the node stays a source of the attributes and relationships of other nodes.
- A rename or a removal of an attribute, and a removal of a relationship, close or move the `LineageSet` vertices with
  that key, with their owner edges and their source edges (`LineageSetKeyMigrationQuery`). The key is a vertex property that all branches share, so a rename gives the
  branch an edge to another set and changes no key. For an attribute of a generic, the query also reads the
  profiles and the templates of each kind that inherits the attribute (`profile_and_template_kinds`). It skips the
  template of a kind that declares its own attribute with the same name, because that template also has the label of
  the template of the generic.
  The query ends an edge of the branch of the migration. An edge of another branch, the global branch included,
  stays open and gets a `deleted` edge on the branch of the migration, as `AttributeRemoveQuery` does. So a branch
  with the schema before the change still reads the owners of the field. For a rename on the default branch, the
  new set of a branch-agnostic node gets its edges on the global branch, where a write of owners can replace them.
  On another branch, the new set gets its edges on that branch until the merge runs the migration on the default
  branch.
  When the migration has a node scope (`MigrationInput.node_ids`), the query reads only the nodes in the scope, and
  its count of changes reads the same nodes as its write.
- The removal of a kind (`core/migrations/schema/node_remove.py`) closes the owner edges and the source edges that
  start at each node of the kind, at its attributes and at its `LineageSet` vertices. For the edges that end at a node
  of the kind, it does what a delete of the node does: it closes each `HAS_OWNER_SOURCE` edge, and the `HAS_OWNER`
  and `HAS_SOURCE` edges from a node, an attribute or a `LineageSet` stay, so a removed owner or source stays in the
  list. It closes the `HAS_SOURCE` edges from a `Relationship` vertex.
- The attribute rename (`AttributeRenameQuery`) copies each edge type between the attribute and each other vertex,
  so an attribute keeps a source and an owner that are the same node.
- The attribute removal (`AttributeRemoveQuery`) ends each edge type between the attribute and each other vertex,
  so it ends a source and an owner that are the same node.
  On a branch, the query cannot read an owner that the default branch gave to the attribute after the start of the
  branch. So the merge of a deleted `HAS_ATTRIBUTE` edge closes each active owner edge and source edge of the
  attribute on the default branch (`BulkMergeNodeExistenceQuery`). An attribute that a kind migration of the branch
  moved to another `Node` vertex keeps its owners.
- The object conversion (`convert_object_type`) reads the owner states of the node in the transaction of the
  conversion, before the delete, and writes them on the new node. The read takes no lock. So when an owner write of
  the node commits after the read, the delete closes those owners and the new node gets the owners from before the
  write, with no error. The owners of an attribute or of a relationship go
  to each field of the new kind that the mapping fills from it. A field that the mapping fills with a value or with
  the default gets no owner state. The owners of a relationship that fills no field of the new kind are not copied.
  The sources of an attribute or of a relationship follow the same mapping, also when the relationship has sources and no
  owners. The sources of the node go to the new node.
  The conversion does not copy the `HAS_OWNER_SOURCE` mark, because the object template is of the old kind. So the
  new node reads the owners of a template copy as its own owners: the state `OWNERS` with the origin `SELF`, as
  after the delete of the template.

## Upgrade

The graph migration `m087` (`core/migrations/graph/m087_prepare_owners_and_sources/`) runs 4 steps in this order. Each
step changes nothing on a second run, so a run after a failure starts again at step 1.

| Step | What it does |
|---|---|
| 1 | Adds a `deleted` edge for each attribute owner of the default branch that a branch replaced, also when the default branch closed the owner edge after the start of the branch. The `deleted` edge starts at the first edge of the branch to another owner, so a read at a time between two owner writes of the branch gives one owner. It does the same for the `HAS_SOURCE` edges of attributes, because an attribute held one source in the release before. A repository that is a source gets a `deleted` edge too. The default branch does the same for an open owner edge or source edge of the global branch on a branch-local attribute of a branch-agnostic node, when the default branch wrote another owner or source |
| 2 | Closes the `HAS_OWNER` edges from attributes to repositories, on every branch, for the attributes that `ownership-report` lists: each edge of a branch, and an edge of the default or the global branch when the attribute has an open `HAS_ATTRIBUTE` edge. A branch reads the attribute of a node that the default branch deleted after the start of the branch, so the step closes an edge of a branch without this check. An edge of the default or the global branch on a deleted node or on a vertex that a kind migration replaced stays open, and no read shows it. A branch still reads an edge of the default branch that was open at the start of the branch, so the step adds a `deleted` edge for it on the branch, at the time of the upgrade. For such an edge of the global branch, the `deleted` edge goes on the global branch, as a write of owners on the global branch does. It deletes nothing, and prints the number of closed edges for each repository |
| 3 | Creates the `NoOwner` vertex |
| 4 | Closes the `HAS_OWNER` edges from `Relationship` vertices (the owners of links), on every branch, also for a link that a delete closed. The `HAS_SOURCE` edges of links stay. A branch still reads an edge of the default branch that was open at the start of the branch, so the step adds a `deleted` edge for it on the branch, at the time of the upgrade. For such an edge of the global branch, the `deleted` edge goes on the global branch. It deletes nothing, and prints the number of closed edges for each relationship identifier and branch |

`infrahub db ownership-report` (`core/ownership/report.py`) reads only vertices and edges that the release before
holds, so it runs before the upgrade. When the graph version of the database is the number of `m087` or later, the
command first prints a warning: `m087` closed the owner edges from attributes to repositories and the owner edges
from links, so the first section and the section on links are empty. Each row counts the attributes of one branch, so an attribute with an owner edge on two branches counts twice
in the total of its section. The report does not compare the branch of the `HAS_ATTRIBUTE` edge with the branch of
the owner edge. After a kind change on a branch, the new vertex shares the attribute vertex, so the report also lists
the owner edges of the default branch under the new kind. The peer kinds of a row of links come from the open
`IS_RELATED` edges of every branch, not only of the branch of the row: a peer that a branch removed still shows in
the row of that branch, and a peer that another branch added shows in it too.

## Limits

- The diff and the merge of owners read branch-aware nodes, and the branch-aware attributes of all nodes. The owners
  of a relationship field (`FIELD_SET`) follow the branch support of the node, not of the relationship.
- Of the attribute owners, the upgrade ends only the repositories (`m087`). An attribute owner of another kind that
  is not an account or an account group stays readable. `infrahub db ownership-report` lists them, by kind, before
  the upgrade. The upgrade ends the owners of all links (`m087`).
- When a save gives a new single `source` to an attribute that has several sources, the changelog records no
  previous source. The save does not read the stored list, because a profile sets the single source of each
  attribute that it fills, and the read would run for each of them. The new source replaces all sources.
- Step 1 of the graph migration `m087` skips an attribute whose owner a branch wrote and then cleared before the upgrade.
  The release before closed the edge of the branch at the clear, and added its own `deleted` edge for the owner of
  the default branch at that time. So a read on the branch at a time between the write and the clear gives two
  owners. It also skips an attribute whose branch wrote another owner and then the owner of the default branch
  again, because the branch has an open edge to that owner. A read on the branch at a time between the two writes
  gives both owners. A read at the current time gives one owner. The same holds for the sources of an attribute.
- Step 1 of `m087` skips a repository that a branch replaced, because step 2 hides the repository on that branch.
  Step 2 adds its `deleted` edge at the time of the upgrade, so a read on the branch at a time between the branch write and
  the upgrade gives both the new owner and the repository. The release before gave the new owner only. A read at
  the current time, the diff and the merge are not affected.
- The rename of a branch-agnostic attribute on the default branch writes the `HAS_ATTRIBUTE`, `HAS_VALUE` and
  `IS_PROTECTED` edges of the new attribute on the default branch, not on the global branch, so `verify_graph`
  reports `ATTRIBUTE_EDGE_BRANCH`. A second run of the same migration copies the attribute again, and `verify_graph`
  also reports `DUPLICATE_ATTRIBUTES`. The owners that a profile or an object template gives to the attribute follow
  the rename, and a second run changes no owner. The rename query writes these edges as the release before does.
- The object conversion writes the owners of the new node at a later time than the node, in the same transaction.
  A read at a time between the two gives the new node without owners.
- A branch made before the upgrade can read two owners or two sources on a branch-agnostic attribute when the
  release before changed its owner or its source on the global branch after the start of the branch. That release
  gave the old global edge a `to` time and no `deleted` edge. Step 1 of `m087` reads only the owner and source edges
  of a branch, and step 2 only the owner edges to repositories.
- The object conversion does not copy the source of one link (`_relation__source`), because the new node gets only
  the peer IDs of each relationship.
- When a branch gives a branch-agnostic source to an attribute and the source is then deleted, the attribute on that
  branch keeps the source, and the diff shows it. The merge does not copy this edge, so the default branch reads the
  list without the deleted source (`test_source_of_an_attribute_added_on_a_branch_and_then_deleted_is_not_merged`).
- The diff shows a holder that lost only its `HAS_OWNER_SOURCE` mark as an update with the same list at both ends.
  It cannot show that the origin of the owners changed from `TEMPLATE` to `SELF`.
  `DiffCombiner` compares only the owner IDs when it combines two diffs of one branch. So when the mark alone
  changes between the start of the first diff and the end of the second diff, and the owner IDs end the same, the
  combined diff shows no change, while a full diff of the same time range shows an update. The merge copies the
  edges of the branch, not the values of the diff, so the merge result does not change.
- An event stores the owners of an attribute as the `owner` or the `owners` property of the attribute, and its
  sources as the `source` or the `sources` property, in its payload only. The activity log query
  (`graphql/queries/event.py`) adds one `<attribute>__owners` entry to `attributes` for an owner property, and one
  `<attribute>__sources` entry for a source property, with the display labels. It reads the single ID of the `owner`
  or the `source` property as a list of one node. An event from before owner lists also holds these single
  properties. An automation trigger cannot match these entries, because the event has no related resource for them.
- The activity log reads the display labels of the owners and the sources on the branch of each event, with one read for
  each branch. It reads them only when the query selects the `attributes` of the events. A source can exist on one
  branch only. A global event, or an event of a deleted branch, reads them on the branch of the request.
- The global edges of a `LineageSet` that a schema change hides never close. The retirement of branch-agnostic data
  (`core/query/agnostic_retention.py`) reads only `Attribute` and `Relationship` vertices.
- A `HAS_OWNER_SOURCE` edge of the global branch stays open after the delete of a branch-aware object template.
  This is the mark of a branch-agnostic attribute of a branch-aware node. Its owners still read as a copy from the
  template.
- On a branch other than the default branch, an owner write does not change `updated_at` and `updated_by` on the
  node vertex. The vertex holds them for the default and the global branch only.
- The merge of a change of the owners of a node, of a relationship field or of a profile or object template target,
  or of the sources of a node or of a relationship, with no other change of the node, does not change
  `updated_at` and `updated_by` on the node vertex. `DiffMergeMetadataQuery` reads them only from the attributes and
  the relationships that have an edge at the time of the merge, and the owner resolution of a merge does not record
  them. A change of the owners or of the sources of an attribute changes them, because the attribute has an owner
  edge or a source edge at the time of the merge.
- After a rename of an attribute on a branch other than the default branch, a write of owners on that branch cannot
  replace the owners that a branch-agnostic profile or object template gives to the attribute. The write goes to
  the global branch and the copy of the rename is on the branch.
- A branch made before a rename of an attribute on the default branch reads the owners that a branch-agnostic
  profile or object template gives under the old name and under the new name. A branch reads the global edges at its
  start and at the current time, and the old set and the new set are two vertices. No code of this release that
  maps a holder to a field shows the new name on that branch, because the schema of the branch does not have it.
- The removal of a relationship closes only the sets whose key is the identifier of the relationship. The own set of
  the relationship on a profile or on an object template has the key `profile_<identifier>` or
  `template_<identifier>`, so it stays open. No code of this release writes such a set, and no API reads it.
- A schema update does not block writes on the branch (`core/schema/update_coordinator.py`). A write that still
  uses the schema from before the removal of a field can write owners of that field after the removal migration
  read the node, for example the copy from an object template at a create. That owner edge stays open on a set that
  the node no longer reaches, and no read shows it. The migration does not find a set that a write commits after
  the migration read.
- When a branch changes the kind of a node (a kind migration) and then merges, the default branch loses the owner
  changes of the node and the relationship changes that it made on the old `Node` vertex after the start of the
  branch. Three causes are older than the owner model: the kind migration copies only the open edges
  (`NodeDuplicateQuery`), the merge does not move the edges of the default branch to the new vertex, and
  `ConflictsEnricher` keys the nodes by UUID. The owners of an attribute are not affected, because the old and the
  new vertex share the attribute. `test_source_branch_migration.py` marks the node owner case as an expected
  failure.
- A rebase keeps every open edge of the branch and sets its `from` to the time of the rebase
  (`RebaseBranchQuery`). A `deleted` edge of the branch then closes, at the merge, an owner that the default
  branch added again after the rebase, with no change in the diff. The release before has the same problem: after
  a rebase, the merge also reverts a later value change of the default branch. `test_ownership_scenarios.py` marks
  this case as an expected failure.
- A branch that changed the owner of an attribute and then renamed the attribute before the upgrade has two open
  owner edges of the branch on the new attribute vertex, because the rename of the release before copies the latest
  edge to each owner. Step 1 of `m087` hides only an owner of a parent branch, so after the upgrade the branch reads both
  owners, and a merge copies both. The release before reads one of the two.

## Key Files

| File | Content |
|---|---|
| `core/ownership/models.py` | Holders, states and the resolved result |
| `core/ownership/constants.py` | The depth limit, the ID of the `NoOwner` vertex, and the edge types that the Cypher of the owner queries names (`HOLDER_LIST_EDGES`, `LINEAGE_SET_EDGES`) |
| `core/ownership/queries.py` | The read query, the write query and the close query |
| `core/ownership/repository.py` | `OwnershipRepository`: the reads and writes as one branch does them |
| `core/ownership/resolver.py`, `resolution.py` | The owners that apply, and the node limit of the walk |
| `core/ownership/filter.py` | `OwnerFilter`: the owner filters of a list query |
| `core/ownership/sources.py` | `SourceFilter` and the source edges |
| `core/ownership/input.py` | The kinds that can be an owner, and the checks of owner references |
| `core/ownership/writer.py` | `OwnershipWriter`: the write of one holder of a saved node |
| `core/ownership/fields.py` | The reserved field names in both directions, the value and the labels of an owner list, for the changelog and the diff |
| `core/ownership/report.py` | The data of `infrahub db ownership-report` |
| `core/diff/ownership_differ.py`, `core/diff/query/ownership.py` | The owner lists in the diff |
| `core/diff/query/bulk_merge.py` | `BulkMergeOwnershipEdgesQuery`: the merge of the owner edges |
| `core/diff/conflicts_enricher.py` | `ConflictsEnricher._have_same_value`: no conflict for the same owner list |
| `core/diff/merger/exclusion_plan.py`, `core/diff/merger/merger.py` | `OwnerDiffResolution` and `DiffMerger._apply_owner_diff_resolutions`: the owner conflicts that the branch side won |
| `core/migrations/query/lineage_set_attribute.py` | `LineageSetKeyMigrationQuery`: the `LineageSet` keys at a rename or a removal of a field |
