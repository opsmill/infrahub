# User Checks

> Part of: `dev/knowledge/backend/` | Related: [Selective Post-Merge Regeneration](selective-merge-regeneration.md), [Git Push Queue](git-push-queue.md), [Git Sync](git-sync.md), [Async Tasks](async-tasks.md)

How Infrahub decides which members of a check definition run, where it stores the last result of
each member, and what it deletes. User checks run in four places: a proposed change, an import on
the default branch, a merge into the default branch, and a run through the `CoreCheckDefinitionRun`
mutation. Every one of them executes a member through `git-repository-run-user-check`
(`git/tasks.py::run_user_check`).

## Check instances

`CoreCheckInstance` stores the last run of one check definition for one member, on one branch:
conclusion, severity, message and `last_run_at`. The relationship `definition` is required and
`object` is optional. A global check, which has no target group, has one instance with no `object`.

- The kind is `BranchSupportType.LOCAL`, like `CoreArtifact`. A merge never copies the instances of a
  branch to the default branch and never reports a conflict on them; the default branch gets its own
  from the post-merge runs. A branch sees the instances that the default branch had at its branch
  point, so an instance created on the default branch later is visible on the branch only after a
  rebase.
- `CoreStandardCheck.check_instance_id` links a proposed change result to its instance. It is a Text
  attribute, not a relationship, because the result is `AGNOSTIC` and a relationship to a `LOCAL` node
  would be `LOCAL` too. `run_user_check` finds the earlier result by `check_instance_id` only. Before
  the checks of a proposed change run, Infrahub deletes each result without a `check_instance_id`.
- The check's query registers the instance as a subscriber of the query group:
  `execute_python_check` (`git/integrator.py`) sets `InfrahubCheck.check_instance` to the instance ID,
  and the SDK's `collect_data` sends `update_group` and `subscribers`. The flag is set after the check
  is built, never as a constructor argument, because a user check can override
  `__init__` with a fixed parameter list. A check that overrides `collect_data` registers nothing
  unless it passes both itself.
- On a targeted check, an instance that belongs to no group counts as missing in every selection
  (`MemberRunReason.NO_SUBSCRIPTION`), the same as a member without an instance
  (`NO_CHECK_INSTANCE`): nothing records what its last run read. A global check tests only whether
  its instance exists, because its selection does not read subscriptions. The test reads
  `subscriber_of_groups`, so it covers any group, which is enough because only query groups subscribe
  check instances.
- `run_user_check` writes the outcome on the instance on `model.branch_name`. When the instance no
  longer exists, it logs a warning and writes nothing on it, but still writes the result in a
  proposed change and returns the conclusion of the check.
- When the check cannot run (the repository or the commit cannot be loaded, the file is missing or
  outside the repository, or the task times out), `run_user_check` writes the conclusion `failure`,
  the severity `critical` and the error on the instance and on the result, then raises the error, so
  the stored outcome of an earlier run does not stay in place. An error raised by the check's own
  code arrives as `CheckError` and is stored the same way, but the flow returns `failure`.

`checks/instances.py::CheckInstanceStore` is the only component that creates or deletes instances.
`load` reads every instance of the given definitions in one request, without a lock. `write` runs
under the lock of the definition (see [Locks](#locks)), loads the instances again, creates the
missing ones in one batch, and deletes only when the caller passes `current_member_ids`, which only a
run over every member through `request-check-definition-run` does. It then deletes:

- the instance of a member that left the target group;
- an instance that no longer matches the shape of the definition: one with an `object` on a global
  check, one without an `object` on a targeted check;
- the extra instances of a member that has more than one.

The schema has no uniqueness constraint on (definition, member), so the lock keeps one instance per
member. A rebase can still leave two, one created on each branch. The store always uses the most
recently updated one, the lowest ID breaking a tie (`keep_one_instance_per_member`), so every run
agrees on which one it updates.

## The selection in a proposed change

`proposed-changed-user-checks` (`request_proposed_change_user_checks`) runs once per pipeline run,
and `user-check-definition-validation` (`validate_user_check_definition`) once per check definition.
The selection logic lives in `proposed_change/user_checks.py`; the flows only build the components.

The pipeline flow (`UserCheckPipeline`):

1. Loads every check definition on the source branch, the members of every target group, the check
   instances of every definition, and the members that the branch adds to a target group, which it
   finds by comparing the groups whose `members` the diff changes with the destination branch.
2. Selects each definition (`UserCheckPipelineSelector`). A definition with a query is selected when
   `DefinitionChangeSelector` selects it (query, definition node, a file of its closure, or a kind
   its query reads), or when `definition_state_triggers` returns a trigger: no fingerprint, members
   without a check instance, members whose instance has no subscription, or members added to the
   target group. A definition without a query is always selected (`NO_QUERY`).
3. Submits one `RequestUserCheckDefinitionCheck` per selected definition, and one
   `RequestUserCheckValidatorDeletion` per validator of a definition that is not selected or that no
   longer exists on the branch, and logs one line per definition that does not run.

The definition flow (`UserCheckDefinitionValidation`) plans the members with
`UserCheckMemberPlanner`:

| Definition | Members that run | Member reason |
|---|---|---|
| No query | every member | `EVERY_MEMBER`, detail "the check definition has no query" |
| No fingerprint | every member | `EVERY_MEMBER`, detail "the check definition has no fingerprint" |
| Global check | the one instance, when selected or without an instance | `NO_CHECK_INSTANCE`, `EVERY_MEMBER` or `IMPACTED` |
| Otherwise | `MemberSelector` decides | `NO_CHECK_INSTANCE`, `NO_SUBSCRIPTION`, `EVERY_MEMBER`, `IMPACTED`, `NOT_IMPACTED` |

In the rows "No query" and "No fingerprint", a member without an instance reports
`NO_CHECK_INSTANCE`, and a member whose instance has no subscription reports `NO_SUBSCRIPTION`. A
global check reports only `NO_CHECK_INSTANCE`, in those rows and in the row "Global check".
`MemberSelector` marks a member that the branch added to the target group as
`IMPACTED` in every run. Without that, the second run would find its new instance, count it as not
impacted, and delete its failed result.

When no member runs, the flow deletes the validator and its results. Otherwise it starts the
validator, writes the instances of the running members (no deletion), deletes the results it does not keep, runs
the members and waits for them (`core/validators/checks_runner.py::run_checks_until_drained`). When a
step after the start raises (anything but a cancellation), the flow completes the validator with the
conclusion `failure`, logs the error and raises it again, so the validator never stays queued.

A member without an instance runs in a proposed change whatever the branch changes. The run creates
the instance on the source branch and the check's query subscribes it, so the next run of the same
proposed change can leave the member out. Artifact definitions do not run a definition for a member
without an artifact; check definitions do.

## Cleanup rules

- A validator is deleted when its definition is not selected, when its definition no longer exists
  on the branch, or when the definition is selected and no member runs. The deletion cascades to its
  results. A validator that is already gone is logged, not an error, because deleting a definition
  cascades to its validators.
- In a definition that runs, `select_result_deletions` keeps one result per running instance and
  deletes every other result: of a member not selected, of a member that left the target group, a
  second result for the same instance, and a result without `check_instance_id`. A selected member
  whose node cannot be loaded, because it was deleted after the target group was read, does not run,
  so its result is deleted too. A member run finds
  its result by `check_instance_id` only (`git/graphql_queries.py::StoredUserCheckQuery`), so two
  members with the same display label never update the same result.
- A proposed change never deletes a check instance. Only a run over every member through
  `request-check-definition-run` does.
- A target group that does not exist on the branch is not a group without members: the definition
  flow and `request-check-definition-run` raise `TargetGroupNotFoundError`
  (`CheckMemberLoader.load_target_group_members`) and delete no instance, validator or result.
- When the definition flow cannot select the members, for example because the target group is
  missing or an API call fails, it completes the validator as failed, creating it when there is
  none, and re-raises (`UserCheckDefinitionValidation.validate`). An earlier success therefore never
  lets the proposed change merge without the checks having run.

Each deletion is logged with its reason in the task that made it.

## Scoped runs in a proposed change

`CoreProposedChangeRunCheck` with `check_type: USER` accepts the three scope inputs of the artifact
retry. `proposed_change/check_scope.py` validates them for the mutation and for
`run_proposed_change_pipeline`, so the rules live in one place, and builds the `UserCheckScope` that
travels in `RequestProposedChangeRepositoryChecks.user_check_scope`, `RequestProposedChangeUserChecks.scope`
and `RequestUserCheckDefinitionCheck.scope`. A scoped user run takes the same route as a full run
(Git conflict check, diff, diff summary), so a repository with merge conflicts still stops it. Only
a retry of failed artifacts takes the shorter `RETRY_ARTIFACTS` route (`pipeline.is_artifact_retry`).

| Input | Members that run | Member reason |
|---|---|---|
| `validator_id` | the members the branch selects, as in a full run (`UserCheckRunPlanner.plan_selected`) | the reason of the selection |
| `validator_id` and `check_ids` | the members of those results, selected or not (`plan_requested`) | `REQUESTED` |
| `retry_failed_only` | the members of the results whose conclusion is `failure` or `unknown` (`plan_failed`) | `REQUESTED` |
| `retry_failed_only` and `check_ids` | the members of the unresolved results among those (`plan_requested`) | `REQUESTED` |

- `UserCheckPipeline._plan_scoped` picks the definitions: the one of `validator_id`, or without it the
  definition of every completed user validator of the proposed change that has an unresolved result, found in
  one read of `CoreStandardCheck` filtered by conclusion (a validator that still runs is logged and left out).
  It does not use the branch changes, deletes no validator and submits one `RequestUserCheckDefinitionCheck`
  with the scope for each definition.
- `UserCheckDefinitionValidation._validate_scoped` runs under the same `user-check-validation` lock as
  a full run. It refuses the run, before it changes anything, when the proposed change is not open, the
  validator is missing, is not the one in the scope, has not completed, or when no member can run
  (`ValidationError`). The pipeline task
  has already returned by then, so a client sees the refusal in the task log only.
- A result belongs to its member through `check_instance_id` and the check instance's `object`
  (`UserCheckRunPlanner` reads the instances loaded for the definition), never through its name.
- A scoped run deletes nothing: no result, check instance or validator. A failed result
  that the run does not run, for example one of a member that left the target group, stays and keeps the
  validator failed until a full run removes it.
- Before a scoped run starts its checks, `UserValidatorStore.mark_pending` stores an unknown result for
  each member that runs, updating the result it has or creating one. `run_user_check` writes the result
  after the run, so a member whose run never starts would otherwise keep an earlier success and no retry
  of failed results would find it. A full run does not write it, because every save of a result is an event.
- `run_checks_until_drained(keeps_failure=True)` sets the validator conclusion to `failure` before the
  checks start, so the validator completes as failed whatever the checks of the run report. The
  artifact flow passes the same argument. `UserCheckRunPlanner.keeps_failure` decides it after the member
  checks are built, from the check instances that really run, because a planned member whose node was
  deleted since the group was read does not run. It is true when an unresolved result, including one with no
  check instance, belongs to a check instance that does not run. It is also true when the validator failed
  with no unresolved result, as when a member check raised, and the run covers only some members: only a run
  of the validator, which covers every member a full run would run, can end that failure.

A run of a check definition is not tagged with its members. Prefect 3.9.8 accepted 200,000 tags on one flow
run in a test, and updating and filtering by tag stayed fast, but a state-change event carries at most
`PREFECT_SERVER_EVENTS_MAXIMUM_RELATED_RESOURCES` related resources (100 by default, 500 in the Infrahub image) and
leaves tags out first, the task list turns every `node/` tag into a related node of the task, and a target
group has no upper size. Each member run is already tagged with its check instance (`run_user_check`).

## Locks

| Namespace | Name | Taken by |
|---|---|---|
| `user-check-validation` | `<proposed change id>:<check definition id>` | `validate_user_check_definition`, for runs and validator deletions |
| `check-instance` | `<branch>:<check definition id>` | `CheckInstanceStore.write` |

Take `user-check-validation` before `check-instance`, never the other way round:
`validate_user_check_definition` holds the first and calls the store inside it, and
`request-check-definition-run` takes only the second, so the two cannot deadlock. Branch names cannot
contain `:`, so the names are unambiguous.

On cancellation, `run_checks_until_drained` keeps the validation lock while it waits for the member
runs, up to `CHECK_RUN_DRAIN_TIMEOUT_SECONDS`, then cancels the tasks that wait for them and waits up
to `CHECK_RUN_STOP_TIMEOUT_SECONDS` more. It raises after that whether or not the runs stopped.
Cancelling a waiting task does not cancel a member flow run that a worker has already started, so a
run that outlasts both waits can still write its result after the lock is released.

## Runs outside a proposed change

`request-check-definition-run` (`checks/tasks.py::request_check_definition_run`, `CheckDefinitionRunner`)
runs one definition on one branch for every member, or for `target_members`. It writes the instances through the store, and runs each member with no validator,
so it creates no proposed change result. A member named in `target_members` runs as `REQUESTED`, the
others as `EVERY_MEMBER`; a named node that is not a member is ignored with a log line. A member run
that raises makes the flow raise `CheckDefinitionRunError` after every member finished. The flow does
not read the query of the definition, so a definition without one runs when a caller requests it.

`trigger-check-definition-run` (`run_check_definitions`, `CheckDefinitionRunPlanner`) submits one
run over every member for each definition with a query whose repository the include and exclude
lists allow, and logs one line per definition without a query.

The callers:

- **Import on the default branch.** `InfrahubRepository.run_imported_check_definitions` submits a run
  over every member for each definition that the import created, or whose definition, dependency
  files or fingerprint changed, or that got its first fingerprint. An import on another branch starts
  no run. A definition without `watch` folds the commit ID into its fingerprint, so each import of a
  new commit runs every member of it.
  Each run carries the imported commit (`RequestCheckDefinitionRun.commit`), because a sync records
  the new commit on the repository only after the import returns, and a run that read the commit
  from the repository could run the previous one.
  When the import fails after it saved a changed definition, in the check definition step or in a
  later step such as the artifact definitions, the runs of the definitions already saved are still
  submitted before the import error is raised. Their new fingerprints are already saved, so an
  import of the same or a later commit would not run them again.
  A failure to submit the runs is logged and changes nothing else: it does not replace the import
  error of a failed import, and a successful import still completes and sends its commit event.
- **Merge into the default branch.** `CheckSelector` selects the definitions and members, as described
  in [Selective Post-Merge Regeneration](selective-merge-regeneration.md). A fallback to a full
  regeneration submits `trigger-check-definition-run`, and the barrier holds the runs of a
  repository whose merges wait for their push.
- **The `CoreCheckDefinitionRun` mutation** (`graphql/mutations/check_definition.py`). It checks, in
  this order: the create and update permissions on `CoreCheckInstance` for the branch (before reading
  the definition, so the error does not reveal which definitions exist), then resolves `id` as an ID or a name. `nodes` is ignored for a global check. The run uses the
  default workflow priority. A run on the default branch also needs `edit_default_branch`, which the
  GraphQL checker chain requires for every mutation there.

## Definitions without a fingerprint or a query

The import writes `fingerprint`, `dependencies` and `dependencies_complete` on the branch it imports.
A check definition gets no fingerprint when it was created through the API, or before the first
import after the upgrade.

- A definition with a query and without a fingerprint runs every member in every proposed change and
  after every merge (`DEFINITION_MISSING_FINGERPRINT`). It does not force the other definitions of its
  repository, and an artifact or generator definition without a fingerprint does not force it.
- A definition without a query can only come from the API, because the import always sets the query.
  It still runs, because a check reads its query from the Python class. A proposed change runs every
  member of it. After a merge and after an import it runs nothing, and the task log records one line
  for it: it never gets a fingerprint, so a run on the default branch would not reduce what a proposed
  change runs.

## After the upgrade

`infrahub upgrade` writes the new core schema on the default branch only, and no code handles a branch
that is not rebased. Until it is rebased, a branch keeps the schema of its branch point, without
`CoreCheckInstance` and the new check definition attributes, so its user checks and its imports fail.
The first proposed change run after the upgrade deletes the results stored before the upgrade, which
have no `check_instance_id`, so a member that it does not select has no result until a later run
selects it. On a branch rebased after the first import on the default branch, that run selects
members as usual, because the branch has the check instances of the default branch.

A branch rebased before the first import on the default branch after the upgrade sees no
fingerprints and no check instances from the default branch, so its proposed changes run every member
of each definition until it is rebased again, unless an import on the branch writes the fingerprints.

## Key Files

| File | What |
|---|---|
| `checks/instances.py` | `CheckInstanceStore`, `keep_one_instance_per_member` |
| `checks/runner.py`, `planner.py`, `tasks.py` | `request-check-definition-run` and `trigger-check-definition-run` |
| `checks/repository.py` | The repository and commit a check runs from; raises when the repository has no commit |
| `checks/members.py` | `CheckMemberLoader`: target group members, member nodes for the parameters |
| `proposed_change/user_checks.py` | Selection, member planning, result deletion, validator store, the scoped run |
| `proposed_change/user_check_retry.py` | `UserCheckRunPlanner`: the members of a scoped run and whether it keeps the validator failed |
| `proposed_change/check_scope.py` | The scope inputs of the run mutation, shared by the mutation and the pipeline flow |
| `proposed_change/tasks.py` | `request_proposed_change_user_checks`, `validate_user_check_definition` |
| `core/regeneration/member_selection.py`, `members.py` | `MemberSelector`, `member_run_reason` |
| `core/regeneration/definitions.py` | `GATHER_CHECK_DEFINITIONS`, `parse_check_definitions` |
| `core/merge/selective_regen/definition_selector/check_selector.py` | `CheckSelector` |
| `git/integrator.py` | Check fingerprints at import, `run_imported_check_definitions` |
| `git/tasks.py` | `run_user_check` |
| `graphql/mutations/check_definition.py` | `CoreCheckDefinitionRun` |
