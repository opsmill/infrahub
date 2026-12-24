# Merge Failure Recovery

> Part of: `dev/knowledge/backend/` | Related: [branch-status.md](branch-status.md), [merge-recompute.md](merge-recompute.md), [database-schema.md](database-schema.md), [schema-change-merge.md](schema-change-merge.md)

A branch merge into the default branch runs as a single database-level operation. If the worker
running it dies mid-flight, the default branch is left partially merged and the branch stuck in
`MERGING`. Recovery detects that dead merge, reverses the partial write, and returns the system to a
writable state.

The load-bearing idea — and the reason this note exists — is that **recovery does not record what a
merge wrote**. It keeps no per-node undo log and enumerates no affected ids. Instead it reverses the
merge by reversing *every* default-branch write in a time window, trusting a set of invariants that
the merge architecture currently guarantees. Those invariants are what make a blind range revert
correct. If a future change to the merge path breaks one of them, recovery breaks silently — the
rollback would under- or over-revert with no error. **Re-evaluate this design whenever the merge
window's locking, write scoping, timestamping, or metadata handling changes.**

## The shape of recovery

- **Detection** (`core/merge/failure_identifier.py`, `MergeFailureIdentifier`): a branch still
  `MERGING` whose global merge lock is held by a worker that is no longer alive, past a grace period,
  is flipped to the durable `MERGE_FAILED` status and the write protection is held. The application of
  that merge, found by the branch and its `merge_started_at`, is set to `failed` with the error
  `The worker that ran the merge stopped before the merge ended.` when it is `running` or `applied`.
  An error of that read or write is logged and does not stop the scan, so the application stays open
  until the recovery closes it.
  Runs from a recurring cron (`tasks/merge_watcher.py`) and once at API-server startup (`server.py`).
  After this scan, the cron run, and not the startup, submits one task for each branch whose rebase
  stopped with its worker ([Branch Status](branch-status.md#what-ends-a-stopped-rebase)).
  A merge whose in-process rollback did not complete sets its branch to `MERGE_FAILED` and the write
  protection to match itself, before the merge flow releases the merge lock, so the recovery finds it
  without the detection and without `--force` (see
  [Schema Changes at Merge](schema-change-merge.md#when-a-merge-fails)).
- **Recovery** (`core/merge/failure_recoverer.py`, `MergeFailureRecoverer`, driven by the
  `infrahub recover merge` CLI in `cli/recover.py`): read the application of the merge and the
  timestamp of each of its steps that started, range-rollback the partial merge, roll the application
  back (below), reset any associated proposed change and then the branch to `OPEN`, release the stale
  merge lock, and lift the write protection. Idempotent.
- **Range rollback** (`core/rollback.py`, `GraphRollbacker` with `RollbackScope.SINCE_TIMESTAMP`):
  reopen edges closed at/after the merge start and delete edges created at/after it. The rollback
  takes the operation's timestamps. Both
  passes cover two branches (`core/query/rollback.py`, `_rollback_branches`): the target branch,
  where the window follows the scope (with `SINCE_TIMESTAMP`, it starts at the earliest of the
  timestamps), and the global branch, where an edge matches only when its timestamp is *exactly* one
  of them. A global edge stamped at one of the operation's timestamps was written by this operation,
  but any other global timestamp came from an unrelated write on some other branch and has to
  survive — the global branch is written by every branch, so a range there would over-revert. Each
  pass runs as its own statement — chaining them into one statement stacks planner Eager buffers and
  can exhaust the database's transaction memory pool on large rollbacks — and each is a single
  label-less pass over those branches' edges: the `from`/`to` range predicates cannot use the
  per-type relationship indexes, so type-scoped statements would only multiply the full passes. Each
  pass also cleans up after its own edges — deleting newly orphaned vertices in the same batch as
  the edge deletions that orphaned them, and restoring `previous_updated_at`/`previous_updated_by`
  no later than the edge reversal it belongs to (the delete pass restores in a transactional block
  that commits entirely before the first edge deletion). That ordering is what makes an interrupted
  rollback resumable: cleanup driven by ids collected in the recovering process would be lost with
  it, leaving orphans and stale metadata that a re-run could no longer find (the already reversed
  edges no longer match the window).

## The invariants recovery depends on

1. **The global merge lock is held for the entire merge window.** The `MergeLocker` `all_branches`
   lock (`core/merge/merge_locker.py`, `MERGE_LOCK_KEY`) is acquired before any graph write and held
   until the merge finishes. A dead worker cannot release it, so a held lock whose token names a
   worker that is no longer active is the failure signal for the whole `MERGING` state. An *absent*
   lock is deliberately treated as ambiguous (a cache flush during a healthy merge looks the same)
   and is only recovered under `--force`.

2. **The default branch is write-blocked for the whole window.** From the `OPEN→MERGING` transition
   until recovery, every worker reads a shared `merge:protected` cache key
   (`core/merge/write_blocker.py`, `MergeWriteBlocker`) and rejects default-branch and source-branch
   writes. The key is set before the first graph write and is immediately consistent (one shared
   key), so no unrelated write interleaves into the window. This is the invariant that makes "revert
   everything at/after the merge start" correct: within that window, every default-branch write
   belongs to this merge. The recurring scan reconciles the volatile key against the durable branch
   status, which is reloaded at startup — so protection survives a restart or cache flush. It does not
   delete a key while a live worker holds the merge lock, because a merge sets the key before it saves
   its branch as `MERGING`, and waits for the graph lock in between.

3. **Every merge-window write is stamped with one of the merge's timestamps, and lands on the
   target branch or the global branch.** The graph merge stamps its writes with the merge timestamp
   `$at`, persisted on the branch as `merge_started_at` at the `MERGING` transition. Each step of the
   schema changes stamps its schema save and its migrations with a timestamp of its own, later than
   the merge timestamp and than the step before it
   (`core/merge/schema_step_applier.py::MergeSchemaStepApplier`), and `mark_step_running` stores it
   as the step's `at` before the step's first graph write. The bulk graph-merge queries write only to
   `branch = $target_branch`. What writes outside the target branch is branch-agnostic retirement,
   which closes global-branch edges. It reaches the window two ways: the merge's own re-evaluation
   for the nodes whose deletion it carried over
   (`DiffMerger._retire_agnostic_fields_of_deleted_nodes`), at the merge `$at`, and an agnostic-field
   removal migration of a step (`AttributeRemoveQuery`, `node_relationship_remove`), at the timestamp
   of that step. After the bulk owner merge, `DiffMerger._apply_owner_diff_resolutions` writes the
   owner state that each conflict resolution selects, through `OwnershipRepository.write`, on the
   target branch and at the merge `$at`. The rollback receives the merge timestamp and the timestamp
   of each step that started: a range from `merge_started_at` over the target branch, plus an
   exact-timestamp query for each of them over the global branch, reverses exactly the merge's edges.

   The in-process rollback takes the step timestamps from `MergeSchemaStepFailedError` or
   `MergeFinalCheckFailedError`, and otherwise from the stored steps of the application. When it
   cannot read the application after a step may have started (the checks before the graph merge
   stored an application and the graph merge ended), it does not roll back: it sets the branch to
   `MERGE_FAILED` and the write protection to `MERGE_FAILED`, as after an incomplete rollback, so the
   recovery finds the merge. When no step can have started, it rolls back at the merge timestamp
   alone. The recovery reads them from the stored steps (`MergeApplicationRecord.step_timestamps`);
   when no application of the branch has the merge's `merge_started_at`, it rolls back at the
   merge timestamp alone.

4. **Only the graph merge and the steps of the schema changes write to the default branch during
   the window.** A step saves the schema or runs migrations, at its own timestamp. The merge also
   writes the records of the schema changes and the metadata copy of invariant 5, which the range
   rollback does not reverse: the records carry no `branch` property, and the copy writes no edge.
   The copies of the schema changes that a completed merge writes on the default branch are deleted
   by `MergeApplicationRepository.undo_merge_completion`, which `MergeApplicationCloser` calls before
   it sets an application to `rolled_back`: by the merge, when it fails after the copies and before
   `MERGED`, inside its rollback, under the global schema lock and before the write protection is
   lifted; and by the recovery, for an application that is `applied`, or `failed`, whose status does
   not say whether the copies were written. A `running` application has no copies, because the
   completion writes them and the `applied` status in one statement. The recovery sets a `running`,
   `applied` or `failed` application to `rolled_back` with the error `MERGE_RECOVERED_ERROR`, which
   replaces the error that the merge or the detection stored, such as the text of a merge that could
   not be rolled back; it leaves a `refused` or `rolled_back` application as it is. IPAM
   reconciliation is deliberately submitted *after* the `MERGED`
   transition (`core/merge/post_merge.py`), so it never runs for a merge that failed before `MERGED` and
   never leaves partial IPAM state for recovery to reverse. Repository (git) merges are also deferred
   past `MERGED`.

5. **Vertex metadata carries a restorable previous value.** The rollback restores
   `updated_at`/`updated_by` from `previous_updated_at`/`previous_updated_by` on every endpoint
   vertex whose `updated_at` equals any of the operation's timestamps — not
   the whole window, and not varying with the scope. A vertex stamped without a snapshot was new to
   the branch, so restoring its NULL snapshot correctly resets its metadata to unset. The exact
   match also keeps the restore idempotent when every writer of the operation received the
   operation's earlier timestamps: the restored value is then the one from before the operation,
   which is not one of the timestamps, so a later pass or a re-run cannot null what an earlier one
   put back. When a writer did not receive them, a restored value can be one of the timestamps and a
   later match nulls the metadata (see the re-evaluation bullet on a step that misses the earlier
   timestamps). The rollback's `ats` must include every timestamp that the operation's writers
   received in `operation_ats`: rolling back only some of them restores a vertex to its value from
   before the whole operation while the edges of the earlier steps remain. The diff-merge write path
   co-writes those `previous_*` fields (`core/diff/query/merge.py`, `DiffMergeMetadataQuery`), the
   owner write of the conflict resolutions co-writes them on the attribute vertex that holds the
   owners (`core/ownership/queries.py`, `OwnerStateWriteQuery`), and the schema-migration queries that bump vertex metadata do the same (e.g.
   `core/migrations/schema/attribute_kind_update.py`, `core/migrations/query/attribute_add.py`,
   `node_duplicate.py`, `node_remove.py`).

   A migration writer saves the previous value only when the vertex's `updated_at` is unset or is
   not one of the operation's timestamps (`stamp_vertex_metadata` in
   `core/query/vertex_metadata.py`). The operation's timestamps are the query's `operation_ats` (a
   `Query` argument that schema migrations fill from `MigrationInput.operation_ats`), and the stamp
   helper always adds the write's own `at`. A vertex changed by several steps keeps the value from
   before the operation when each step's `MigrationInput.operation_ats` holds the earlier steps'
   timestamps. The schema migration flow (`core/migrations/schema/tasks.py`) fills them from
   `SchemaApplyMigrationData.operation_ats`. A schema load leaves that list empty, so its migrations
   know only their own timestamp, which covers an operation stamped at one timestamp. This is what
   lets the metadata restore cover both merge-diff and migration collateral without enumerating
   which step touched which node. The number pool writers that a NumberPool attribute-add migration
   runs after its queries (`core/query/resource_manager.py`) stamp with only their own `at`, not
   `MigrationInput.operation_ats`.

   A schema save stamps a schema vertex and its attribute and relationship vertices without keeping
   the previous value, and receives no `operation_ats`. So before the first step that saves the
   schema, the merge copies `updated_at` and `updated_by` into `previous_updated_at` and
   `previous_updated_by` on every vertex of a kind of `INTERNAL_SCHEMA_NODE_KINDS`, on any branch,
   and on its attribute and relationship vertices
   (`core/merge/schema_vertex_metadata.py::SchemaVertexMetadataCopyQuery`). The graph merge leaves
   out the schema vertices, so the copy holds their value from before the first schema save of the
   merge; a later save of the same merge changes `updated_at` only, and the restore puts the copied
   value back. Outside a transaction the copy commits batches of
   `SCHEMA_VERTEX_METADATA_COPY_BATCH_SIZE` schema vertices; it writes no edge and no timestamp, and
   running it again gives the same result.

6. **Repository (git) merges are out of scope.** They are not graph edges on the target branch, so the
   range rollback does not reverse them. Recovery restores the graph and node metadata only.

## Destination schema metadata

The schema hash and `schema_changed_at` are plain properties of the destination `Branch` vertex, so
the range rollback does not revert them. A process returns its cached branch without reading the
stored hash; its registry refresh (`tasks/registry.py::refresh_branches`, run on a schedule and on a
refresh message) reloads the schema when the cached hash differs from the stored one. So the stored
hash must always describe the stored schema.

- **Capture.** Once it holds the graph lock, which includes the schema lock, the merge captures the
  destination from the database (`_capture_pre_merge_state`), reloading the schema when the stored
  hash differs from the cached one, then stamps its start. A schema load that holds the schema lock
  while the merge waits for it commits before the capture, so it is part of the captured state and
  outside the rollback range. A merge that fails before the capture only lifts the write protection.
- **Realignment.** Both recovery paths call `DestinationSchemaRealigner.realign`. It recomputes the
  hash from the stored schema and, when the stored hash differs, saves it with the captured
  `schema_changed_at`, since the range rollback has restored the captured schema.
- **In-process rollback.** `MergeRollbackHandler` reverts and realigns under the global schema lock,
  only when the graph merge began writing (`DiffMerger.has_started`), then sets the registry from the
  realigned schema. It closes the application of the merge under the same lock, before
  `MergeStateRestorer` reopens the source branch and lifts the write protection.
- **Out-of-process recovery.** `MergeFailureRecoverer` realigns with the `schema_changed_at`
  persisted on the source branch and refreshes the cached destination branch, but does not set the
  schema registry.
- **Registry refresh.** A refresh applies the schema diff to the cached schema in place and never
  writes the stored hash, so a stored hash that does not describe the stored schema can leave a
  process with a partial schema until a restart.

**Schema loads that wait for the schema lock.** A schema load that passed the write-block check
before the merge set its key waits for the schema lock until the merge releases the graph lock, after
its steps or after its rollback, and checks the write protection again once it holds the lock. So it
never writes during the merge window.

## Re-evaluate recovery if any of these change

- The merge lock stops being held for the whole window, or its token stops identifying the worker —
  detection's liveness signal breaks.
- A merge-window writer starts writing to the default branch at a timestamp other than the merge
  `$at` or the timestamp of its step, or before the `merge:protected` key is set — the range revert
  would miss or over-reach.
- A merge-window writer starts writing to a branch other than the target or the global one, or
  stamps global-branch edges at anything other than the merge `$at` or the timestamp of its step —
  the rollback covers only those two branches, and only the exact timestamps on the global one.
- A step writes the graph before its timestamp is stored on its step, or the application of a merge
  can no longer be found by its source branch and `merge_started_at` — a recovery would roll back
  without that step's timestamp, and leave its global-branch edges and vertex metadata.
- A merge writes something outside the branch-scoped edges, as its copies of the schema changes are —
  the range rollback does not reverse it, so the merge and the recovery each need their own undo.
- A schema vertex is saved before the metadata copy, or a schema save starts keeping its own
  previous value — the restore would put back a value from inside the merge.
- Any pre-`MERGED` step (a new follow-on, or IPAM/repository sync moved back before `MERGED`) starts
  mutating default-branch graph state — recovery would leave it partially applied.
- A step stamps vertex metadata at a merge timestamp without receiving the earlier steps'
  timestamps in `operation_ats` — the vertex saves the earlier step's stamp as its previous value.
  When the rollback is given both timestamps, each edge row runs its own restore, so the restore
  matches the vertex again after it restored the earlier step's stamp. That repeat comes from
  another edge of the same vertex, in the same batch or a later one, or from the other pass. The
  metadata ends up unset when more than one edge reversal reaches the vertex, and with the earlier
  step's stamp when only one does. Neither is the value from before the operation.
  `core/migrations/schema/tasks.py` fills `MigrationInput.operation_ats` from
  `SchemaApplyMigrationData.operation_ats`, so a caller that leaves the list empty gives its
  migrations only their own `at`.
- A merge-window writer bumps vertex `updated_at`/`updated_by` to the merge `$at` without
  co-writing `previous_*` — the restore still fires on those vertices and writes whatever
  `previous_*` holds (unset, or a leftover snapshot from an older operation), silently corrupting
  their metadata instead of restoring it. Only a writer stamping a *different* timestamp is out of
  the restore's reach.
- The write block stops being immediately consistent (e.g. a per-worker cache instead of one shared
  key) — an unrelated write could interleave into the rollback window.

## Key Files

| File | What |
|------|------|
| `core/merge/failure_identifier.py` | `MergeFailureIdentifier`, `scan_for_failed_merges` — dead-merge detection + protection-key reconcile |
| `core/merge/failure_recoverer.py` | `MergeFailureRecoverer` — rollback, PC/branch reset, lock release, protection lift |
| `core/merge/write_blocker.py` | `MergeWriteBlocker`, `MergeProtectionState` — the shared `merge:protected` write block |
| `core/merge/merge_locker.py` | `MergeLocker`, `MERGE_LOCK_KEY`, `get_merge_lock_holder_worker_id` — the global merge lock and its holder |
| `core/rollback.py` | `GraphRollbacker` — orchestrates the per-phase range revert + metadata restore |
| `core/query/rollback.py` | per-phase rollback queries, `RollbackScope` |
| `core/query/vertex_metadata.py` | `stamp_vertex_metadata` — the Cypher that stamps vertex metadata and keeps the value from before the operation as the previous one |
| `core/diff/query/merge.py` | `DiffMergeMetadataQuery` — co-writes `previous_*` for the merge diff |
| `core/merge/orchestrator.py` | `BranchMergeOrchestrator` — publishes the write protection, sets `merge_started_at` at `MERGING`, rolls back with the step timestamps, sets `MERGE_FAILED` when the rollback is incomplete, lifts the protection at `MERGED` |
| `core/merge/rollback_handler.py` | `MergeRollbackHandler` — the in-process rollback: revert, realignment and close of the application under the global schema lock, then the call of the state restorer |
| `core/merge/state_restorer.py` | `MergeStateRestorer` — restores `branched_from`, sets the source branch to `OPEN`, then lifts the write protection |
| `core/merge/application_closer.py` | `MergeApplicationCloser` — closes the application of a merge that did not end, for the merge, the detection and the recovery |
| `core/merge/schema_step_applier.py` | `MergeSchemaStepApplier` — gives each step its timestamp and runs the metadata copy before the first schema save |
| `core/merge/schema_vertex_metadata.py` | `SchemaVertexMetadataCopyQuery` — the copy of the metadata of every schema vertex |
| `core/schema_change/merge_application_repository.py` | `MergeApplicationRepository` — the application of a merge, its step timestamps, `undo_merge_completion` |
| `core/merge/post_merge.py` | `PostMergeDispatcher` — submits the repository merges and the IPAM reconciliation after `MERGED` |
| `tasks/merge_watcher.py` | The recurring detection cron, which also submits the end of each stopped rebase |
| `cli/recover.py` | The `infrahub recover merge` operator command |

## See Also

- [Branch Status](branch-status.md) — the `BranchStatus` lifecycle and the write gate
- [Coalesced Recompute on Merge and Rebase](merge-recompute.md) — the post-`MERGED` recompute path
- [Applying a Staged Schema Change](schema-change-apply.md#recovery-of-a-stopped-apply) — the recovery of
  a stopped apply, which uses `GraphRollbacker`, `DestinationSchemaRealigner` and `StaleLockCleaner`
