# Branch Status Enforcement

> Part of: `dev/knowledge/backend/` | Related: [architecture.md](architecture.md), [mutations.md](mutations.md)

How Infrahub enforces read-only constraints on branches based on their lifecycle status.

## BranchStatus Enum

`backend/infrahub/core/branch/enums.py`

| Value | Meaning | Mutations allowed |
|-------|---------|-------------------|
| `OPEN` | Active, writable | All |
| `NEED_REBASE` | Behind main; must rebase before changes | `BranchRebase`, `BranchDelete`, `BranchCreate`, `ProposedChangeCreate` |
| `NEED_UPGRADE_REBASE` | Schema version behind | `BranchDelete` |
| `DELETING` | Deletion in progress or failed; hidden from branch reads, and its name stays taken because the deletion finds its data by branch name | `BranchDelete`, to run a failed deletion again. No status check refuses a write sent on the branch itself: it fails once the API server has removed the branch from its registry |
| `MERGING` | Merge in progress; branch and default branch write-blocked | `BranchCreate`, `BranchDelete` (of uninvolved branches) |
| `MERGE_FAILED` | A merge died (worker killed mid-merge); branch and default branch stay write-blocked until recovery | `BranchCreate`, `BranchDelete` (of uninvolved branches) |
| `MERGED` | Successfully merged; permanently read-only | `BranchDelete` only |

`MERGED` is terminal — there is no transition back to `OPEN`. `MERGING` is transient: it becomes `MERGED` on success, reverts to `OPEN` if the merge rolls back, or is flipped to `MERGE_FAILED` if the merge worker dies. `MERGE_FAILED` is cleared only by recovery (it returns the branch to `OPEN`).

A branch carries one status, not a history of them: `Branch` is a `StandardNode`, outside branch-aware versioning. A time-travel read (`at=...`) therefore cannot reconstruct which branches existed, or what status they held, at a past time. Select branches by their current state and document the answer as "as the branch list stands now" — a row set filtered partly by the requested time and partly by today's status answers as of neither.

### Deletion of a branch

`backend/infrahub/core/branch/delete_coordinator.py`, `backend/infrahub/core/branch/data_deleter.py`

The edges of a branch carry its name and not its ID, so a deletion can only find its data by name. These rules keep it away from a new branch that takes the name:

- The name stays taken until the deletion removes the `Branch` node, which is its last step.
- `BRANCH_DELETE` carries the ID of the branch. The flow stops when the branch that has the name now has another ID.
- Two deletions of one name run one after the other, under the `branch_delete` lock. The second one finds that the `Branch` node is gone, so it freezes no diffs and removes no data. When a worker dies during a deletion, a new attempt waits until `CLEAN_UP_DEADLOCKS` releases the lock, after `INFRAHUB_CACHE_CLEAN_UP_DEADLOCKS_INTERVAL_MINS` (15 minutes by default).
- The tasks that follow a deletion run after the name is free. `cancel_proposed_changes_branch` cancels only the proposed changes created before the deletion, and `git_branch_delete` keeps the Git branch when a branch that syncs with Git has the name, because that can only be a new one.
- Releases before the name stayed taken could store a `DELETING` branch and a live branch with one name, and their data cannot be told apart. `Branch.get_by_name` returns the live one, and migration 075 leaves both in place. Once the live one is deleted, the name stays taken until the other one is deleted too.

Two tasks still work by name only: `branch-purge-tasks`, which removes the ended flow runs of the branch, and a pending delivery that was asked to delete a Git branch (`delete_source_git_branch`, see [git-push-queue.md](git-push-queue.md#the-kept-source-branch)).

### Failed merge detection

`backend/infrahub/core/merge/failure_identifier.py`

A merge holds the global `all_branches` merge lock for its whole `MERGING` window; the lock token encodes the holder's `worker_id`. When the holding worker dies, the lock stays held by a `worker_id` that is no longer in the active-worker set. `MergeFailureIdentifier.scan` flips such a branch `MERGING → MERGE_FAILED` (after a configurable grace period, `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS`, that absorbs a transient heartbeat blip) and updates the `merge:protected` key to `"{branch}::MERGE_FAILED"`. It runs from the recurring `MERGE_WATCHER` workflow (one-minute cron, single-flighted), from a check at server startup, and the recurring scan also reconciles the cache key against the durable branch status so protection self-heals after a restart or cache flush. A healthy in-progress merge (lock held by a live worker) is never flagged.

## BranchStatusChecker

`backend/infrahub/branch/status_checker.py`

A single class that centralises the status checks. Use this instead of checking `branch.status` inline.

```python
from infrahub.branch.status_checker import BranchStatusChecker

checker = BranchStatusChecker(db=db, merge_write_blocker=merge_write_blocker)
checker.check_merge_status(branch)        # raises BranchAlreadyMergedError if MERGED
checker.check_needs_rebase_status(branch) # raises BranchNeedsRebaseError if NEED_REBASE
await checker.check_merging_status(branch) # raises MergeInProgressError if blocked by a merge
await checker.check(branch)               # runs all three checks
```

Call `check()` when all statuses must be blocked (e.g., REST endpoints). Call individual methods when one status needs a carve-out (e.g., ProposedChangeCreate is allowed on NEED_REBASE but not MERGED).

## Write protection during merge

`backend/infrahub/core/merge/write_blocker.py`

While a merge runs, writes are blocked on two branches: the **source branch** (it is heading to `MERGED`) and the **default branch** (the merge target — the block is transient and lifts when the merge completes). Other branches stay writable.

The gate is driven by `MergeWriteBlocker`, which manages the shared `merge:protected` cache key with value `"{branch}::{state}"` (`MergeProtectionState.MERGING` or `MERGE_FAILED`). The merge flow in `backend/infrahub/core/branch/tasks.py` sets the key before any graph write and deletes it when the merge completes or rolls back. Every worker sees the same state with a single cache lookup per top-level mutation.

`check_merging_status()` reads the key and raises when the write target is the merging branch or the default branch. The key's state decides which error: a `MERGING` key raises the transient, retryable `MergeInProgressError` (code `MERGE_IN_PROGRESS`), while a `MERGE_FAILED` key raises the durable `MergeRecoveryRequiredError` (code `MERGE_RECOVERY_REQUIRED`, HTTP 423) whose message directs an administrator to run `infrahub recover`. `MergeRecoveryRequiredError` is a sibling of `MergeInProgressError`, not a subclass, so the error-catalogue resolver cannot collapse it onto the retryable code. If the cache is unreachable, it falls back to the durable branch status in the database (`_check_merging_status_from_db`), so a cache outage only blocks writes when a merge is genuinely in progress or failed.


## Enforcement Points

### 1. GraphQL Middleware (catch-all)

`backend/infrahub/graphql/middleware.py`

The primary gate. Intercepts every incoming mutation before it reaches the resolver.

```python
ALLOWED_MUTATIONS_ON_NEED_REBASE_BRANCH = ["BranchRebase", "BranchDelete", "BranchCreate", "ProposedChangeCreate"]
ALLOWED_MUTATIONS_ON_MERGED_BRANCH = ["BranchDelete"]
ALLOWED_MUTATIONS_DURING_MERGE = ["BranchCreate", "BranchDelete"]
```

`raise_on_mutation_for_branch_status` checks the allowlists on every top-level mutation field (the merge-protection cache key is read once per mutation, not once per resolved field). Add new mutations to the appropriate allowlist if they must be permitted on restricted branches. `BranchDelete` is allowed during a merge but verifies itself that it is not deleting the merging branch.

### 2. Per-Mutation Guards (defence-in-depth)

Some mutations need explicit status checks beyond the middleware for richer error messages or REST-path coverage:

| File | Mutation | Check |
|------|----------|-------|
| `graphql/mutations/branch.py` | `BranchMerge` | Rejects `MERGED` source; rejects new merges/rebases while any merge is in progress |
| `graphql/mutations/branch.py`, `core/branch/creator.py` | `BranchCreate` | Rejects a name that another branch holds, including a `DELETING` branch |
| `graphql/mutations/branch.py` | `BranchDelete` | Rejects deleting a `MERGE_FAILED` branch until recovery, enforced against the branch's durable status in the database so it holds regardless of which branch the request targets and even after the volatile write-protection cache key has been dropped; also rejects deleting the branch currently being merged |
| `graphql/mutations/proposed_change.py` | `ProposedChangeCreate` | Rejects `MERGED` source branch |

### 3. REST API Endpoints

`backend/infrahub/api/schema.py` and `backend/infrahub/api/artifact.py` call `BranchStatusChecker().check(branch)` and raise `ValidationError` (HTTP 422) for both `MERGED` and `NEED_REBASE` branches.

### 4. Permission System

`backend/infrahub/permissions/report.py` — `get_permission_report()` returns `DENY` for `create`, `update`, and `delete` actions when `branch.status` is `MERGED` or `NEED_REBASE`. This propagates the constraint to the UI via the permissions API so action buttons are disabled before the user attempts the mutation.

Exception: Branch delete is handled by the middleware allowlist, not by the permission system, so the permission report does not auto-deny delete on Branch objects.

### 5. Derived-Value Recompute Writes

`backend/infrahub/core/recompute/merge_gate.py` — computed attributes, display labels and human-friendly ids are written from task workers, outside the GraphQL middleware. `MergeSourceWriteGate` holds such a write while its branch is the source of an in-progress merge and drops it once the branch has merged; it leaves the default branch unheld. A write that passes the check holds the write lock of its branch until it commits, and `MergeStartGate` waits for that lock once the write block is set, so the merge refuses to start while such a write is still in progress at the wait limit. See [merge-recompute.md](merge-recompute.md) for why.

## Status Transition in merge_branch()

`backend/infrahub/core/branch/tasks.py`

Setting `MERGED` is the point of no return of the merge flow. It comes only after the graph merge, schema updates and migrations succeed. If any of them fails, the merge rolls back and the branch remains `OPEN`. Diff finalization runs next and only logs a failure, so the branch still becomes `MERGED`. The repository merge runs after `MERGED`, as a follow-up, so a Git merge that fails leaves the branch merged in Infrahub and not in Git: see [Git Integration](git-integration.md#two-checks-keep-a-merge-on-the-commits-the-graph-imported).

After setting `MERGED`, the flow triggers `BRANCH_CANCEL_PROPOSED_CHANGES` to cancel any open proposed changes that reference the merged branch as their source.

A merge that cannot go ahead for a reason the user can clear raises a `ValidationError` subclass registered with `@suppress_traceback_in_logs` (`backend/infrahub/log.py`): `MergeRefusedError`, `MergeRepositoryImportError`, `RepositoryNotSynchronizedError`, `RepositoryCredentialsRefusedError`, `MergeConflictsUnresolvedError` and `MergeConstraintsViolatedError`. The task log then shows the refusal message in the `Finished in state Failed(...)` line, with no traceback. The first four are raised before the merge start is recorded, so the branch stays `OPEN`. The conflict and constraint refusals come from the graph merge, after the branch is set to `MERGING`; the rollback returns it to `OPEN`. The filter matches the exact type, so a new refusal needs a registered type of its own, or raises `MergeRefusedError`; a plain `ValidationError` keeps its traceback. A merge refused because the merge of another branch failed and needs recovery raises `MergeRecoveryRequiredError`, which is not registered, so its traceback stays in the log. The proposed change merge returns the message of each refusal as its failed state, except a constraint refusal, which it records as a failed Schema Integrity check.

## Adding a New Status Check

If a new endpoint or mutation must respect branch status:

1. Import `BranchStatusChecker` and call `check()` or a specific method.
2. If it's a GraphQL mutation that should be allowed on a restricted branch, add it to the appropriate `ALLOWED_MUTATIONS_*` constant in `middleware.py`.
3. Add a component test in `backend/tests/component/branch/test_status_checker.py` and a functional test for the specific endpoint (see `backend/tests/functional/merge/test_merge_in_progress_block.py`).

## See Also

- [architecture.md](architecture.md) — Overall backend structure
- [mutations.md](mutations.md) — GraphQL mutation dispatch flow
- [merge-failure-recovery.md](merge-failure-recovery.md) — Recovering a failed merge and lifting the `MERGING`/`MERGE_FAILED` write block
- [testing.md](testing.md) — Test infrastructure patterns
