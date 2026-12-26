# Coalesced Recompute on Merge and Rebase

> Part of: `dev/knowledge/backend/` | Related: [computed-attributes.md](computed-attributes.md), [display-labels-and-hfid.md](display-labels-and-hfid.md), [selective-merge-regeneration.md](selective-merge-regeneration.md), [events.md](events.md), [git-push-queue.md](git-push-queue.md)

A live edit recomputes derived values one node at a time (see [computed-attributes.md](computed-attributes.md)). A merge or rebase can change many nodes at once, so it uses a different path: one coalesced recompute for the whole change set, written in bulk, then chained to any value that reads what was written.

This covers four derived-value families: Jinja2 computed attributes, display labels, human-friendly ids, and Python-transform computed attributes. The Python family is described in [The Python transform family](#the-python-transform-family) below. Profile refresh is not part of the pass. A live profile change is dispatched by its own automation, and a merge or a rebase submits the refresh of the profiles it replays itself ([Profile refresh after a merge or a rebase](#profile-refresh-after-a-merge-or-a-rebase)). Its writes chain into the pass, as the profile refresh row of the table under [Live path vs coalesced path](#live-path-vs-coalesced-path) shows. Generator and artifact regeneration on merge takes its own selective path, described in [selective-merge-regeneration.md](selective-merge-regeneration.md).

## Why a separate path

The per-node path emits one node event per changed node, and Prefect matches each event against every recompute automation. A large merge therefore starts one flow per changed node per family, and nothing dedups across nodes. The coalesced path replaces that fan-out with a single deduplicated pass: it works out once which derived values the change set affects, then submits one flow per affected value. The stored values are the same. The work scales with the number of affected derived values, not with the changed-node count. On the default branch, a Python target of a repository whose merges wait for their push is held instead of submitted, until the push ([Held Python targets](#held-python-targets)).

## The flow

```text
merge / rebase
  -> stamp node events with origin = merge | rebase   (suppresses the 4 families' per-node triggers)
  -> CoalescedRecomputeBuilder.build(changes, branch)  (diff changelog -> deduplicated target set)
  -> Python targets -> RegenerationBarrier.admit(...)  (default branch: hold the targets of pending repositories)
  -> CoalescedRecomputeSubmitter.submit(...)           (one process flow per target and source kind)
       -> computed_attribute_process_jinja2 / display-label-process-jinja2 / hfid-process
            -> render values, keep only the ones that changed
            -> BulkRecomputeDispatcher.dispatch(writes, recompute_depth)   (built for a coalesced pass)
                 -> BulkRecomputeWriter.write(...)         (bulk write, origin = recompute)
                 -> RecomputeChainSubmitter.submit(...)    (dispatch the next level for readers of the writes)
```

The builder, submitter, and coordinator live in `core/merge/recompute_coalescing.py`. The build step is pure, so it is unit and component testable without a database or a worker. A merge recomputes on the destination branch; a rebase recomputes on the user branch.

Every rebase replays all of the branch's own changes onto the new base: one `rebase` node event per node in the branch's diff, and a coalesced recompute built from those changes. Unlike a merge, which replays them once, a rebase moves every change on the branch to the rebase time, so the next rebase replays them all again. A value on the branch that never depended on the branch's changes already reads what the default branch computed, so the default branch's changes are replayed only for the kinds whose schema the branch changed: the default branch derived those with its own schema, and the replay derives them again with the branch's. A branch with nothing in its diff gets the `BranchRebasedEvent` alone. Replaying onto a base that moved adds two steps:

- The builder and the Python target resolver run with `refresh_updated_nodes`, so an updated node also recomputes its own derived values, whichever fields changed: every value it derived on the branch read the old base, including one that reads no changed field, such as a computed attribute a schema change wrote.
- The rebase submits a profile refresh for every node whose profiles changed on the branch, since the profile values it applied were the old base's. The profiles that the rebase replays get their own refresh, see [Profile refresh after a merge or a rebase](#profile-refresh-after-a-merge-or-a-rebase).

For the kinds whose schema the branch changed, the rebase reads the default branch's changes through `DiffCoordinator.calculate_arbitrary_timeframe_diff`, which calculates the diff without storing it.

## The Python transform family

**Location:** `core/merge/python_target_resolution.py` (the narrowing), `core/merge/python_target_sources.py` (the database and client sources)

A Python transform declares no dependency graph. What it reads is only known from its GraphQL query, and which nodes read a given node is only known from the query groups those nodes subscribed to when they last computed. Both are database facts, so this family is derived behind an interface (`PythonTargetResolver`) instead of from the schema branch the builder holds.

The family has two halves: the pass derives the affected attributes, and the two Python trigger types carry the `live` origin filter so they leave the replay alone. Both halves are required. The filter without the pass leaves a replayed change unrecomputed; the pass without the filter recomputes it twice.

The filter is baked into the stored Prefect automation, so a code change to it takes effect when the Python node-input automations are next reconciled, not on a worker restart. A code revert of the filter needs a reconcile too, and `infrahub upgrade` is the deterministic way to get one. See [Recompute Drivers](computed-attributes.md#recompute-drivers) for what else reconciles them.

The derivation applies the same per-action rules as the other families: a created node is its own target, an update selects the readers of the changed fields and, when the updated node is of the target kind, that node itself, a deletion selects the readers too. On top of that:

- **Read sets come from the analyzed transform queries.** A field the query neither selects nor filters on selects nothing, and a field a filter argument selects on counts as read, as for artifacts and generators ([Selection](selective-merge-regeneration.md#selection)). Imprecision is held per kind, so a query reading a derived field of one kind still rejects an unread field of another.
- **A filter argument can add a node to a result, which no lookup sees.** The node it newly lets through is in no query group yet. So the attribute widens to its whole kind when a change touches a field filtered anywhere but on the root that an `ids` variable selects: on a relationship read, on a second root such as one pinned by a unique literal, or on a peer field such as the owner name in `owner__name__value`. It also widens when the change names no field, and on any change to a kind filtered on `display_label` or `hfid`, whose backing fields cannot be named. The transform sets that `ids` variable to the node it computes, so a filter on that root decides only the node's own value and the node is its own target. A deletion does not widen, because the deleted node was a member of every result it was in. A creation is not covered: a created node is only its own target, so one that a second root lets in leaves the other values stale.
- **A query that is not pinned to a single object resolves no readers.** It keeps its read set, so a change to a kind it never reads selects nothing beyond the self-target rule below, and the schema-scoped backfill scopes a schema change on exactly the same read set. Inside a kind it reads, no field filter holds: a change to a field it filters on moves a node into or out of the result while the members already in it stay untouched. Which nodes read it cannot be established either way, because readers come from query-group membership, which records what the last run read and never what the next one would. A created node is invisible to the existing subscribers and a deleted one leaves no membership behind. So any change to a kind it reads widens the attribute to its whole kind instead of resolving nodes, creations included. A created node of the attribute's own kind is still its own target when the query does not read that kind: nothing the query reads moved, so the new node's value is all there is to compute. The artifact and generator selector guards the same case by regenerating every target.
- **Readers come from the query-group subscriber index**, one union query per set of changed ids, never one per changed node.
- **An updated node of the target kind is also a target of its own**, next to the reader lookup. The reverse index only reaches a node that computed successfully at least once, since that is when it subscribed; a node whose first compute failed would otherwise keep a stale value after its own read field is merged. This is what makes the pass cover everything the owner automation covered. On a rebase the resolver runs with `refresh_updated_nodes`, which makes an updated node of the target kind its own target whichever fields changed, while the readers of other kinds keep the field filter.
- **A deleted node id is resolved in a lookup of its own.** Sharing one with live ids empties the whole result, which would drop the readers of the live changes. A deleted node holds no open membership edge any more, so its own lookup answers nothing; a reader that pointed at it is carried by its own relationship update, which the change set holds.
- **Every signal that cannot be narrowed widens to the whole target kind**, and is logged. An undeterminable read set, a query whose root is not pinned to one object, and a failed reader lookup all widen, creations included for the first two. Two states are not signals of that sort: an attribute the schema declares with no transform configured, and one whose transform is missing from the database. Both are left out of the pass entirely, since no transform answers for either. Nothing can compute them until the schema or the repository changes, the recompute that follows covers them then, and the schema-scoped backfill leaves them out for the same reason, since both build their candidates from the same gather. The failure path below widens them anyway, and only a widened run answers for itself: it logs a warning for either state and returns before it lists the kind, and it passes `widened` to the chunks it submits, which covers a transform deleted between the widening and the run. That run decides for the whole kind and no chunk revisits it, so it waits for the schema to converge and re-reads before it skips. Only the skip path pays that wait, and it was about to save a whole-kind read anyway. Every other run raises instead, `No transform configured` or `Unable to fetch transform` depending on the state, including a coalesced one over resolved ids, whose resolution found the transform. A transform that is in the database but cannot be run raises everywhere: only an absent one is a state to wait out. A gather that fails outright is different: nothing is known about any attribute, so all of them widen. A widened target carries no node ids and goes to `trigger_update_python_computed_attributes` instead of `computed_attribute_process_transform`; the `whole_kind` flag is what carries that case to the submission planner, since chunking an empty id set would produce no submission at all.
- **A schema-changing merge recomputes on both sides.** The pass recomputes the nodes it selects, and the backfill that `SchemaUpdatedEvent` starts recomputes the whole kind of each pair its own scope selects. The pass recomputes those pairs too, because `computed_attribute_setup_python` is a separate flow with no retry, and the origin gate means no per-node automation answers the merge, so a failed backfill must not be the only path to those nodes. The cost is the pass's own submission for each such attribute, only on a merge that also changes the schema, and a pair the pass widens, such as an unpinned query that reads a kind the merge changed, gets a whole-kind recompute from both sides. On the default branch both sides pass the barrier, so a pair that a repository with pending pushes owns is held by both, and the two holds join into one release.

Two costs come with this family, both on the coalesced path only. A branch that declares no Python
attribute returns before `wait_for_schema_to_converge`, so it pays none of that wait, which costs
its full timeout whenever no worker publishes a schema hash. A branch that declares one waits, then
reads its read sets from the converged registry, because a worker behind on the schema reports
fewer attributes than the branch holds. The early return trusts the local registry on "declares
none". And the index is rebuilt for every flow run, including the levels of a chain, since nothing
that survives a process moves when a transform query is edited.

`process_transform` recomputes the one attribute it is asked for. A kind with several Python attributes gets one submission per attribute, so processing the whole kind per submission would run each transform once per attribute.

The `live` match also removes the two echo loops: the coalesced Jinja2, display-label and HFID writes carry the `recompute` origin and no longer re-fire the Python automations, and a merge starts `process_transform` only through the coalesced pass, which passes `coalesced=True`, so those writes carry the `recompute` origin and none of them carry `live` back into the suppressed paths. A schema-changing merge is the exception: the schema-scoped backfill submits its whole-kind refresh without that flag, so those writes are stamped `live` and do re-enter those paths.

Group membership is refreshed by the recompute itself, not separately. Every read of a transform query passes `update_group=True`, and the API submits one `update_graphql_query_group` flow per request, which upserts the query group and adds the subscriber. The coalesced flow reads once per node in its batch, so a merge touching N nodes of a Python-attribute kind upserts N groups. While the pass runs and the stored Python node-input automations do not carry the origin filter yet, the merge replay adds its own per-node flows and the upserts are about 2N. That state ends when those automations are reconciled, and it arises once, on the upgrade that introduces the filter.

When the resolution of this family raises, the pass logs it and widens every declared Python attribute to its whole kind, rather than letting the failure cancel the three schema-derived submissions. It cannot drop the family instead: the per-node automations no longer answer a replayed change, so nothing else would refresh those values. The widened set is rebuilt from the schema rather than from anything the resolver worked out, whatever stage it failed at, so it can include an attribute with no transform configured and one whose transform is absent. Those runs log a warning and stop, under the rule above. The submission carries a `widened` flag for it, separate from `coalesced`, because a coalesced submission of resolved ids came from a resolution that found the transform. The flag marks every whole-kind submission this pass makes, whether it came from this rebuild or from one attribute widened by a resolution that otherwise succeeded, through an unpinned query or a failed reader lookup. The whole-kind runs started elsewhere, by a transform edit, a schema-scoped backfill or the recalculate mutation, carry no flag and skip nothing. A schema-scoped backfill that the barrier held is the exception: the release submits it as a coalesced, widened recompute.

## Held Python targets

On the default branch, three paths pass their Python targets through the regeneration barrier ([Git Push Queue](git-push-queue.md#the-regeneration-barrier-and-the-release)): the coalesced pass of a merge, each level of its chain, and the schema-scoped backfill (`computed_attribute_setup_python`). A target whose transform belongs to a repository with pending pushes is held under that repository, because its transform would run against the commit recorded before the merge. A target with no known owner, for example after a failed resolution, is held under every pending repository. A rebase recomputes on the user branch, where the barrier admits everything. The Jinja2, display-label and HFID families never pass the barrier.

- **The owner comes from the gather.** `PythonTargetResolver.owner_of` reads the repository of each transform from the read sets of the last resolution on the branch, and returns nothing until a resolution has loaded them. The schema-scoped backfill reads the owner from the repository of each gathered trigger.
- **A release recomputes the narrowed target that was held.** The barrier keeps the target of each hold in the cache (`PythonTargetRequest`), and two holds of one attribute join their node ids, or keep the whole kind. A cache miss recomputes the whole kind. A release after a widen marker of scope `all`, or after a held definition is gone, recomputes every attribute that the repository owns, plus the held ones, over the whole kind.
- **A release passes the barrier again.** The released repository is admitted, so an attribute that it owns is submitted, and an attribute with no known owner stays held under every other pending repository.
- **A released target is a coalesced recompute.** Its writes carry the `recompute` origin, and a chained target starts again at depth 0. A submission that the release cannot make raises, so the attribute stays held.

## Node mutation origin

Every node mutation event carries an `origin` label (`infrahub.node.origin`), one of:

| Origin | Set by | Meaning |
|--------|--------|---------|
| `live` | default | A direct edit through the API. |
| `merge` | the merge post-process | A replay of a merged change. |
| `rebase` | the rebase flow | A change replayed onto the rebased branch. |
| `recompute` | the bulk writer on a coalesced pass, and the profile refresh (`NodeProfilesRefresher`) | A derived-value recompute write, or a profile value written by a profile refresh. |

The four families' per-node triggers and the profile refresh automation match only `live`, so `merge`, `rebase`, and `recompute` events do not start their per-node flows. This is what lets the coalesced pass and the profile refresh after a merge or a rebase be the single dispatchers for a merge or a rebase without double-processing. Other consumers (user action rules, webhooks) keep receiving every event whatever the origin.

**Location:** `events/constants.py` (`NodeMutationOrigin`, `NODE_ORIGIN_LABEL`); the `live`-only match is set in each family's trigger builder (`computed_attribute/models.py`, `display_labels/models.py`, `hfid/models.py`) and in the profile refresh trigger (`profiles/models.py`).

## Profile refresh after a merge or a rebase

**Location:** `profiles/replay.py` (`ProfileReplayRefresher`, `ProfileValueSelector`), called by `PostMergeDispatcher.dispatch_events` and by the rebase flow after the coalesced pass

The merge and the rebase refresh the profiles they replay, because the profile refresh automation ignores their events. For each replayed profile whose refresh fields changed, `ProfileReplayRefresher` submits one `profile-refresh-process` run on the target branch, with the changed attributes as `attribute_names`. The run pages the linked nodes and templates as for a live change, and leaves out each node that has this profile as its only profile and holds, for every one of these attributes, the current value of the profile with the profile as its source. A node with another profile is always refreshed, because the stored source does not show that the other profile now wins an attribute, for example after a conflict resolved for the branch. A change to the priority, to a relationship or to the sources that the profile gives passes no attributes, so every linked node is refreshed.

The run reads the profile and the nodes in a write session, which goes to the primary. A read-only session can go to a replica that does not have the merge yet. There, the old profile value and the old node value match, and the check would skip a node that needs the refresh (see [Reads must not write](query-pattern.md#reads-must-not-write)). The merge and the rebase both submit the run at low priority. [ADR 0024](../../adr/0024-merge-and-rebase-refresh-replayed-profiles.md) records why the check reads the stored source and not the diff.

## The bulk writer

**Location:** `core/recompute/bulk_write.py` (`BulkRecomputeWriter`), driven through `core/recompute/dispatch.py` (`BulkRecomputeDispatcher`)

The process flows render the new values, keep only the ones that differ from the stored value, and hand them to a `BulkRecomputeDispatcher` (wired by `build_bulk_recompute_dispatcher`). This is the single write path for all four families, on both the live and the coalesced side. The `coalesced` argument of the factory is the difference, and it is settled before the dispatcher exists: a live single-node recompute builds one with no chain (stamp `live`, let the emitted events carry any further readers), while a merge, rebase, or chained level builds one with a chain (stamp `recompute`, drive the next level here). Holding a chain is what makes a pass coalesced, so the two cannot disagree.

The writer:

- Groups the writes by node, so a node reached by several families is saved once.
- Loads the whole node, not just the written fields. A save recomputes same-node derived values that read a written value (for example a display label that reads a computed attribute), and it can only do that when they are loaded.
- Applies the writes in bounded transaction chunks to keep the lock footprint contained.
- Skips a no-op save. A recompute can render the value already stored, so that node emits no event and does not chain.
- Emits one `NodeUpdatedEvent` per node, carrying every field the save changed (including same-node cascades), so cross-node readers of those fields still recompute.

Writes commit per chunk and emit before the next chunk runs, so the write is not atomic across chunks. A mid-run failure can leave earlier chunks written. Recovery relies on the flow re-running and re-detecting no-ops.

## Chaining and the depth bound

A recompute write can feed a value that reads it on another node. On a coalesced pass, after the bulk write, `RecomputeChainSubmitter` treats the writes as a new change set and dispatches the next coalesced level for their readers. Each level carries an incremented `recompute_depth`.

An empty write set dispatches nothing, which is the normal stop: an acyclic dependency graph settles on its own because each level only writes the values that actually changed. The depth bound only guards a cyclic or self-referential schema, which never settles. It is derived from the schema (`max_recompute_chain_depth` in `recompute_coalescing.py`): a chain cannot recompute more derived values than the schema defines, so the bound is the derived-value target count, with a floor. That never truncates a real acyclic chain, however deep, and still stops a cyclic one. Reaching it logs a warning that the graph is likely cyclic and names the nodes left unrecomputed.

## Live path vs coalesced path

| Trigger | Path | Origin | Chains via |
|---------|------|--------|------------|
| Direct edit, same node | inline during `Node._update()` | n/a | inline, in dependency order |
| Direct edit, reader on another node | per-node async process flow, `coalesced=False` | `live` | the emitted `live` events and their per-node triggers |
| Merge or rebase | coalesced pass, `coalesced=True` | `recompute` | `RecomputeChainSubmitter` |
| Whole-kind backfill: a Jinja2, display-label or HFID template change, or `InfrahubRecomputeComputedAttribute` without `node_ids` | coalesced pass per chunk of node ids, `coalesced=True` | `recompute` | `RecomputeChainSubmitter` |
| A recompute write feeding a reader | chained coalesced pass, `coalesced=True` | `recompute` | `RecomputeChainSubmitter`, depth-bounded |
| Profile refresh of a chunk of nodes and templates | `NodeProfilesRefresher` applies the profiles in the database | `recompute` | `RecomputeChainSubmitter`, with the fields the profiles changed, relationships included |
| Merge or rebase of a profile change | `ProfileReplayRefresher` submits `profile-refresh-process`, which leaves out the linked nodes that hold the value from the profile as their only profile | `recompute` | the profile refresh row above |

## Key Files

| File | What |
|------|------|
| `core/merge/recompute_coalescing.py` | `CoalescedRecomputeBuilder`, `CoalescedRecomputeSubmitter`, `MergeRecomputeCoordinator` and `RecomputeChainSubmitter` (both pass the Python targets through the barrier), `PythonTargetResolver`, `PythonTargetRequest`, `owned_python_target`, `whole_kind_python_target`, `max_recompute_chain_depth` |
| `core/merge/regeneration_barrier.py`, `core/merge/regeneration_release.py` | The barrier that holds the Python targets of a repository with pending pushes, and the release that submits them |
| `core/merge/python_target_resolution.py` | `IndexedPythonTargetResolver`: maps a change signature to the affected Python `(kind, attribute)` pairs and their node ids |
| `core/merge/python_target_sources.py` | The read-set and subscriber sources behind that resolver, and the factory that builds it |
| `display_labels/scoping.py`, `hfid/scoping.py` | `derive_display_label_targets` / `derive_hfid_targets`: the builder's derivation step, mapping a changed `(kind, field)` set to the display-label and HFID values it affects (computed attributes use `computed_attribute/scoping.py`) |
| `core/recompute/bulk_write.py` | `BulkRecomputeWriter`, `AttributeValueWrite`, `WrittenNode`, `send_node_updated_event` |
| `core/recompute/dispatch.py` | `BulkRecomputeDispatcher`, `build_bulk_recompute_dispatcher` (bulk write, then chain on a coalesced pass), `build_recompute_chain` |
| `profiles/refresh.py` | `NodeProfilesRefresher`: applies the profiles of a chunk in transactions, then chains the readers of the writes |
| `profiles/processor.py` | `ProfileRefreshProcessor`: pages the nodes and templates linked to a profile and submits the refresh of the nodes the filter selects, for `profile-refresh-process` |
| `profiles/replay.py` | `ProfileReplayRefresher`: after a merge or a rebase, submits the refresh of the replayed profiles; `ProfileValueSelector` leaves out the nodes that hold the value from the profile as their only profile |
| `core/merge/post_merge.py` | Merge: stamp `merge` origin, build and submit on the destination branch |
| `core/branch/tasks.py` | Rebase: stamp `rebase` origin, build and submit on the user branch |
| `events/constants.py` | `NodeMutationOrigin`, `NODE_ORIGIN_LABEL` |
| `computed_attribute/tasks.py`, `display_labels/tasks.py`, `hfid/tasks.py` | The four process flows that render values and call `BulkRecomputeDispatcher.dispatch`, two of them in the computed-attribute module |

## See Also

- [Computed Attributes](computed-attributes.md) - the live evaluation paths for Jinja2 computed attributes
- [Display Labels & HFID](display-labels-and-hfid.md) - the same for display labels and human-friendly ids
- [Selective Post-Merge Regeneration](selective-merge-regeneration.md) - the sibling merge-followup path for generators and artifacts
- [Events System](events.md) - node mutation events and the `origin` metadata
- [Merge Failure Recovery](merge-failure-recovery.md) - reversing a merge that died before the post-`MERGED` recompute
