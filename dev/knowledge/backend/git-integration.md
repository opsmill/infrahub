# Git Integration

> Part of: `dev/knowledge/backend/` | Related: [Git Sync](git-sync.md), [Git Push Queue](git-push-queue.md), [Architecture](architecture.md)

How Infrahub models an external git repository, where the repository object comes from, and which
branch each operation actually targets. Read this before changing anything in `backend/infrahub/git/`:
the branch a given call site operates on is decided in three different places, and the most common
class of bug is an operation silently targeting the wrong one.

Branch import and mapping rules are covered in [Git Sync](git-sync.md) and are not repeated here.

## Two things are called "default branch"

These are independent and must never be substituted for one another.

| Term | Meaning | Source |
|---|---|---|
| `registry.default_branch` | Infrahub's own default branch. | `INFRAHUB_INITIAL_DEFAULT_BRANCH`, set once at initialization (`config.py::InitialSettings.default_branch`) |
| `CoreRepository.default_branch` | The branch on the **remote** that Infrahub treats as this repository's trunk. | Schema attribute, mandatory, defaults to `main` (the `default_branch` attribute on `CoreRepository` in `core/schema/definitions/core/repository.py`) |

`CoreRepository.default_branch` makes no claim about the remote's own default branch. Nothing in the
codebase reads `origin/HEAD`: `InfrahubRepositoryBase.get_branches_from_remote` skips the HEAD ref
outright, and there is no symbolic-ref anywhere in the module. A repository whose remote default is
`stable` but whose `default_branch` is `develop` is a valid, working configuration that simply means
"treat `develop` as this repository's trunk".

`CoreReadOnlyRepository` has no equivalent. It tracks a single `ref` attribute instead, and the
branch-mapping helpers are never used on it.

## Resolving the trunk on the repository object

Every construction of a read-write repository object reads the trunk from the repository node, on
the Infrahub branch the operation runs on, whether or not the worker already has a clone. There is
no fallback to Infrahub's default branch. The lifecycle (the resolver, the required fields, which
branch the node is read on) is in
[Git Sync](git-sync.md#the-repository-object-and-where-its-default-branch-comes-from).

`get_initialized_repo` is the factory most flows construct through: artifacts, transforms,
generators, computed attributes, proposed-change diffs and checks, and the message-bus git
operations. It is TTLCached for 30s keyed on repository id, name, kind, commit and the Infrahub
branch.

## Storage is per worker, not shared

Each task worker keeps its own clones. In the development stack the `task-worker` service runs with
`replicas: 2` and `INFRAHUB_GIT_REPOSITORIES_DIRECTORY: /opt/infrahub/git` with **no volume mounted
at that path** (`development/docker-compose.yml`), so replicas share nothing. Any reasoning about
"the repository's local state" has to be per worker.

Layout under `directory_root` (`get_repositories_directory() / str(repository.id)`):

- `main`: the primary clone.
- `branches`: worktrees for branches.
- `commits`: worktrees for individual commits.
- `temp`: worktrees for commits pending validation.

The `main` directory name is literal and unrelated to any branch name.
`InfrahubRepository._resolve_worktree_identifier` maps a non-Infrahub-default trunk onto that same
`main` identifier.

## How the workers converge

There is no primary worker and no shared filesystem. Convergence is a broadcast, and every
git-state mutation is serialized by a per-repository distributed lock taken as
`lock.registry.get(name=<repository name>, namespace="repository")`.

After mutating git state, the initiating worker resolves a concrete SHA and sends
`RefreshGitFetch` carrying it (six emission sites in `git/tasks.py`, covering repository add
read-write and read-only, periodic sync, branch create, read-only pull, and merge). Every other
worker takes the same repository lock, fetches, and then either hard-resets onto the pinned SHA or,
when no SHA was supplied, pulls (`git/convergence.py::WorktreeConverger`, which the `fetch` handler
in `message_bus/operations/git/repository.py` builds). A worker ignores its own broadcast by
comparing `meta.initiator_id` against `WORKER_IDENTITY`. A worker that lacks the branch creates its
worktree in its own clone only and never pushes it, so a branch deleted on the remote after the sync
does not come back.

The periodic sync sends one message per repository per cycle. Its `branches` list starts with the
trunk, on every cycle, and then names every other branch the cycle advanced, each with its pinned
commit. The trunk is listed at its local head even when its import failed; any other branch whose
import failed is not listed. The receiving worker resets each entry inside one lock hold and after
one fetch, and a branch it cannot reset is logged and skipped. The single-branch fields repeat the
first entry, so a worker on older code still converges the trunk. The message is sent even when a
branch of the cycle failed. Listing the trunk on an idle cycle is what brings back a worker that
missed an earlier message. When the cycle cannot read the trunk's commit, the trunk entry carries no
commit, and every worker pulls the trunk instead of resetting it.

Pinning a SHA rather than a branch name is deliberate: the remote may advance between the
initiating worker's operation and a receiving worker's fetch, and a pull would land that worker
somewhere else. The handler passes `update_commit_value=False`, so a broadcast never writes to
the graph - the initiating worker owns that write.

`InfrahubRepositoryBase.reset_to_commit` is the primitive behind the pinned path. It hard-resets
the branch worktree and intentionally discards local divergence, on the principle that a worktree
is a disposable mirror of the remote. It does not contact the remote; the caller must have fetched
the commit first.

### No path runs `git pull`

The broadcast that pins a commit hard-resets onto it with no comparison, as above. The paths that
move a branch worktree to the remote head compare it with that head by ancestry first, and reset a
worktree that does not lead to it:

- The periodic sync resets in its collector. `compare_local_remote` compares heads by equality only,
  and the collector then classifies each branch by ancestry.
  [Git Sync](git-sync.md#rewritten-history) describes how.
- `InfrahubRepositoryBase.pull` fetches the branch and hard-resets onto the remote head when the
  worktree does not lead to it. Otherwise it fast-forwards with `git merge --ff-only`, whatever the
  pull settings of the clone. It writes no rewrite record and emits no event.

`pull` runs only for a message entry that pins no commit, as [above](#how-the-workers-converge).

## Sync triggers, and what does not wait for what

| Trigger | Entry point | Notes |
|---|---|---|
| Periodic sync | `git.tasks.sync_remote_repositories` | Cron `* * * * *`, `concurrency_limit=1`, `CANCEL_NEW` (`workflows/catalogue.py::GIT_REPOSITORIES_SYNC`). Pull direction only; it never pushes. |
| Add repository | `git.tasks.add_git_repository` / `..._read_only` | Clone, import, broadcast. |
| Create branch | `git.tasks.create_branch` | Create in git, push, broadcast. |
| Branch merge, also from a proposed change | `core/merge/repository_merge_dispatcher.py` → `git.tasks.merge_git_repository` | Queue the merge of a read-write repository and deliver the queue ([The push queue](#the-push-queue)); copy the ref and commit of the source branch for a read-only one. A read-write repository whose branch records no commit, or the commit that the default branch recorded at the `branched_from` time of the branch (its creation or its last rebase) or records now, or whose branch has the name of the remote branch that a delivery pushes to, gets no queue entry and no merge flow: there is nothing to push (`git/writeback/content.py::read_pending_merges`). |
| Read-only pull | `git.tasks.pull_read_only` | On-demand fetch latest. |

The repository merge and post-merge regeneration run in **no fixed order**.
`PostMergeDispatcher.run_follow_ups` submits the repository merge and then `BRANCH_MERGE_POST_PROCESS`;
both go through `submit_workflow` (`services/adapters/workflow/worker.py`), which is
`arun_deployment(..., timeout=0)` and returns immediately. `post_process_branch_merge`
(`core/branch/tasks.py`) dispatches regeneration without waiting on the repository merge, and artifact
generation reads the destination branch's commit from the graph node at the moment it runs. The
order does not matter, because the dispatcher queues the merge of each read-write repository before
either flow is submitted, and the regeneration barrier holds the regeneration that the repository owns
until the delivery records and imports the new commit and then releases the held items
([Git Push Queue](git-push-queue.md#the-regeneration-barrier-and-the-release)). When the dispatcher
cannot read or queue the merge, the merge flow queues it later and holds a regeneration of every
definition of the repository with it.

## Pushing back to the remote

`InfrahubRepository.push` sends the worktree HEAD rather than a bare branch name:

```python
# git/repository.py::InfrahubRepository.push
remote_branch = self._get_mapped_remote_branch(branch_name=branch_name)
with stalled_transfer_limit(repo=repo, timeout_seconds=timeout_seconds):
    push_infos = repo.remotes.origin.push(
        refspec=f"HEAD:refs/heads/{remote_branch}", progress=progress, kill_after_timeout=timeout_seconds
    )
```

A bare refspec would have no local source on a worker whose clone never checked out a local branch
named after the remote one, which is the case whenever the trunk is not Infrahub's default. Before
`push` sent the worktree HEAD, that bare refspec failed with `src refspec <branch> does not match any`
while the merge still reported success; sending HEAD is what closed that gap.

### The push queue

Each merge of a git-synced branch that changes the content of a read-write repository waits in the
push queue of that repository until a delivery pushes it. A delivery fetches, checks each queued
commit against the remote, replays the queued commits by id onto the remote head, pushes once when
the remote lacks a queued merge, records the new commit, and imports it when the remote head had
moved past the recorded commit or an earlier import is still owed. A
failed attempt records its cause on the repository and keeps the queue. The delivery task retries a
failure that a later attempt can fix, the recovery check of the periodic sync restarts a lost
attempt, and a user can retry or abandon the queue. The periodic sync itself never pushes.

While a repository has pending pushes, the paths that import its default branch wait, because an
import of the remote head would remove the objects of the pending merges.
[Git Push Queue](git-push-queue.md) describes the push state, the delivery, the import paths that
wait, the regeneration barrier and the known limitations.

Per-ref push rejections do **not** flow through the error classifier below. GitPython reports them on
the push result, not by raising `GitCommandError`, so `push()` raises `RepositoryPushRejectedError`
itself. Its `reason` (`git/models.py::PushRejectionReason`) comes from the push result:

| Push result | `reason` |
|---|---|
| `[rejected]`, a non-fast-forward that Git refuses before it sends anything | `non-fast-forward` |
| `[remote rejected]` whose summary has Git's wording for a ref the remote cannot lock or update ("failed to lock", "failed to update ref", "reference already exists", "incorrect old value provided"), as when another push changed the ref first | `ref-update-failed` |
| any other `[remote rejected]`, such as a hook or a branch protection | `policy` |
| anything else | `unknown` |

The error's `remote_message` holds the remote's own `remote:` lines, in order. A host explains a
refusal only there, and GitPython keeps those lines out of `GitCommandError.stderr`. The message keeps
the wording of `_describe_push_rejection`.

A push that fails at the **transport** level (a 403 on the receive-pack advertisement, an expired
token, a refused connection, a TLS failure) is different: GitPython finds no porcelain status line to
parse and re-raises `GitCommandError`. `push()` catches that and routes it through the classifier
below, so it is converted to the typed error. A push never writes `operational_status`, while a
failed fetch does.

### Two checks keep a merge on the commits the graph imported

The Git merge reaches the remote after the graph merge, from the commits the graph records. Two
checks keep it on the commits the graph imported. Only the first one holds a merge after a plain push
and keeps the branch open:

- Before the graph merge, `merge_branch` reads the remote heads of the source branch and of the
  trunk with `git ls-remote` and compares them with the commits the graph records
  (`git/merge_readiness.py::RemoteHeadsMergeCheck`). It runs only for an open branch that syncs with
  Git, and only for its active repositories; a source branch with the remote name of the trunk
  compares only the trunk. While one head differs, it refuses the merge with
  `RepositoryNotSynchronizedError`, so the branch stays open and the user merges again after the
  next cycle imports the new head. It compares for equality, so a plain push to the source branch,
  or to the trunk of a repository whose branch records a commit other than the commit of its trunk,
  holds the merge too, not only a rewrite, until the next cycle imports the new head. A remote that
  refuses the credentials blocks the merge, with `RepositoryCredentialsRefusedError`, when the
  repository needs a Git merge: that Git merge would fail the same way after the graph merge. Any
  other failure to read a remote, and a remote not read before the total deadline of the check
  (`REMOTE_HEADS_DEADLINE_SECONDS`), logs a warning and does not block the merge. Both refusal
  errors are registered with `@suppress_traceback_in_logs`, so the task log of the merge shows the
  refusal message with no traceback. The reader keeps the error output of `git ls-remote` on the
  credentials error (`git_output`), without the command line, and before a credentials refusal the
  check logs it as a warning for each remote Git could not authenticate to. For a repository whose
  source branch records the commit its trunk records, or where neither branch records a commit, as
  after a failed first clone, the check reads the source branch only, and the dispatcher runs no Git
  merge for it: there is nothing to push. A value that is set but is not a full commit
  id is unknown, so the full check runs. While a repository has pending pushes, the sync does not
  import the trunk. A push to the trunk then holds the merge of each branch with something to merge
  in that repository until a delivery records the pushed commit, or until a user abandons the queue
  and the next cycle imports the new head ([Git Push
  Queue](git-push-queue.md#imports-that-wait-for-the-queue)).
- In the delivery of the Git merge (`git/writeback/service.py::RepositoryWritebackService`), the
  attempt fetches, then checks each queued merge against the remote before it replays the merges by
  commit onto the remote head of the trunk. The source commit comes in the queue entry, read when the
  merge was dispatched, because the source branch can be deleted before the delivery runs. The commit
  that the graph records for the trunk is read under the repository lock, because an earlier delivery
  can move it after the dispatch.
  - A trunk whose remote history does not contain the recorded commit is refused with the cause
    `destination-rewritten`, and a source commit that its remote branch no longer contains with the
    cause `source-discarded`. Nothing is pushed: a replay would put the discarded commits back on the
    remote.
  - A trunk whose remote head moved ahead of the recorded commit is not refused: the delivery merges
    onto that head, records the result and imports it, so the next cycle does not miss that head.

  A refusal comes after the graph merge: the branch is merged in Infrahub, the merge stays in the
  push queue of the repository, and the repository records the cause. The run fails, and its log
  says what the user can do: abandon the queue, or, after a conflict, merge the source branch on the
  remote by hand and retry ([Git Push Queue](git-push-queue.md#retry-and-abandon)).

## Repository state and branch support

Repository nodes are `BranchSupportType.AGNOSTIC` at the node level (`CoreRepository`,
`CoreReadOnlyRepository`, and `CoreGenericRepository` in
`core/schema/definitions/core/repository.py`), with the operational attributes overridden
individually:

| Attribute | Branch support | Consequence |
|---|---|---|
| `CoreRepository.commit`, `sync_status`, `internal_status` | LOCAL | Per-branch value, never diffed, never merged |
| The nine `CoreRepository.delivery_*` attributes | LOCAL | Read-only push state; Infrahub uses only the value on the default branch ([Git Push Queue](git-push-queue.md#the-push-state)) |
| `operational_status` | AGNOSTIC | One value shared by every branch |
| `name`, `description`, `location` | AGNOSTIC | One value shared by every branch |
| `CoreReadOnlyRepository.commit` and `.ref` | AWARE | Per-branch value that **does** reach diffs and merges |

`CoreReadOnlyRepository` sets `commit` to AWARE and adds an AWARE `ref` of its own. Reasoning that
per-branch repository state is invisible holds for `CoreRepository` and not for the read-only kind.

LOCAL is what makes per-branch repository state invisible to users. The diff query
(`core/query/diff.py`) selects only `node.branch_support IN [$branch_aware, $branch_agnostic]`, and
the bulk merge (`core/diff/query/bulk_merge.py`) touches only `branch_support = "aware"`. So a LOCAL
attribute never appears in a branch diff or a proposed change, and can never produce a merge
conflict. That is why nobody has ever had to resolve a conflict on `sync_status`.

`sync_status` still never diffs or conflicts, but it is no longer invisible to a merge. One rule,
`git/sync_status.py::classify_branch_import`, decides whether a repository's objects on a branch are
usable: `in-sync` or an inherited value passes, `error-import` is a failed import, and `syncing` or
`unknown` is an import with no completed result. An inactive repository always passes. Three places
apply the rule:

- the repository validator fails the proposed change pipeline;
- the proposed change `merge` action is reported unavailable, with the refusal as its reason;
- the branch merge orchestrator, through `MergeStartGate` (`core/merge/start_gate.py`), raises
  `MergeRepositoryImportError`. This covers `BranchMerge`, the SDK and proposed change merges. It checks
  twice: before the merge write blocker is set, so a refused merge never blocks the import writes it waits
  for, and again under the blocker, before the merge start is recorded, to catch an import that started
  or failed in between. A refusal leaves the branch OPEN with nothing to roll back. The error is
  registered with `@suppress_traceback_in_logs`, so the task log of the merge shows the refusal
  message in the `Finished in state Failed(...)` line, with no traceback.

Reading a LOCAL value on a branch does not tell you whether the branch wrote it. Branches are
isolated, so a branch that never imported a repository reads the value its base branch held at
`branched_from`, frozen there: a branch created while the default
branch was in `error-import` keeps reading `error-import` after the default branch recovers, until
it is rebased. The import check therefore only counts a value the source branch wrote
(`git/sync_status.py::RepositoryBranchSyncStatusReader`), recognised by the attribute's `updated_at`
being at or after `branched_from`; an inherited value is older and passes.

The comparison must be `>=`, not `>`. A rebase (`RebaseBranchQuery`) sets `from` on every live edge
of the branch to the rebase time and moves `branched_from` to that same time, so a value the branch
wrote before the rebase ends up with `updated_at == branched_from`.

AGNOSTIC buys conflict-freedom but **not** invisibility: agnostic nodes do reach the diff, forced
to `DiffAction.UPDATED` because a globally-stored node has no created/deleted distinction on a branch
(`core/diff/query_parser.py`). New per-branch operational state belongs on the repository node as a
LOCAL attribute, not on a related node.

## Staging repositories

A repository added on an Infrahub branch other than the default branch carries `internal_status` of
`staging` on that branch (`InfrahubRepository.internal_status`, a required field read from the node). For a
read-write repository, any merge of that branch into the default branch sets it to `active` there, whatever the
branch's `sync_with_git`
(`core/merge/repository_merge_dispatcher.py`). After the graph merge commits, the merge submits a Git merge
workflow, and that workflow writes the status (`git/tasks.py::_merge_into_destination`). The repository can
stay `staging` on the default branch when either step fails: a failed submission is logged as "Repository
merge failed after branch merge committed" (`core/merge/post_merge.py`), while a failure inside the workflow
fails that workflow's run and writes no such line. A read-only repository added on such a branch is also
`staging`, but its merge copies only `ref` and `commit` (`git/tasks.py::_merge_into_destination`) and leaves
its status unchanged. The staging branch is resolved per sync
from `RepositoryData.get_staging_branch` (`git/models.py`), which scans `branch_info` for the entry
whose `internal_status` is `staging`. `InfrahubRepository.collect_pending_imports` pairs that branch
with the repository's trunk: it advances the trunk worktree and imports its commit into the staging branch.
The other branches are not moved or imported until the repository is active, and their new commits are
logged at debug level only ([Git Sync](git-sync.md#branch-import-and-mapping)).

## Deleting a repository is destructive

`CoreRepository` cascades on delete to **transformations, queries, checks, generators and repository
groups** (five relationships on `CoreGenericRepository` with
`on_delete=RelationshipDeleteBehavior.CASCADE`). It also inherits `LineageOwner` and `LineageSource`,
so every node it created references it. Removing and re-adding a repository is not a cheap
reconfiguration step and should not be proposed as a remedy for a misconfigured attribute.

## How git errors are classified

`InfrahubRepositoryBase._raise_enriched_error_static` maps `GitCommandError.stderr` to typed
exceptions:

- `RepositoryNotFoundError`: "Repository not found", or Git's own line for an HTTP 404,
  `fatal: repository '<url>' not found`. A fetch and a push hand the classifier only the lines that
  start with `error:` or `fatal:`, so there only Git's own line can match.
- `RepositoryTLSError`: a certificate that Git does not accept.
- `RepositoryConnectionError`: an unreachable host, or a gateway 5xx.
- `RepositoryCredentialsError`.
- `RepositoryPermissionError`: authenticated but not authorized to push, such as a 403 on the
  receive-pack advertisement, "Write access to repository not granted" or "Permission to ... denied".
- `RepositoryInvalidBranchError`, or a generic `RepositoryError`.

`RepositoryNotFoundError` and `RepositoryTLSError` are subclasses of `RepositoryConnectionError`, so
every `except RepositoryConnectionError` catches them.

Two rules cover a Git command past the time limit that its caller passes as `kill_after_timeout`:

- A push that ran past its limit gets "process killed because it timed out" in its error lines,
  and raises `RepositoryConnectionError` with a message of its own. GitPython adds that line only
  after Git ends: the limit does not stop a push that hangs. So a push or a remote branch deletion
  that gets a limit also sets Git's low-speed limit for that command
  (`git/base.py::stalled_transfer_limit`). Git then ends an HTTP(S) transfer that sends no data for
  that long, with "Operation too slow", which raises the same error. An SSH transfer has no such
  limit.
- A direct Git call that GitPython's watchdog stops gets "Timeout: the command ... did not complete".
  It raises a `RepositoryError` that names the Git command and the limit, never the arguments, which
  can name worker paths. A write operation, such as the deletion of a remote branch, is a push to the
  remote, so it raises `RepositoryConnectionError` instead. The watchdog finds the child processes of
  Git with `ps --ppid`, so the backend image installs `procps`.

Every fetch from the remote runs through `git/bounded_command.py::run_git_with_deadline`: the fetch
of a read-only or a read-write repository, the fetch of `pull`, and the fetch before a conflict
check. It does not rely on GitPython for its limit. Git runs in a process group of its own, and the
group is stopped at the deadline that the caller gives, `FETCH_TIMEOUT_SECONDS` by default. This
also stops a fetch over SSH. The error says "git did not finish within", and it raises the same
`RepositoryConnectionError` as a push past its `kill_after_timeout`.

`git/base.py::operational_status_for_error` turns the typed error into the operational status, most
specific class first: every `RepositoryConnectionError` gives `ERROR_CONNECTION`, a credential or
permission error gives `ERROR_CRED`, and any other error gives `ERROR`. The permission and credential
failures share `ERROR_CRED`; the message carries the distinction.

It matches on **stderr text, not exit status**, because git exits 128 for virtually every fatal
error and an HTTP failure surfaces only as text from the libcurl remote helper. The matched
substrings are stable user-facing git and curl strings, but they are still strings: a wording change
upstream silently reclassifies an error to the generic fallthrough.

**Per-ref push rejections bypass it** (see above): they arrive on the push result, and `push()` types
them itself. Transport-level push failures do reach it, because those raise `GitCommandError`.

A diverged history gets a message of its own, never a conflict: the delivery checks the ancestry of
each commit before it merges. The classifier has no entry for git's "Need to specify how
to reconcile divergent branches", because only `git pull` writes that text and no path runs it. Only
"you have unmerged files", which is a conflict git observed, is reported as one.

## Known limitations

- **Editing `default_branch` after creation is not reconciled.** The attribute is freely editable and
  the periodic sync picks up the new value on the next cycle, but nothing re-clones, re-validates, or
  reconciles branches already imported under the old mapping. The commit recorded against Infrahub's
  default branch changes to the new trunk's history, and a previously imported branch of that name is
  left orphaned. `get_initialized_repo` is also cached for 30s, so an edit is served stale for up to
  that long; this is consistent with the lack of reconciliation rather than a separate bug. The edit
  itself is not recorded as a rewrite ([Git Sync](git-sync.md#the-re-target-marker)).
- **A skipped branch is re-evaluated every cycle.** A remote branch named like Infrahub's default, on
  a repository whose trunk is something else, is never created locally by the sync, so every sync
  usually skips it again and the process log repeats once a minute. The exception is a clone whose
  remote HEAD is that branch: the clone holds it locally, so it is not re-evaluated, and nothing is
  logged, until it moves. The operator-facing warning is gated separately, and a
  push to that branch can go unreported when more than one worker runs; both are covered in
  [Git Sync](git-sync.md#branch-import-and-mapping).
- **`CommitUpdatedEvent` is emitted but has no subscribers.** It is sent from
  `InfrahubRepositoryIntegrator.apply_import_plan` and no `EventTrigger` anywhere lists
  `infrahub.repository.update_commit` in its events set. It is not a working signal; wiring anything
  to it means introducing the first consumer. The merge path does not emit it at all, and the
  `RefreshGitFetch` handler explicitly suppresses the commit write that would.
- **Remote branch deletion keeps a branch only once a queued merge names it.**
  `git.tasks.git_branch_delete` keeps the remote branch while a queued merge comes from it. With
  `main.delete_branch_after_merge` and `git.delete_git_branch_after_merge` on, `BRANCH_DELETE` is
  submitted right after the repository merge (`core/merge/post_merge.py`). When the dispatcher
  cannot read or queue the merge, no queued merge names the branch yet, so the deletion can remove
  the only copy of the source commit, and the delivery is then refused with `source-discarded` ([Git
  Push Queue](git-push-queue.md#the-kept-source-branch)).
- **The push queue has limitations of its own**, such as a push to an SSH remote with no stall limit and a
  branch forked from the default branch while pushes are pending. They are listed in
  [Git Push Queue](git-push-queue.md#known-limitations).
