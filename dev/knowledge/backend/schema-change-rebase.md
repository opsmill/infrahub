# Schema Changes at Rebase

> Part of: `dev/knowledge/backend/` | Related: [schema-change-merge.md](schema-change-merge.md), [schema-changes.md](schema-changes.md), [branch-status.md](branch-status.md), [merge-schema-checks.md](merge-schema-checks.md), [diff-conflicts.md](diff-conflicts.md)

A rebase applies the stored schema changes of the default branch and of the branch as ordered steps,
with the planner, the gate, the step applier and the rollback handler of a merge. Every step writes
to the branch, so the default branch does not change. For a branch that was open at the upgrade, the
rebase first builds the schema changes that are not stored ([The rebase of a branch that was open at
the upgrade](#the-rebase-of-a-branch-that-was-open-at-the-upgrade)). Read [Schema Changes at
Merge](schema-change-merge.md) first: this document states only what a rebase does differently.

`core/rebase/factory.py` gives the shared classes the collaborators of a rebase, which are in
`core/rebase/`. When a rebase needs a behavior of its own, add an implementation of the protocol
that the shared class takes, and pass it in this factory.

## The order of a rebase

`core/rebase/orchestrator.py::RebaseOrchestrator.rebase` runs:

1. It refuses a branch whose staged schema change has an apply that runs or that stopped, and a
   branch whose rebase runs. It then takes the rebase lock of the branch, and ends the earlier
   rebase of the branch when that one stopped ([Branch
   Status](branch-status.md#what-ends-a-stopped-rebase)).
2. It deletes the application of the earlier rebase of the branch, whatever its status.
3. It sets `NEED_REBASE` and `rebase_started_at`, and updates the diff of the branch. It then takes
   the full `diff-update` lock of the branch, which it holds until it ends, and reads the diff again
   under that lock. The end time of that diff is the rebase time: a change that either branch
   receives later is left out of the rebase.
4. `MergeSchemaGate.check` makes the plan at the rebase time, runs [the checks before the first
   write](#the-checks-before-the-first-write), and creates the application of the rebase.
5. Under the global graph lock, it moves the branch: `BranchGraphRebaser.move` sets the start time
   of the edges of the branch to the rebase time in batches and keeps the earlier start time in
   `rebase_previous_from`, and `BranchedFromMover.move` saves the new `branched_from`, writes the
   lists of owners and sources that the branch keeps, and closes branch-agnostic fields, in one
   transaction.
6. `ReplacedKindDeleter.delete` deletes the stored definition that the branch has of each kind that
   both branches added ([Kinds that both branches added](#kinds-that-both-branches-added)).
7. `MergeSchemaStepApplier.apply` runs [the steps](#the-steps), [the final check](#the-final-check)
   and [the completion](#the-two-closing-transactions). It does nothing for a plan with no steps.
8. `BranchGraphRebaser` deletes the edges of the branch that ended at or before the rebase time,
   then removes `rebase_previous_from`. The branch then gets its status, and the rebase releases the
   lock.

The conflict gate, the scope of the steps and the owner lists read the stored diff again after the
checks. The `diff-update` lock keeps that diff in place, because a recalculation of the diff deletes
it before it saves another one. The queries of the diff page take the same lock, so they wait until
the rebase of the branch ends.

An error or a cancellation before the graph lock is held closes a `running` application as
`rolled_back`, then sets the status of the branch back. An error or a cancellation after that ends
the rebase ([When a rebase fails](#when-a-rebase-fails-or-stops)).

The work that follows a rebase runs in `core/branch/tasks.py`, only when `rebase` returns: the
reconciliation of IP addresses and prefixes, the graph migrations of the branch, the update of the
diffs, the events, the recomputes and the profile refreshes. The events name a renamed attribute as
the rebased branch does (`RebaseResult.attributes_renamed_by_branch` and
`attributes_renamed_by_default_branch`).

## The checks before the first write

The gate runs the checks of a merge ([The checks before the first
write](schema-change-merge.md#the-checks-before-the-first-write)), with these differences:

- **Value of a renamed attribute or relationship.** The detector refuses only a rename by the
  default branch (`refused_rename_sides`). When the branch renamed the field, the diff holds the
  conflict and the conflict gate decides.
- **Nodes of a renamed kind.** When the default branch renamed the kind, any change of the branch
  that writes an edge of the node vertex counts (`EVERY_NODE_CHANGE`): a deletion, an added or
  removed attribute, a changed peer, owner or source. The rename moves the node to a new vertex, and
  a rebase leaves the edges of the branch on the old one, while a merge writes most of them again. A
  new value of an attribute does not count.
- **Conflicts.** `RebaseConflictGate` accepts a conflict only when the user selected the branch
  ([Diff Conflict Resolvability](diff-conflicts.md)). `ConflictDecider` refuses a conflict on a
  schema property that has no selection before that gate runs.
- **Staged schema change.** `NoStagedSchemaChangeReader` returns none, because a staged schema
  change does not refuse a rebase.
- **Validations.** The steps that apply the schema changes of the branch are validated on every node
  in the merge view, then the constraints of the data diff in the branch view ([Schema Checks at
  Merge and Rebase](merge-schema-checks.md#which-constraints-a-rebase-runs)).
- **Records of the validations.** `RebaseValidationRecorder` stores the validations of each step
  under that step, and the validations of the data under the application, on acceptance and on
  refusal. When it cannot store them for a refused rebase, the refusal says so. A rebase does not
  write the pre-merge result of the branch.

`_rebase_branch` raises each refusal as `RebaseRefusedError`. A validation that raises an error
gives a `ValidationError`, which `infrahub upgrade` prints as `FAILED` before it rebases the next
branch. `core/rebase/refusals.py` holds the texts that only a rebase uses.

## The rebase of a branch that was open at the upgrade

A version of Infrahub whose graph version is lower than `SCHEMA_CHANGE_RECORDS_GRAPH_VERSION` stored
no schema change. The upgrade marks each open branch `NEED_UPGRADE_REBASE`, and a user can still load
a schema on the branch before its rebase. Such a load is stored, and the earlier schema changes of
the branch are not.

`core/rebase/upgrade_schema_changes.py::UpgradeSchemaChangesReader` gives the planner the schema
changes of both branches. When the graph version of the rebased branch is lower, or not set, it builds
the ones that are not stored, each from the difference between two stored schemas
(`SchemaDifferenceOperationBuilder`):

| Branch whose schema changes are built | Start of the difference | End of the difference |
| --- | --- | --- |
| Default branch | Its schema at `branched_from` | Its schema one microsecond before its first stored schema change after `branched_from`, or at the rebase time when it has none |
| Rebased branch | The schema of the default branch at `branched_from` | Its schema one microsecond before its first stored schema change, or at the rebase time when it has none |

- A difference gives at most two schema changes. The first holds the renames, with the removal of
  each attribute or relationship whose name another attribute or relationship of its kind takes,
  whether the kind defines that one or inherits it. The second holds every other operation. Two
  equal schemas give none.
- The first one states no path property of a kind (`SCHEMA_PATH_PROPERTIES`). Applying a rename or a
  removal rewrites the path properties that a schema change does not state, as in a schema load.
- A built schema change states no ID for an attribute or a relationship that the kind inherited in
  the start schema. A stored schema holds no ID for an inherited one, so a stated ID becomes an
  operation on the property `id`, and the schema save of a later merge fails on it.
- A built schema change has the source `upgrade`, no version, and the time of the end of the
  difference as `applied_at`. The built ones come before the stored ones of the same branch, so the
  steps are: built and stored of the default branch, then built and stored of the rebased branch. The
  planner keeps the order of the lists that it receives and does not sort by version.
- The schema change of the core schema update is a stored one of the default branch. A built one can
  hold an earlier core schema update, so the planner accepts a changed property that has no migration
  for both sources (`SOURCES_ACCEPTING_PROPERTIES_WITHOUT_MIGRATION`).
- A schema change that the branch stored after the upgrade is a step of its own. It keeps its ID, and
  the completion rewrites it as in any rebase.
- Nothing is built for the rebased branch when its first stored schema change was applied at or before
  `branched_from`. An earlier rebase then stored every schema change of the branch: it stopped after
  its completion, and its ender finished it without a change of the graph version.

✅ Build only what is not stored, and keep the stored schema changes as steps.

❌ Do not replace the stored schema changes with the whole difference between the two branches. When
the branch added an attribute before the upgrade and removed it after, that difference is empty, so
the plan has no step, and the stored removal stays without its addition.

The application of the rebase owns the built schema changes until its completion gives the branch its
own ([Schema changes that an application
owns](schema-changes.md#schema-changes-that-an-application-owns)). The rest of the rebase, its
rollback and a later merge are those of any other branch.

The rebase is refused before any step is planned, with an application that has no step, when one of the
differences cannot be stated as operations, or when this version of Infrahub does not accept one of the
schemas that the differences start or end with. The branch stays `NEED_UPGRADE_REBASE`. The refusal names
the branch that made the changes. When the default branch made them, or when the schema that both
branches started from is not accepted, the refusal tells the user to make the changes of the rebased
branch again on a new branch. When the rebased branch made them:

| What the branch did before the upgrade | What the refusal tells the user to do |
| --- | --- |
| It renamed attributes of a kind so that one took the name that another one had, as in an exchange of two names. The attributes that the kind inherits count, because the rename on a generic also runs on the nodes of each kind that inherits it | Make the branch's changes again on a new branch, and make each change that reuses a name in a separate schema load (`REUSED_NAME_REBASE_ADVICE`) |
| It gave the name of a kind that it renamed or removed to another kind, by a rename or by an addition | The same, with the three loads that reuse the name of a removed kind (`REUSED_KIND_NAME_REBASE_ADVICE`, [Known limits](#known-limits)) |
| Any other difference that the builder refuses, or a schema that this version does not accept | Make the branch's changes again on a new branch (`CURRENT_SCHEMA_ADVICE`) |

A new branch solves the refusal for changes of the default branch too, because it starts with the
schema that holds them.

## The steps

The steps of the default branch run first (`default_on_branch`), then those of the branch
(`branch_on_default`), each at a timestamp of its own that is later than the rebase time. A step
with no operation is skipped.

| Direction | Nodes that its migrations change | What it writes to the stored schema |
| --- | --- | --- |
| `default_on_branch` | The nodes that the diff of the branch lists as changed | Nothing: once `branched_from` has moved, the branch reads the stored schema of the default branch |
| `branch_on_default` | The nodes created on the default branch or the global branch between the earlier `branched_from` and the rebase time | Only what differs from the plan |

- `RebaseScopeResolver` calculates both node sets from the earlier `branched_from`, because the move
  has replaced the stored one. For a `branch_on_default` step, a migration of branch-local or
  branch-agnostic data and the removal of a relationship run on every node, as in a merge.
- The rebased branch already holds the schema vertices that its own schema changes wrote.
  `SchemaDifferenceSaver` reads the stored schema of the branch without processing it
  (`StoredSchemaProcessing.NONE`), so that no derived value is stored. `StoredSchemaUpdater` then
  gives each kind, attribute, relationship and property that the step changes or leaves out its
  value in the schema after the last step (`PlannedStep.last_schema`). The saver writes the
  difference, and writes no schema when there is none. The kinds, attributes and relationships keep
  their IDs.
- `RebaseStepMigrator` puts the planned schema of the step in the registry before the migrations
  run, because some migrations read the schema of the branch there.
- The migrations run in the process of the rebase (`MigrationExecutor.DIRECT`), and each one is
  recorded under its step.
- A schema save on a branch stamps no vertex that exists already, so a rebase copies no metadata of
  the schema vertices (`NoSchemaVertexMetadataStore`).

## Kinds that both branches added

When both branches added a kind with the same values, the plan leaves out the addition of the
branch. After the move, the branch reads two stored definitions with one name. `ReplacedKindDeleter`
deletes the one of the branch at the rebase time, so the branch keeps the definition of the default
branch and receives its later changes. The ID of the kind on the branch changes. The nodes of the
branch stay.

A merge and a rebase compare the two definitions with the same rule, in `AdditionDecider`:

- Both definitions hold the values that the database stores. A field that processing leaves empty,
  such as `include_in_menu`, holds the default that the database stores for it.
- Attributes and relationships are compared by name, because the database returns them in no fixed
  order.
- The values of an attribute or a relationship are compared only when the side whose addition is
  decided defined it on the kind. The others come from a generic or from processing, and their
  values, such as `inherited`, depend on which loads added the generic and the node. No difference
  is missed, because the plan compares the additions of each side with the other side.

Different values refuse the rebase. So does an attribute or a relationship that both branches added
to a kind that existed before.

## The final check

`RebaseFinalCheck` reads the stored schema of the branch, validates that it is a correct schema,
loads it into the registry, and compares it with the final schema of the plan without the IDs. A
difference raises `MergeFinalCheckFailedError`, which names the kinds that differ, and the rebase is
rolled back.

When the two schemas are the same, it runs [the final check of a
merge](schema-change-merge.md#the-final-check), `MergeFinalCheck`, on the branch. This check validates
the difference between the schema of the default branch at the earlier `branched_from` and the schema of
the branch after the steps, on every node of the branch. The validations before the first write do not
find a node that breaks a constraint of an element that the default branch renamed ([Schema Checks at
Merge and Rebase](merge-schema-checks.md#which-constraints-a-rebase-runs)), and this check does. A
validation that did not pass raises `MergeFinalCheckFailedError`, the rebase is rolled back, and the
error advises to fix the nodes that fail.

## The two closing transactions

`RebaseCompletion.complete` runs the first one, under the global schema lock. It sets the
application to `applied`, and brings the schema changes of the branch in line with the steps ([What
a rebase writes](schema-changes.md#what-a-rebase-writes)). A transient error of the database runs
the whole transaction again.

`RebaseBranchStateStore.open` runs the second one, after the edges that ended are deleted and the
stored start times are removed. It clears `rebase_started_at`, sets the status, and saves the hash
of the schema that the final check loaded.

✅ Read a rebase as done once its application is `applied`. A failure or a stop after that finishes
the rebase.

❌ Do not revert a rebase whose application is `applied`: the stored schema changes already have the
names and versions that the rebase gave them.

A rebase whose plan has no steps has no application. It is done once `branched_from` has moved.

## When a rebase fails or stops

`StoppedRebaseEnder.end_under_graph_lock` ends a rebase that raised an error under the global graph
lock, and one whose worker stopped. It reads the latest application of the branch, and takes it as
the one of this rebase when its time is not before `rebase_started_at`:

| What the database holds | What the ender does |
| --- | --- |
| An application that is `applied` | Finishes the rebase: deletes the edges that ended, removes the stored start times, loads the stored schema, saves its hash and sets the status |
| An application with another status | Rolls the rebase back |
| No application, and `branched_from` has moved | Finishes the rebase with the schema hash that the branch holds |
| No application, and `branched_from` has not moved | Sets the start times of the edges and the status back |

The ender runs no step.

`MergeRollbackHandler` runs the rollback with `RebaseGraphReverter`, in this order:

1. The writes at the timestamps of the steps are reverted, on the branch and on the global branch.
2. The edges of the branch get their earlier start time back.
3. The writes at the rebase time are reverted.
4. The schema of the branch at its earlier `branched_from` is loaded into the registry.
5. The application is closed as `rolled_back`.
6. `branched_from` and the status are set back in one statement.

Keep this order. A step can create an edge that holds a copy of `rebase_previous_from`, so the
restore of the start times would change it if the steps were reverted later. Every edge that the
rebase moved starts at the rebase time until its start time is restored, so a revert at that time
would delete it.

A part that fails stops the rollback and leaves the branch `NEED_REBASE` with `rebase_started_at`.
The application is closed as `failed`, except when only part 6 fails: it then stays `rolled_back`. The merge watcher or the next rebase of the branch runs the
rollback again, and each part selects only what is left to revert.

The user reads one of these results of a rebase that raised under the graph lock:

- `RebaseRolledBackError`: the rebase was rolled back, or had not moved the branch. The text gives
  the reason only for a failed step, final check or write of the schema changes, because the text of
  any other error can hold a value of a node or a message of the database.
- `RebaseNotEndedError`: the end of the rebase failed too, and the branch accepts no write until a
  later end.
- `RebaseEndedByAnotherWorkerError`: another worker ended the rebase while this worker still ran it,
  so the branch no longer holds the start time of this rebase and its `branched_from` is not the
  rebase time. This worker ends nothing, because the branch can hold a later rebase.
- No error: the rebase was done, so the ender finished it and the work that follows a rebase runs. A
  cancelled rebase is ended in the same way, and the cancellation is raised again.

The steps set each planned schema in the registry of the worker. After a rollback, the ender loads
the stored schema. When the rebase could not be ended, or another worker ended it,
`RegistrySchemaKeeper` puts the schema and the schema hash from before the steps back, so the next
refresh of the branches loads the stored schema when its hash differs. The keeper drops its copy on
every exit, because the traceback of an error keeps the objects of the rebase in memory.

## The records of a rebase

`build_rebase_application_repository` builds the repository of a merge application with the scope of
a rebase (`ApplicationScope`). The application has the type `rebase`, the rebased branch in
`target_branch`, the default branch in `source_branch`, the rebase time in `at`, and the earlier
`branched_from`, which the rollback reads.

| Rebase | Application |
| --- | --- |
| Accepted, and the plan has steps | Created as `running`, then `applied`, `rolled_back` or `failed` |
| Refused by the gate | `refused`, with the text of the error, also when the plan has no steps |
| Accepted, and the plan has no steps | None |

The application also owns the schema changes that [the rebase of a branch open at the
upgrade](#the-rebase-of-a-branch-that-was-open-at-the-upgrade) built. After an applied rebase, it owns
only those of the default branch.

A branch that has schema changes of its own has steps at each rebase, also when the default branch
did not change its schema.

`InfrahubSchemaChangeRebaseApplication(branch)` returns the latest application of the rebases of a
branch, whatever its status and the branch of the request. A branch holds at most one, because each
rebase deletes the one of the rebase before it. Its `final_validations` are the validations of the
data that ran before the first write, then those of the final check, with positions that follow each
other. The records of a rebase leave out the error text of a checker
(`ApplicationScope.stores_validation_errors`).

After the completion, the step of a schema change that lost all its operations has no
`schema_change`. It keeps its `summary`, its `source_schema_change_id` and its
`left_out_operations`, with the positions that the operations had before the rebase.

## Known limits

- **A name that the default branch used again.** The default branch removes or renames an attribute,
  then adds another one with the same name. The migrations of the first schema change run on the
  nodes that the branch changed, which already read the later attribute, so these nodes lose its
  value. When the first schema change renamed the attribute, the renamed attribute of these nodes
  can hold the value of the later one. [A merge has the same
  limit](schema-change-merge.md#known-limits).
- **Nodes of a branch-agnostic or branch-local kind created on the branch.** They do not get an
  attribute that the default branch added to their kind, because the diff of the branch does not
  list them.
- **Kind created on the branch.** It does not get a property that a schema change of the default
  branch gives to every kind, such as one of the core schema update.
- **Rebase that another process finishes.** The work that follows a rebase does not run. The
  caller of the ender, which is the next rebase of the branch or the flow `branch-rebase-end-stopped`,
  logs a warning. Display labels, human-friendly IDs and computed attributes that depend on a change
  of the default branch can be out of date on the branch. Another rebase recomputes only what the
  changes of the branch affect, because it reads the changes of the default branch from the
  `branched_from` that the finished rebase set.
- **Worker that stops during the work that follows a rebase.** The branch is `OPEN` and holds no
  `rebase_started_at` by then, so no process finds that the work did not end, and nothing logs it.
  The same values can be out of date.
- **Name of a removed kind.** The planner refuses a branch that removes a kind and gives its name to
  another kind in a later load, by an addition or by a rename, also when both loads are stored. The
  applier keeps a removed kind in the planned schema with the state `absent`, and refuses an addition
  or a rename to a name that this schema holds. A merge refuses the same branch. When the default
  branch holds both changes, a rebase and a merge refuse each branch that was open before the removal.
  Three loads are accepted, in this order: rename the kind, remove it, then give its earlier name to
  the other kind. The refusal of a step does not state them.
- **Attribute that a Jinja2 template names, renamed before the upgrade.** A schema load accepts the
  rename only with the new template of the computed attribute or of `display_label` in the same
  load. The difference between the two schemas puts the rename in the first schema change and the
  template in the second, so the first one is not valid and the rebase is refused, although the
  same load is accepted when it is stored.
- **Kind renamed, then removed, before the upgrade.** The difference between the two schemas removes
  the kind under its first name. When the branch gives that name to another kind after the upgrade, its
  rebase is refused, although the same loads are accepted when all of them are stored.
- **Edge of another user on the global branch.** The rollback also reverts an edge that was written
  there at exactly the time of a step or of the rebase.
