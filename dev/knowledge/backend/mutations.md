# Mutations

> Part of: `dev/knowledge/backend/` | Related: [display-labels-and-hfid.md](display-labels-and-hfid.md), [architecture.md](architecture.md)

GraphQL mutations for creating, updating, upserting, and deleting nodes. All mutations are transaction-wrapped and use locking for constraint safety.

## Mutation Dispatch

**Location:** `backend/infrahub/graphql/mutations/main.py`

`InfrahubMutationMixin.mutate()` dispatches based on class name:

| Suffix | Method | Flow |
|--------|--------|------|
| `Create` | `mutate_create()` | `create_node()` -> `Node.new()` -> `Node.save()` |
| `Update` | `mutate_update()` | `Node.load()` -> `Node.from_graphql()` -> `Node.save()` |
| `Upsert` | `mutate_upsert()` | Find-or-create, then create or update path |
| `Delete` | `mutate_delete()` | Load -> delete |

Before the dispatch, `read_relationship_inputs` replaces each relationship object of the input with its peers. See
[Owners and Sources in GraphQL](ownership-graphql.md#inputs).

## Create Flow

```
mutate_create()
  -> create_node()                    # create.py
       -> preview node (process_pools=False) for lock calculation, with the id of the node to create
       -> read_template_components()   # template only: the subtemplates, read a level at a time
       -> get_template_pool_lock_names()  # template only: the pool locks of the object and its components
       -> acquire InfrahubMultiLock
       -> _do_create_node()
            -> NodeMutationContext     # records the other nodes the mutation writes, for events
            -> Node.new()
                 -> _process_fields()  # validates, hydrates attrs & rels
                 -> _process_macros()  # evaluates mandatory computed attrs
            -> NodeConstraintRunner.check()
            -> NodeProfilesApplier.apply_profiles()  # if the node has profiles
                 -> _process_macros()  # again, if the profiles changed a field
            -> Node.save()
                 -> resolve_relationships()  # loads peers with extra_filters
                 -> _create()
                      -> add_human_friendly_id()
                      -> add_display_label()
                      -> NodeCreateAllQuery  # bulk Neo4j insert
            -> create_components()  # template instantiation, created depth first
  -> emit NodeCreatedEvent
```

## Update Flow

```
mutate_update()
  -> NodeManager.find_object()       # by id or hfid
  -> _call_mutate_update()
       -> preview object for lock calculation
       -> acquire InfrahubMultiLock
       -> mutate_update_object()
            -> Node.from_graphql()    # applies new data to loaded node
                 -> attribute.from_graphql()  # update attrs in-place
                 -> RelationshipManager.update()  # see below
            -> NodeConstraintRunner.check(updated fields only)
            -> Node.save(fields=[changed fields])
                 -> resolve_relationships()
                 -> _update()
                      -> attr.save() for each changed attribute
                      -> rel.save() for each changed relationship
                      -> _recompute_local_jinja2()  # Jinja2 computed attrs (dependency-ordered, skips on upstream failure)
                      -> _recompute_hfid()           # if needs_update()
                      -> _recompute_display_label()  # if needs_update()
  -> emit NodeUpdatedEvent
```

## Upsert Flow

An upsert that updates a node calls `_call_mutate_update()`, never `mutate_update()`. In a mutation
class, put what every update needs, such as a value derived from the input, in an override of
`_call_mutate_update()`, and check that the `mutate_update()` of the class calls it.

```
mutate_upsert()
  -> identify node by (in priority order):
       1. "id" in data -> load by UUID
       2. default_filter (no HFID) -> MutationNodeGetterByDefaultFilter
       3. "hfid" in data -> load by human_friendly_id
  -> if found: _call_mutate_update()
  -> if not found:
       -> mutate_create()
       -> on HFIDViolatedError (concurrent create race):
            -> load node by ID from exception
            -> _call_mutate_update(skip_uniqueness_check=True)
            -> handle file idempotency (checksum comparison)
```

## What a mutation reports

A mutation payload sets `action` and `affected_nodes` only when the request selects them
(`graphql/mutations/report.py::selected_report_fields`). `action` says what happened to the node the
request names:

| Mutation | `action` |
|----------|----------|
| Create | CREATED |
| Update | UPDATED when the node's changelog has changes, else UNCHANGED |
| Upsert | CREATED when the upsert created the node, else as Update |
| `RelationshipAdd`, `RelationshipRemove` | UPDATED when the source changelog has changes, else UNCHANGED |
| `InfrahubUpdateDisplayLabel`, `InfrahubUpdateHFID`, `InfrahubUpdateComputedAttribute` | UPDATED when the new value differs from the stored one, else UNCHANGED |
| Delete | no field |

An upsert that finds an existing node and changes nothing reports UNCHANGED, although the dispatcher
still passes the action UPDATED to the event builder. Decide `action` from the changelog, not from
the dispatch action. `affected_nodes` is built from the events the mutation sends; see
[Events](events.md#the-list-of-affected-nodes).

IP prefix and IP address mutations build their events from the copy of the node that the IPAM
reconciler saves, so their list is only as complete as those events:

- creating an IP address that no prefix contains sends no event, so it reports CREATED and `[]`;
- template components, pool allocations and group memberships set at creation get no events;
- the prefixes and addresses the reconciler moves under a new parent get no events, nor do their
  old and new parents.

A fix belongs in the IPAM events; the list then follows with no change to the report.

## Nodes a mutation writes besides its main node

Record each node the mutation writes outside the main node's save on the node the mutation returns,
with the action applied, so it gets its own event (see [Events](events.md#events-a-mutation-sends)):

- `create_node()` records template components and resource pool allocations itself.
- Any other write calls `Node.record_mutation_write(node, action)`, as the number pool and range
  mutations do for the ranges and the pool they write.

The records live on the returned node, so a retried attempt discards the records of a failed one
along with its node.

## Number pool values for existing nodes

A schema change that adds a NumberPool attribute, and the repair of missing number pool rows, give
existing nodes their numbers through `pools/existing_node_numbers.py`. It reads each node's division
with `NodeNumberPoolDivisionReader`, the reader the create path uses, so an existing node gets the
number a create would give it. It loads the nodes with only their id, the numbered attribute and the
fields that hold the pool's scope elements, so the peers of a relationship element are read once for
the whole set of nodes rather than once per node. The pre-load check that refuses a pool smaller than the kind's node
count skips scoped pools, because their limit applies to each division; the allocation raises when
one division runs out.

## Transaction Retry

`retry_db_transaction` (in `backend/infrahub/database/__init__.py`) replays the *entire* wrapped
function when Neo4j raises a `TransientError` — or a `ClientError` coded
`Neo.ClientError.Statement.EntityNotFound`. Its placement is therefore semantics-bearing, not
decoration:

- Wrap only a scope whose writes are fully contained in a transaction the retry can roll back. The
  create path is the trap: `create_node()` commits its own transaction and then does post-commit
  work (response reads), so a decorator on the whole mutation replays a commit that
  already succeeded and creates a duplicate node. The update path keeps its response build inside
  `db.start_transaction()`, which is what makes it replay-safe.
- Skip the retry when `db.is_transaction` — a caller-supplied transaction is already failed after a
  `TransientError`, and replaying inside it raises instead of recovering; the caller owns the retry.
- Check whether an already-retried caller reaches the code: nested retries multiply attempts.
  Upsert is the case to watch, and today it is safe — it reaches only the undecorated
  `mutate_create` and `_call_mutate_update`, never the decorated `mutate_update`, so it is the
  single retry point. Routing it through a decorated method would start multiplying attempts.

## Relationship Resolution During Mutations

### RelationshipManager.update()

**Location:** `backend/infrahub/core/relationship/model.py`

When updating relationships, the manager compares new data against existing relationships:

1. Fetch current relationships from DB -> `previous_relationships` dict (keyed by `peer_id`)
2. Clear `_relationships` list
3. For each new item:
   - **UUID match** (string or dict with `"id"`): Reuse existing `Relationship` object from `previous_relationships`. If that peer was sourced from a Profile, its source is cleared (`is_from_profile = False`, `clear_source()`) — see "Profile-sourced relationships" below.
   - **No match** (HFID, default_filter, new UUID): Create new `Relationship` via `.new()`
4. Mark as changed if the set of peers differs

### Profile-sourced relationships

A relationship's peers are all-or-nothing with respect to Profile sourcing: either every peer is sourced from a Profile or none are. Any user modification to a Profile-sourced relationship turns the whole relationship into a user-defined one, with the peers kept but their Profile source cleared:

- `RelationshipManager.update()` clears the source from reused peers (above), so an object update detaches the relationship from its Profile.
- The `RelationshipAdd` and `RelationshipRemove` GraphQL mutations call `_detach_relationship_from_profiles()` after a successful, modifying change to clear the source from the surviving peers. `_collect_current_peers()` requests `MetadataOptions.SOURCE` so those peers can be identified without re-reading the relationship. A failed or no-op mutation leaves the sourcing untouched (the detach runs inside the mutation transaction, after validation).

`NodeProfilesApplier` then treats such a relationship as user-defined and does not re-apply Profile peers to it.

`NodeProfilesApplier.apply_profiles()` changes the node in memory only, relationships included, and returns the names of the fields it changed. Save the node with those fields: the save writes the Profile values and records them in the node changelog, so they reach the node event. Then store the lists of sources that it planned, with `store_sources()`, or with `pop_source_states()` and `store_owner_states()`: the save does not write them.

`RelationshipRemove` on a node's `profiles` runs `RelationshipProfileRemovalConstraint` before the transaction, as a node update does: it refuses to remove a Profile that gives the node a required attribute or relationship.

On the Profile side, `RelationshipAdd` and `RelationshipRemove` on `related_nodes` or `related_templates` apply no Profile value in the request. Before the transaction, `RelationshipRemove` on `related_nodes` runs `RelationshipProfileRemovalConstraint`, as a Profile update or delete does: it refuses to remove a node that inherits a required attribute or relationship from the Profile, because the refresh flow could not clear that value. After the transaction commits, they submit the chunked profile refresh for the peers they added or removed, so the values arrive with the refresh flows and their readers recompute. A failed submission is logged and the mutation still returns `ok`: the change is committed, and a retry would add or remove no peer, so it would submit nothing.

The Profile update and upsert mutations also submit the refresh for the peers that a `related_nodes` or `related_templates` payload adds or removes. The refresh automation of a Profile does not trigger on these two relationships, so without it the peers that the payload adds would not get the Profile values. As for `RelationshipAdd` and `RelationshipRemove`, a failed submission is logged and the mutation still returns `ok`.

Before the commit, `RelationshipProfileRemovalConstraint` refuses a Profile update or upsert, or a `RelationshipRemove` on a relationship of the Profile, that leaves that relationship with no peer, when a related node requires the relationship and inherits it from the Profile. This includes the Profile of a generic. The refresh flow runs after the commit, so it could not refuse the change, and it could not clear the relationship.

The check reads the related nodes of the Profile on the branch of the request only. A node that another branch links to the Profile is not checked, so a merge or a rebase can bring together a Profile that no longer sets a required relationship and a node that inherits that relationship from it. When the refresh flow meets such a node, for example in the refresh after a rebase, it skips the node: the node keeps the old peer and the other old Profile values, and the flow logs a warning.

These refusals do not look at the other Profiles of the node. If another Profile sets the same relationship or attribute, the refresh would apply its value, but the request is refused all the same. The node update and the Profile delete have the same limit.

### UUID vs HFID References

This distinction matters for display_label/HFID computation:

| Reference type | RelationshipManager.update() behavior | Peer data |
|----------------|---------------------------------------|-----------|
| UUID | Reuses old `Relationship` object | Peer already resolved with attributes |
| HFID / default_filter | Creates new `Relationship` object | Peer needs fresh resolution |

New `Relationship` objects require `resolve()` to load the peer. The `extra_filters` in `resolve_relationships()` ensure the peer's attributes needed by display_label/HFID templates are loaded during resolution.

### RelationshipManager.save()

After resolution, `save()` reconciles local state with the database:

- Peer in both local and DB: compare properties, update if different
- Peer only in local: create new relationship in DB
- Peer only in DB: delete orphaned relationship

### When the peers are read from the database

One mutation applies the payload, checks the constraints and saves, and each of those steps
compares the local relationships against the stored peers. The comparison is recomputed from the
peers the manager already read rather than reading them again:

- `fetch_relationship_ids()` reads the peers and records them; `refresh_update_details()` only
  recomputes the comparison, reading again when the manager has not read under the same conditions
  or has written to the relationship since. Any write through the manager discards the record.
- A node that has never been written is not read at all: it cannot have any relationship edge, and
  creating it writes the edges without going through the manager, so that answer is never recorded.
- A read with `prefetch_relationships` resolves every relationship in one query, so a relationship
  that came back without a peer is marked as read too. That read covers the relationships the
  schemas of the nodes declare, and `NodeManager.prefetch_relationships()` narrows it further to the
  relationships the caller names — reading a node's every edge would pull in the relationships that
  point *at* it, such as the objects created from an object template or the nodes using a profile.
- The peers of a prefetched relationship come back as nodes rather than ids, so a caller that
  prefetched walks them without reading them back. Applying an object template leans on this: each
  level of subtemplates arrives with the read of the level above it (see
  [Object Templates](templates.md)).
- `NodeConstraintRunner.check()` reads the peers held by id once, for the constraints, the labels and
  the write (`Node.read_peers_not_in_hand()`). It does not read a stored peer of a relationship of
  cardinality many, because the stored relationship already states the kind of the peer. It reads an
  added peer with its display label only, unless the same read also covers a peer of cardinality one,
  whose attributes a label can use. A peer named by a human-friendly id is read before that, one at a
  time and also when it is already stored, because that read is what returns its id.

### The peers a mutation already holds

A payload names a peer by id, but a caller that already holds the peer can pass the node itself, and
the mutation then works from it rather than reading it back:

- the grouped uniqueness constraint asks the relationship for the peer id
  (`RelationshipManager.get_peer_id()`) and reads the peer only when it is named by a
  human-friendly id or a default filter value, which reading is the only way to resolve;
- the peer-kind constraint trusts the kind a peer states, and reads only the peers named by an id;
- the create query reads the peers of a relationship of cardinality many in one call, and only those
  held by id (`RelationshipManager.read_peers_not_in_hand()`); `Relationship.get_create_data()` then
  writes the edge from the peer it holds. Before that, the create query batched every peer of such a
  relationship through `get_peers()`, which reads whatever it is given — a component created from a
  template read back, once per component, a peer the template read had already brought back.

Passing a node keeps the rest of the payload for that relationship (its source, its owner) only if
the node replaces the `id` inside it rather than the payload itself.

## RelationshipAdd and RelationshipRemove

These mutations change one relationship of an existing node, so they refuse a change that would break the schema on either side of it:

| Refused when | Mutation |
|--------------|----------|
| the relationship is `read_only` | both |
| a peer is not of the relationship's peer kind | both |
| a peer is already linked to another node on a cardinality-one side of its own | both |
| the relationship is cardinality one and would receive more than one peer | `RelationshipAdd` |
| the peers do not share the parent named by `common_parent` | `RelationshipAdd` |
| the relationship is mandatory and would be left with no peer | `RelationshipRemove` |
| a removed peer's own side of the relationship (same identifier, mirrored direction) is mandatory with cardinality one, so the peer would be left without its peer | `RelationshipRemove` |

Before the change, `_collect_current_peers()` reads the current peers that the mutation names. On a relationship that
Profiles support, it also reads those whose source is, or was, a Profile, because a change clears the source of the
peers that a Profile still sets (see [Profile-sourced relationships](#profile-sourced-relationships)). It reads every
current peer in four cases:

- `RelationshipAdd` on a relationship of cardinality one, which can have one peer only;
- `RelationshipRemove` on a mandatory relationship, which must keep a peer;
- `RelationshipRemove` on a relationship of a Profile other than `related_nodes` and `related_templates`, which must
  keep a peer when a node requires the relationship and inherits it from the Profile;
- a mutation that names a peer without its id, for example by a human-friendly id or from a resource pool.

A peer that must keep its relationship, such as a component under a mandatory parent or a number pool range under its pool, therefore changes through a mutation on the peer itself: update its relationship to another node, or delete it.

Both mutations build their events in a function that returns them (`None` when the request cannot
send events, `[]` when the source changelog has no changes), send them, and pass them to
`MutationReporter`. On `members` or `member_of_groups` the events are group member events, which
hold only IDs and kinds, so the mutation passes the source changelog as a known changelog to label
the source node in `affected_nodes`. The changelog holds the display label read during the request,
and, when `affected_nodes` is selected, the HFID the loaded source node holds
(`get_materialized_hfid()`). The groups or members on the other side are listed without labels.

## Change Check Call Sites

Call the change check in the transaction of every mutation that writes a node: after the write for a create, an
update or a relationship change, and before the write for a delete. The check can then read the owners that apply
after a create or an update, and the owners of the nodes that a delete removes. See
[Permissions](permissions.md#change-check).

The helpers are in `graphql/mutations/main.py`:

- `run_change_check()` builds the `ChangeSet` with `ChangeSetCollector` and gives it to `get_change_check().check()`.
  A refusal raises `ChangeRefusedError`, and the transaction rolls back. A request without permissions
  (`graphql_context.permissions` is `None`) gets no check. An empty change set gets no check, for example an update
  that sends the stored values again.
- `check_create()` returns the hook that `create_node()` runs as `change_check`, last in the transaction of the
  create, after the components of the object template.
- `check_delete()` returns the hook that `NodeManager.delete()` runs as `before_delete`, with every node of the
  cascade, before the first node is deleted.

| Mutation | Call site | What the change set holds |
|---|---|---|
| Create, and the create of an upsert | `create_node_with_owners()` passes `check_create()` to `create_node()` | The new node, the attributes and relationships that the user sent, its links and its owner changes |
| Update, and the update of an upsert | `mutate_update_object()`, after `Node.save()` and `store_owner_states()` | The attributes and relationships that the user sent and the write changed, the links, the moves to another parent, the owner changes |
| Delete | `_delete_obj()` passes `check_delete()` to `NodeManager.delete()` | One delete item for each node, with the cascade nodes in `cascade_node_ids` |
| IP prefix delete | `InfrahubIPPrefixMutation.mutate_delete()` (`ipam.py`) calls `check_delete()` before the reconciliation | The delete of the prefix |
| `RelationshipAdd`, `RelationshipRemove` | `_check_relationship_change()` (`relationship.py`), after the links are saved | An update of the relationship, with both ends of each link that changed |
| `InfrahubUpdateComputedAttribute` | `UpdateComputedAttribute.mutate()` (`computed_attribute.py`), after `Node.save()` | An update of the computed attribute |
| `ConvertObjectType` | `ConvertObjectType.mutate()` (`convert_object_type.py`) passes `check_delete()` and `check_create()` to the conversion | First call, before the delete of the old node: that delete. Second call, after the save of the new node: its create, with the attributes and relationships of `fields_mapping` |

- The creates of repositories, IP addresses and IP prefixes call `create_node_with_owners()`. Their updates go
  through `mutate_update_object()`. For IP addresses and IP prefixes, the call comes before the reconciliation, so
  the parent that the reconciliation sets is not in the set.
- A mutation that adds values to the input before the write passes the names that the user sent as `sent_fields`,
  so these values are not in the set: the values that the analysis of a GraphQL query gives, the default
  namespace of an IP address or an IP prefix create, and the bounds that a number pool create copies from its
  ranges.
- The deletes of number pools and of number pool ranges pass `check_delete()` to `NodeManager.delete()`.
- The create and the update of a number pool check the ranges that the reconciliation writes, in their own calls.
  The ranges that it deletes are in a call before the first delete. The ranges that it creates and updates are in
  a call after the writes, with `start`, `end`, `allocation_weight` and `pool`.
- A new mutation that writes a node must call the check in the same way, through `run_change_check()`,
  `check_create()` or `check_delete()`.
- The permission check of such a mutation, before it writes, passes `change_check_gets_every_write=True` to
  `raise_for_permission()` or `raise_for_permissions()`, so the change check can supply the decision for the kind.
  A mutation whose input can start work that the change check does not get keeps the default `False`: a wider
  decision there would let that work through with no check for each node. The values and the nodes that a write
  derives from the checked changes are not in the change set either way: profile values, computed attributes,
  template components, and the new parents of IP prefixes and addresses (the IP values and the namespace decide
  them). See
  [Permissions](permissions.md#permissionmanager-permissionsmanagerpy).
- Each mutation class written by hand defines the classmethod `change_check_gets_every_write()`, a subclass of
  `InfrahubMutation` included, because a subclass can add work that the change check does not get. A unit test
  (`tests/unit/graphql/mutations/test_main.py`) fails for a class that does not define it. The mutation of a kind,
  generated from a class, takes the answer of that class. `InfrahubMutation`,
  `InfrahubIPAddressMutation` and `InfrahubIPPrefixMutation` return `True`, the other classes return `False`.
  The update of a generic kind, such as `CoreProfileUpdate`, comes from `InfrahubMutation` and runs no code of the
  classes of the kinds below it, so it returns `True` also when such a class returns `False`.
  `GraphQLSchemaManager.change_check_gets_every_write()` gives the answer for a mutation name, and `False` for a
  mutation that is not the mutation of a kind. The `ObjectPermission` checker passes `True` only when every mutation
  of a kind in the query gives `True`, because the permissions of the kinds that a mutation changes through its peers
  come from the whole query.
- `create_node()` without `change_check` runs no check, so a create outside a GraphQL mutation is not checked.
- `InfrahubUpdateDisplayLabel` and `InfrahubUpdateHFID` make one call after the save. The item has `display_label` or
  `human_friendly_id` as its field, which is not a field of the schema.
- These mutations call no check: the allocation from a resource pool, and the mutations of an account on its own
  profile and tokens.

## Locking Strategy

1. A preview node is created with `process_pools=False` (no side effects); a create gives it the id of
   the node it creates
2. Lock names are computed from uniqueness constraints and resource pool fields; for a create from a
   template they also include the pool locks of its components
3. `InfrahubMultiLock` acquired before the transaction
4. Actual mutation runs inside the lock

The update path builds its preview by reading the node and applying the payload through
`apply_payload_for_lock_names()`, which leaves the stored peers unread: the relationship lock names
come from the peers the payload sets. The node itself is still read, because the uniqueness
constraint hashes cover attributes the payload may not carry.

IP prefix and IP address mutations (`graphql/mutations/ipam.py`) take an IPAM lock before the
object locks, because the IPAM reconciliation that follows rewrites parent relationships:

- A prefix mutation locks its namespace, on every branch. Reconciling a prefix can move other
  prefixes and addresses under it.
- An IP address mutation on the default branch locks each address value it touches: one lock per
  namespace and host address, covering every prefix length of that host. An update locks the stored
  address and the address it has after the update, whose namespace and host each default to the
  stored ones. Reconciling an address writes only that address's own parent relationship, so
  mutations of different addresses do not wait for each other. On other branches an IP address
  mutation takes no IPAM lock, because reconciliation runs again at merge.

### Number pool locks

A change to a number pool's ranges and a write that checks a number against those ranges must not
overlap: otherwise the write can commit a number from a range the change just removed. Every such path
goes through the `NumberPoolLocker` protocol, which `NumberPoolLock` in `pools/number_pool_locker.py`
implements with two locks:

| Lock | Taken by | Mode |
|------|----------|------|
| `resource_pool.<pool id>` | range create, update and delete, pool delete, pool updates that send `start_range`, `end_range` or `ranges`, the schema-pool synchronizer's range, scope and deletion changes to existing pools, the schema migration that adds a NumberPool attribute | exclusive (`changing`) |
| `resource_pool.<pool id>` | allocation that picks a new number, attaching a supplied number, editing a tracked number | shared (`holding`) |
| `resource_pool.<pool id>.<division key>`, or `.all` without a scope | allocation, also in the mutation's lock names | mutex (`picking`) |

Pool create and update, and range create and update, also take `number_pool_target.<kind>.<attribute>`
before the pool's exclusive lock, so two pools on the same unique attribute cannot gain overlapping ranges
at the same time. Allocations never take it. Pool create takes only this lock: no other request can read
the new pool before its transaction commits, so no write can hold it.

- **Shared holders run in parallel.** Each one records an entry that expires, at
  `lock.shared.<lock name>.<holder id>`, adds its id to the set `lock.shared.<lock name>`, and renews
  the entry while it holds the lock, so allocations in different divisions never wait for each other.
  Checking for holders reads that set and the entries of the ids in it, and drops the ids whose entries
  expired.
- **A hold lasts until the commit.** Inside a transaction, `holding` and `changing` hand their release
  to `InfrahubDatabase.hold_until_transaction_end`, because a number or a range only becomes visible to
  other writes once it is committed. This also covers allocations that run inside a transaction outside
  the mutation lock, such as migrations.
- **An exclusive request waits for the shared holders.** It takes the mutex, so new shared requests
  queue behind it, then waits until no entry remains. After `INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS`
  it releases the mutex and the range change fails with a retry message. The lock error, which names
  the setting, is logged as a warning, so that the API message does not name a server setting.
- **The division's lock comes before the pool's shared hold.** A write that holds the pool until its
  commit and then waits for a division's lock can wait on an allocation that is itself queued behind a
  range change, so allocations take `picking` first. A create from a template takes it before its
  transaction, with the exceptions listed in
  [Pool locks of a create from a template](#pool-locks-of-a-create-from-a-template).
- **A task that holds the pool exclusively skips `picking`.** Every other allocation picks inside its
  shared hold, so none can pick while the pool is held exclusively, and skipping the division's lock keeps
  the exclusive holder from waiting on an allocation that is itself queued behind it.
- **The schema migration that adds a NumberPool attribute holds the pool exclusively until its commit.**
  It allocates a number to every existing node in one transaction, and holds `changing` from before its
  first allocation until the commit, so that no other allocation picks a number the migration drew but
  has not committed yet, and no range changes under it. When writes still hold the pool after
  `INFRAHUB_CACHE_EXCLUSIVE_LOCK_WAIT_SECS`, the migration fails. The Prefect task that runs it retries it
  up to 3 times, and the schema update is rolled back only when the last attempt also fails. A kind with
  no nodes allocates nothing and takes no pool lock.
- **A dead worker makes range changes fail until its entry expires**, after
  `INFRAHUB_CACHE_SHARED_LOCK_TTL_SECS`.
- **An allocation that returns its identifier's reservation does not hold the pool.** The reserved
  number is already tracked, so the range check already counts it.
- **The schema-pool synchronizer locks only the pools it changes.** It runs on every schema load and
  every merge, so it first reads a pool's ranges and shorthand without the lock, and skips the pool when
  both match the declaration.
- **The schema-pool synchronizer reports a range change it could not apply** and moves on to the other
  pools; the flow raises the refusals once every pool was processed.
- **Not covered:** the IP prefix and IP address pool `GetResource` mutations run without a transaction,
  so a number drawn by the IP node they create is released before its write.

### Pool locks of a create from a template

A create from a template draws from pools inside its transaction: the pools the template names for the
object, and the pools its components draw from. The query that creates a node with a number that a
number pool tracks locks that pool's vertex in Neo4j until the commit, for every division. A write that
waits for a division's lock inside its transaction, after it wrote such a number, can therefore wait on
an allocation that holds that lock and itself waits for the vertex. Neither wait has a time limit, and
Neo4j does not detect the cycle. So `create_node()` adds the division locks and the IP pool locks of the
create to the mutation's lock names, which it takes before it opens its transaction; the allocations
inside the transaction take them again without waiting. The pool's shared hold is still taken inside the
transaction. The exceptions are listed below.

`get_template_pool_lock_names()` in `core/node/create.py` returns the names the preview of the object
does not already hold:

| Draws from | Object created from the template | Component created from a subtemplate |
|------------|----------------------------------|--------------------------------------|
| Number pool the template names, with a scope | preview of the object | `resource_pool.<pool id>.<division key>` |
| Number pool the template names, without a scope | `resource_pool.<pool id>.all` | `resource_pool.<pool id>.all` |
| `NumberPool` attribute of the schema | preview of the object | `resource_pool.<pool id>.<division key>`, or `.all` without a scope |
| IP address or IP prefix pool the template names | `resource_pool.<pool id>` | `resource_pool.<pool id>` |

- **Each pooled component is built twice.** `create_node()` builds an unsaved preview of each component
  that draws from a pool, and of each component above one, to read its division. A component draws from a
  pool when its subtemplate names one or its kind has a `NumberPool` attribute. A preview of a component in
  a scoped number pool reads the pool once more, and the peers or the profiles that hold a scope element
  when the preview does not hold them. A template whose components draw from no pool builds no preview.
- **The preview and the object created share one id.** `create_node()` generates the id of the object
  before it builds the preview, unless the payload sets one, and each `TemplateComponent` holds the id of
  the component it describes. So a lock name that holds the id of a new object, such as the division of a
  component whose scope names its new parent, or `relationship_count.<identifier>.<node id>`, names the
  object created. An id that `create_node()` generated is not checked against the database; an id the
  payload sets is.
- **The subtemplates are read before the locks, as the template is.** A subtemplate that another write
  changes or deletes while the create waits for a lock is applied as it was read.
- **A validation error of a component that draws from a pool, or holds one that does, is raised before the
  object's own checks**, because its preview is built before the locks. Other components are validated
  after them.
- **Not covered: a scope element that a pool fills.** When a pool fills a field that another pool's scope
  names, on the object or on a component, the preview reads that element as empty. The create takes the
  lock of that empty division (`.all` when the scope has one element), and takes the lock of the real
  division inside the transaction.
- **Not covered: an IP pool whose address or prefix kind has a `NumberPool` attribute.** The IP node is
  created inside the transaction, where it takes the lock of that number pool. A create that names the IP
  pool with `from_pool` on a relationship does the same.
- **Not covered: a caller that passes a database with a transaction already open.** `create_node()` then
  takes the locks inside that transaction.

`backend/tests/component/core/node/test_template_pool_lock_order.py` covers every cell of the table, a
nested component, a payload that sets the `id`, and a division that holds the object created.

## Key Files

| File | What |
|------|------|
| `graphql/mutations/main.py` | Mutation dispatcher, create/update/upsert/delete, `change_check_gets_every_write()` of each mutation class |
| `graphql/manager.py` | `GraphQLSchemaManager.change_check_gets_every_write()`, the answer for a mutation name |
| `graphql/mutations/report.py` | `MutationReporter`, the `action` and `affected_nodes` of a payload |
| `core/node/__init__.py` | `Node.new()`, `load()`, `from_graphql()`, `_create()`, `_update()`, `save()` |
| `core/node/create.py` | `create_node()`, `_do_create_node()`, `read_template_components()`, `get_template_pool_lock_names()`, `create_components()` |
| `core/node/lock_utils.py` | `get_lock_names_on_object_mutation()`, `get_pool_lock_names()`, `ip_pool_lock_name()` |
| `core/relationship/model.py` | `RelationshipManager.update()`, `resolve()`, `save()` |
| `core/constraint/node/runner.py` | `NodeConstraintRunner` for uniqueness/constraint checks |
| `core/query/node.py` | `NodeCreateAllQuery` and other DB queries |
| `permissions/change_check/collector.py` | `ChangeSetCollector`, which builds the change set of a mutation |
