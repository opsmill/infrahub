# Feature Specification: Replace the Schema Integrity check of a proposed change with the pre-merge schema checks

**Feature Branch**: `ifc-3714-pre-merge-checks`, based on `ifc-3621-stage-schemas-4-staged-view` at `bd2ff5462e`

**Created**: 2026-12-17

**Status**: Draft

**Input**: The idea brief `idea-brief.md` in this folder (copied from `/tmp/idea-brief-ifc-3693-3714.pXFoih.md`,
dated 2026-12-16). Its sources are:

- Jira task [IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714) (pre-merge schema checks);
- Jira task [IFC-3693](https://opsmill.atlassian.net/browse/IFC-3693) (Schema Integrity check). The owner updated
  both descriptions with the decisions of the brief on 2026-12-16;
- the branch `ifc-3621-stage-schemas-4-staged-view` at `bd2ff5462e`, which this feature builds on;
- the GraphQL contract with static results on the branch `ifc-3714-before-merge-static-result` at `5c81003379`;
- the design document
  [INFP-719 Make schema migrations visible](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633),
  sections M and N. These sections still describe as open the questions that the brief decides.

The base branch will get more small changes before it merges. This specification describes what it
holds at `bd2ff5462e`.

## The Schema Integrity check and the merge disagree

Since the IFC-3623 work, a merge replays the schema changes of a branch on the default branch and
runs their validations before any write. The Schema Integrity check of a proposed change runs
another calculation, and the two disagree. IFC-3693 lists three cases:

- a device created on main with no serial, on a branch that makes `serial` mandatory: the merge is
  refused, and the check passes;
- an attribute renamed on a generic: the check fails, and the merge is accepted;
- an attribute removed on main and relabelled on the branch: the merge is refused, and the check
  passes.

The check also stores its outcome as `CoreSchemaValidator` and `CoreSchemaCheck` nodes. Each run
saves new checks, deletes the old ones and saves the validator's attributes, so every run adds
versioned history (`backend/infrahub/core/diff/data_check_synchronizer.py` and the conflict
recorder it uses). A copy of the failing node IDs in a `CoreSchemaCheck` would not go through the
filter that hides nodes of kinds the viewer cannot view.

## The checks run the calculation of the merge

The pipeline of a proposed change stops running the Schema Integrity check. In its place it
requests the pre-merge result: the calculation that the merge runs, stored once per branch with no
history. A reviewer reads in it, for each schema change of the branch, what the merge would run and
which validations would fail. The merge runs the same validations again before any write. It
stores a result in place of the earlier one only when those validations refuse it (FR-009). An
upgrade deletes the nodes of the kinds `CoreSchemaValidator` and `CoreSchemaCheck`, which stay in
the schema as deprecated kinds for this release (FR-016).

Terms used in this specification:

- **Pre-merge result**: the `SchemaChangeImpact` of the type `before_merge` of a branch. It holds
  what a merge of the branch into the default branch would run, calculated without writing. The
  type exists since the IFC-3623 work; on the base branch no code stores one yet.
- **Data-diff constraints**: the constraints that `MergeConstraintValidator`
  (`backend/infrahub/core/merge/constraints.py`) checks on the nodes that the merge would write,
  such as a uniqueness constraint violated by two nodes created on each branch. They belong to no
  schema change.
- **Merge application**: the record of one merge of a branch, with its steps and the
  `final_validations` that the merge runs after the last step. It exists on the base branch.
- **Static contract**: the GraphQL types, query and mutation on `ifc-3714-before-merge-static-result`
  that return example results, so that the front-end team can build its views (IFC-3745) before
  this feature lands.

This work is backend only. The views of the Checks tab are IFC-3745.

## Clarifications

### Session 2026-12-17

- Q: When a new pre-merge calculation starts, is the earlier result of the branch deleted at the
  start, or kept until the new calculation ends as `DONE`? → A: Deleted at the start, as the staged
  calculation does. While the calculation runs, the query returns only the running record with its
  `stage`; after a calculation that ends as `FAILED`, it returns only the failed record with its
  error.
- Q: Does the pre-merge result list the data conflicts that would refuse the merge? → A: No. The
  result lists the schema changes, the refusals of the merge as a whole and the data-diff
  constraints. The Data check of the proposed change remains the place to read the conflicts on
  data. A passing result does not cover them, and SC-001 excludes the merges refused for one.
- Q: What is the name of the field of the pre-merge result that returns the validations of the
  data-diff constraints? → A: `data_validations`.
- Q: After the worker of a pre-merge calculation stops, when can a new request start a calculation
  for the branch, and what does the reviewer read until then? → A: The calculation holds a lock on
  the branch in the cache, with a time to live of 60 seconds, and renews it while it runs. A request
  after the lock expires starts a new calculation. The query reads the lock: a `RUNNING` record
  whose branch holds no lock reads as `FAILED`, with an error that the calculation stopped. The
  time to live does not limit how long a calculation runs, so a validation that runs for a long
  time, such as a uniqueness validation over many nodes, keeps the lock.
- Q: What does the reviewer read between the request for a calculation and the moment a worker
  starts it, when no lock is held yet? → A: The request writes the first stage, "Waiting for a
  worker to start the calculation", and the status is `RUNNING`. A calculation that waits counts as
  running until the time of the setting `main.merge_failure_grace_period_seconds` (default 180
  seconds) has passed since the request; after that it reads `FAILED`, with an error that no worker
  started the calculation within that time, and a request starts a new one. A worker that starts
  the calculation after that time calculates nothing and ends the record as `FAILED` with the same
  error, so the status does not go back to `RUNNING`. A calculation that a worker started counts as
  running only while its lock is held. No status is added.
- Q: How long does a calculation that the checks start hold the diff lock of the branch? → A: While
  it updates the diff and reads from it, and no longer. It releases the lock before its validations
  and its migration counts, so a merge of the branch waits a few seconds at most for it. The result
  describes the diff at the time of the reads.
- Q: Does the pipeline send the mutation `SchemaChangeBeforeMergeResultCalculate`, or call the code
  behind it? → A: It calls the component behind the mutation in its own process, as it submits its
  other checks. The mutation stays for a client that requests a calculation.
- Q: Does the pre-merge result list the schema changes that the default branch made after
  `branched_from`, and does it count the nodes that each migration would change? → A: Yes to both.
  The result lists the steps of both directions in the order the merge applies them, and each
  planned migration holds the number of nodes that the merge would migrate, counted on the nodes
  that the merge runs the migration on. A migration whose count cannot be known is listed without a
  count, with its reason (FR-020).

### Session 2026-12-19

- Q: Does the calculation stop at the first refusal, as the merge did before this feature, or go
  on? → A: The calculation that the checks request goes on and lists every problem that one run
  can find. The merge stops at its first refusal and runs only the checks that its decision needs
  (FR-021).
- Q: When several refusals are known at the moment the merge refuses, which does the merge
  report? → A: Every refusal that it has already read. A refused step no longer hides a change on
  a renamed field or kind (FR-021).
- Q: When does the merge store a pre-merge result? → A: Only when it can store a complete one. A
  merge that its validations refuse also counts its migrations, then stores the result. An
  accepted merge and a merge refused before its validations store none, and the earlier result
  stays. When the count or the write fails, the merge stores nothing, keeps its refusal and states
  that the details could not be saved (FR-009).
- Q: When a merge is requested for a branch while a pre-merge calculation runs for that branch,
  what does the merge do? → A: The merge proceeds. It does not wait for the calculation and is not
  refused because of it. When the merge stores a result, it replaces the record, and the earlier
  calculation stops when it finds that its record is gone, and writes nothing (FR-009).
- Q: Where does a reviewer read the refusal of a merge that stored no pre-merge result? → A: In the
  merge application, which the merge closes as `REFUSED` with the text of the refusal. A merge
  refused for a conflict on data or for a violated data-diff constraint records one too, with no
  step when the branch has no schema change (FR-014).
- Q: Are the kinds `CoreSchemaValidator` and `CoreSchemaCheck` removed in this release? → A: No.
  The upgrade deletes their nodes and nothing creates new ones. The kinds stay in the schema,
  described as deprecated, so that modules generated with `infrahubctl protocols` keep importing
  (FR-016).

## User Scenarios & Testing *(mandatory)*

The three user stories are released together. Their order sets the priority for testing.

### User Story 1 - Know whether a proposed change can merge, and why not (Priority: P1)

A reviewer opens a proposed change and reads its checks. For each schema change of the source
branch, in the order the merge would apply them, they view its operations, its migrations with the
number of nodes each would change, and each
validation as "Passes" or "Would fail", with the failing nodes they are allowed to view. They view
the same for each schema change that the default branch made after the branch was created, which
the merge applies to the nodes of the branch and which has no validation (FR-020). They also
view the refusals of the merge as a whole and the violations of the data-diff constraints. The
conflicts on data stay in the Data check (FR-018). They fix
the data, run the checks again, and merge.

**Why this priority**: the reviewer decides from the checks whether to merge. Today the checks and
the merge disagree, so a passing check does not mean the merge is accepted.

**Independent Test**: on a branch with a schema change and data that fails it, run the pipeline,
read the pre-merge result, then merge, and compare the two outcomes.

**Acceptance Scenarios**:

1. **Given** a branch that makes `serial` mandatory on `DcimDevice`, and a device created on main
   after the branch's `branched_from` with no serial, **When** the pipeline of the proposed change
   runs, **Then** the pre-merge result lists the validation of `serial` as "Would fail", with a
   total of 1 and the ID of the device. **When** the reviewer merges, **Then** the merge is refused
   before any write, with the same validation.
2. **Given** a branch with no schema change, where both main and the branch create a device named
   `edge-01` and `name` is unique, **When** the pipeline runs, **Then** the pre-merge result lists
   the violated data-diff constraint and reads refused. **When** the reviewer merges, **Then** the
   merge is refused the same way.
3. **Given** a reviewer who has no `view` permission on `DcimDevice`, **When** they read the result
   of scenario 1, **Then** they view the total of 1 and a hidden count of 1, and no device ID.
4. **Given** a pre-merge result that passes, with `name` unique on `DcimDevice`, **When** someone
   creates on the branch a device with the same name as a device on main, and the reviewer merges
   without running the checks again, **Then** the merge runs its validations again, is refused
   before any write, and stores the result with the violated constraint.
5. **Given** a branch with a schema change staged (IFC-3621), **When** the pipeline runs, **Then**
   the pre-merge result lists the refusal of the merge as a whole that names the staged change.
6. **Given** a branch with a closed proposed change and an open one, **When** the pipeline of the
   open one runs, **Then** the query on the branch returns one pre-merge result, which belongs to
   the branch and to neither proposed change. A branch has at most one open proposed change: the
   creation of a second one is refused (`backend/infrahub/graphql/mutations/proposed_change.py`).

---

### User Story 2 - Find out why a merge rolled back (Priority: P2)

A merge can pass the pre-merge validations and still fail at the final check that it runs after
the last schema change, and then roll back. The reviewer reads what the merge found, next to what
the pre-merge result predicted.

**Why this priority**: the pre-merge result predicts each step from the data before the merge. A
validation can depend on an earlier schema change of the same branch, so the prediction can pass
while the merge fails. The reviewer needs the cause without reading the task log.

**Independent Test**: build a branch whose merge fails at the final check, merge it, and read the
merge application from the pre-merge result.

**Acceptance Scenarios**:

1. **Given** a branch that adds `asset_tag` with a default value and then makes it unique, and two
   devices created on main after `branched_from`, **When** the merge fails at its final check and
   rolls back, **Then** the reviewer reads the passing pre-merge result and, through its
   `merge_application`, the failing `final_validations` of the latest merge application.

---

### User Story 3 - Know when the result is out of date (Priority: P3)

The reviewer knows when the pre-merge result no longer describes the branch, and what a running
calculation is doing.

**Why this priority**: a result that is out of date can tell the reviewer that a merge would pass when it would
not, or the reverse. The merge always runs its validations again, so an out-of-date result never
changes what is merged; it only misleads the reviewer.

**Independent Test**: calculate a result, cause each of the events of FR-011 in turn, and read
`out_of_date`; read `stage` while a calculation runs.

**Acceptance Scenarios**:

1. **Given** a result refused because a conflict on a schema vertex has no selected branch,
   **When** the reviewer selects a branch for that conflict, **Then** the result reads
   `out_of_date: true` until the checks run again.
2. **Given** a calculation that runs, **When** the reviewer reads the result, **Then** they read its
   `stage`, for example "Updating the diff of the branch".
3. **Given** a branch that existed before the upgrade, **When** the reviewer reads its pre-merge
   result after the upgrade and before any check runs, **Then** the result is null ("not
   calculated").

---

### Edge Cases

- A merge fails at its final check: the stored pre-merge result stays "passes", and the merge
  application shows the failure (User Story 2). The reviewer reads it with the query
  `InfrahubSchemaChangeBeforeMergeResult`, in `merge_application`: its `status` and `error`, and in
  `final_validations` each validation with its `result`, its `error` and its `failing_nodes`
  (FR-014).
- The selected branch of a conflict changes after a calculation: the result reads out of date
  (FR-011).
- A conflict appears after the last update of the diff: the calculation updates the diff before it
  reads (FR-005).
- A proposed change has a failing Schema Integrity validator from before the upgrade: the upgrade
  deletes it, so it no longer refuses the merge (FR-016). Today the merge of a proposed change
  refuses it while any validator other than the data validator has not succeeded
  (`backend/infrahub/proposed_change/tasks.py`, `merge_proposed_change`).
- Data changes after a calculation: the result is not marked; the merge runs its validations again
  (FR-009).
  `data_changed` stays null for a pre-merge result. It is not null only for a staged impact
  (IFC-3621) whose calculation ended as `DONE`, and there it reads whether a node of a kind that
  the impact names changed after the calculation.
- A calculation starts on a branch that holds a result: the earlier result is deleted at the
  start, and the reviewer reads `status: RUNNING` and `stage` until the calculation ends (FR-008).
- A calculation ends as `FAILED`: the reviewer reads the failed record with its error, and the
  earlier result is not restored (FR-008).
- A conflict on data with no selected branch: the pre-merge result does not list it and is not
  refused for it; the Data check lists it, and the merge is refused for it (FR-018).
- The worker of a calculation stops before the calculation ends: at most 60 seconds later the
  lock expires, the query returns `FAILED` with an error that the calculation stopped, and the next
  request starts a new calculation (FR-019).
- No worker starts a requested calculation: the query returns `RUNNING` with the stage "Waiting for
  a worker to start the calculation" until the time of the setting
  `main.merge_failure_grace_period_seconds` has passed since the request, then `FAILED` with an
  error that no worker started the calculation within that time; a request made before that time
  returns `started: false`. A worker that starts the calculation after that time calculates
  nothing, and the result stays `FAILED` (FR-019).
- A validation runs longer than the time to live of the lock: the calculation renews the lock and
  the result reads `RUNNING` (FR-019).
- A request for a calculation while one runs for the branch: it starts nothing and returns the
  running task (FR-006).
- A proposed change whose branch is synchronized with Git and has a merge conflict in a
  repository: the pipeline runs the repository checks only and requests no calculation, so the
  result is the earlier one or null (FR-006). The reviewer can request one with the mutation.
- A merge of the branch while a calculation runs for it: the merge proceeds. When its validations
  refuse it, it replaces the record, and the earlier calculation stops without writing. Otherwise
  the calculation goes on and stores its result (FR-009). The merge waits only when the
  calculation is updating or reading the diff at that moment (FR-005).
- The worker of a calculation stops while it holds the diff lock: the diff lock has no time to
  live, so a merge of the branch waits until the scheduled task `clean-up-deadlocks` deletes the
  lock, which it does once the lock is older than the setting
  `cache.clean_up_deadlocks_interval_mins` (default 15 minutes) and its holder is not an active
  worker. A diff update of the pipeline whose worker stops has the same effect today (FR-009).
- A request for a calculation while the branch merges: it starts nothing and returns the task of
  the merge, as the static contract describes.
- A request for a calculation that is accepted just before a merge of the branch starts: it can
  delete the result that a refused merge stored, and it can store a result calculated after an
  accepted merge ended. The merge application still holds what the merge found (FR-014).
- A merge refused for a refused step, a change on a renamed field or kind, or a conflict on data:
  it runs no validation and stores no pre-merge result, so the earlier result stays. The merge
  application holds the refusal (FR-014, FR-021).
- A merge that its validations refuse cannot count its migrations or cannot store its result: it
  stores nothing, the earlier result stays, and the refusal states that the details could not be
  saved (FR-009).
- A validation of a merge raises an error: when a step validation raises, the merge stops the
  other step validations and fails. It reports no failing node of a validation that had ended and
  stores no result, and the next merge runs every validation again. When the validations of the
  data changes raise after a step validation failed, the merge is refused for the failed step
  validation and states that the details could not be saved.
- A merge of a branch with no schema change is refused for a conflict on data: the merge
  application holds the refusal and no step (FR-014).
- A staged schema change on the branch: the result lists the refusal of the merge as a whole. The
  merge guard refuses the merge before the schema gate runs, so no merge calculates with a staged
  change present.

## Requirements *(mandatory)*

Each requirement is followed by how it is verified.

### Functional Requirements

#### The content of the pre-merge result

- **FR-001**: The pre-merge result MUST list the violations of the data-diff constraints that
  `MergeConstraintValidator` finds, in the new field `data_validations` on
  `InfrahubSchemaChangeImpact`. The field
  returns `InfrahubSchemaChangeValidation` records with no step and no causes, as
  `final_validations` of a merge application does, and its failing nodes go through the same
  filter on the viewer's permissions. A failed data-diff validation makes the result refused.
  *Verify:* acceptance scenario 2 of User Story 1; the field returns an empty list for a staged
  impact.
- **FR-002**: A result is refused when its `refusals` is not empty or a data-diff validation
  fails. "Refused" MUST NOT become a value of `SchemaChangeImpactStatus`, which stays `RUNNING`,
  `DONE` and `FAILED`. *Verify:* the result of acceptance scenario 2 of User Story 1 reads the
  status `DONE`.
- **FR-018**: The pre-merge result MUST NOT list the conflicts on data, with or without a selected
  branch. A reviewer reads them in the Data check of the proposed change (`CoreDataValidator`),
  which this feature does not change. The two entry points of a merge refuse these conflicts with
  different rules (`backend/infrahub/core/merge/conflict_gate.py`), and the result is the same for
  both. The GraphQL description of the query MUST state that a result that is not refused does not
  cover the conflicts on data. Conflicts on schema vertices stay in the result, as the static
  contract describes. *Verify:* on a branch with no schema change where main and the branch both
  change the `description` of one device, the result is not refused and holds no refusal, and the
  merge of the proposed change is refused for the conflict.
- **FR-020**: The pre-merge result MUST list one step for each schema change that the merge
  would apply, in the order the merge applies them: first the schema changes that the default
  branch made after `branched_from`, applied to the nodes of the branch (direction
  `DEFAULT_ON_BRANCH`), then the schema changes of the branch, applied to the default branch
  (direction `BRANCH_ON_DEFAULT`). A step of the first direction runs migrations only and has no
  validation, as in the merge. Each planned migration of a step MUST hold, for each kind, the
  number of nodes that the merge would migrate, counted at the time of the calculation on the nodes
  that the merge runs the migration on
  (`backend/infrahub/core/migrations/schema/node_scope.py`): the nodes that the diff of the branch
  lists for the first direction, the nodes created on the default branch after `branched_from` for
  the second, and every node where the merge runs the migration on every node. A migration whose
  count cannot be known, for example because it selects nodes by a name that an earlier step
  writes, MUST be listed without a count, with its reason, and never with a number that the merge
  would not match. A node created or changed after the calculation is not counted, and does not
  mark the result out of date (FR-011); the GraphQL description of the count states this. The merge
  counts its migrations only after its validations refuse it, so that the result it stores is
  complete (FR-009, research R7). An accepted merge counts nothing: its merge application records
  the number of nodes that each migration changed. The merge never reuses a count from an earlier
  check.
  *Verify:* a branch adds `asset_tag` with a default value while main holds devices created
  before `branched_from` and 3 created after it: the migration of the step reads 3 `DcimDevice` nodes. Main
  adds an attribute after `branched_from` and the branch creates 5 devices: the result holds a
  `DEFAULT_ON_BRANCH` step whose migration reads 5. In each merge of the merge tests with
  migrations, each count of the result calculated just before the merge equals the number of
  nodes that the merge records for the same migration, or the migration has no count and a reason.
- **FR-021**: The calculation that the checks request MUST go on after a refusal and run every
  check that it can still run, so that the result lists every problem that it can find in one run.
  A step that the merge would refuse is `CONFLICT`; the steps before it are validated and counted;
  the steps after it, whose schema cannot be built, are `NOT_CHECKED`. The data-diff constraints
  are validated only when no step is refused, because they are checked against the schema after
  the last step. The merge MUST stop at its first refusal and run only the checks that its
  decision needs. It keeps the order of its refusals: a refused step or a change on a renamed
  field or kind first, then a conflict on data, then a failed validation of a step, then a
  violated data-diff constraint. A refusal of the merge MUST list every refusal that the merge has
  already read: the refused steps, then the changes on a renamed field or kind. A merge that is
  refused before its validations runs none of them and stores no pre-merge result (FR-009).
  *Verify:* on a branch whose first schema change has a failing node and whose second is refused,
  the result of the checks holds the steps `WOULD_FAIL`, `CONFLICT`; the merge is refused with the
  text of the refused step, runs no validation and leaves the stored result as it is. On a branch
  with a refused step and a value changed on a field that main renamed, the refusal of the merge
  lists both.
- **FR-022**: A text in `refusals` of the pre-merge result, and the `error` of a step of the
  result, MUST NOT hold a node ID. Any authenticated account reads these texts, and no filter on
  the viewer's permissions applies to them. Today the refusal for a value changed on a renamed
  field and the refusal for a node changed on a renamed kind list the IDs of the first nodes
  (`backend/infrahub/core/schema_change/replay/renamed_field_detector.py` and
  `renamed_kind_node_detector.py`). In the result, each of these refusals names the number of
  nodes and no ID, whether the checks or the merge calculated it. The text that the merge raises,
  and the `error` of a merge application, keep the node IDs that they hold today. They change only
  in that a refusal lists every refusal that the merge read (FR-021). The GraphQL description
  of `refusals` MUST state that a refusal names a number of nodes and no node ID. *Verify:* on a
  branch that changes the value of a field that main renamed, on 2 nodes, the refusal in the
  result names 2 nodes and holds neither ID, for an account with and without the `view`
  permission on the kind.
- **FR-003**: A client MUST read the pre-merge result with the query
  `InfrahubSchemaChangeBeforeMergeResult`, sent on the source branch of the proposed change, which
  returns the result of the branch of the request or null. No field is added to the proposed
  change. The query MUST return what the static contract describes, with real results in place of
  the examples, and keep its access rule: it needs an authenticated account. No validator of the
  proposed change holds the outcome of the schema checks, and the pipeline returns before the
  calculation ends: a client that waits for the checks of a proposed change MUST read this query
  until `status` is not `RUNNING`. The GraphQL description of the query and the user documentation
  state this. *Verify:* acceptance scenario 6 of User Story 1; an anonymous session is refused.
- **FR-004**: The calculation MUST build its plan with `MergeSchemaPlanBuilder`
  (`backend/infrahub/core/merge/schema_plan_builder.py`), the component that the merge uses, and
  run the same validations. *Verify:* SC-001.
- **FR-005**: The calculation MUST update the diff of the branch under the diff lock before it reads
  conflicts or data-diff constraints, as the merge does
  (`backend/infrahub/core/merge/graph_merger.py`), so that it reads every conflict and changed node
  that the merge will read. A calculation that the checks start MUST hold the diff lock only while
  it updates the diff and reads from it: the conflicts on schema vertices, the values changed on a
  renamed field, the changed nodes and fields that give the data-diff constraints, the fields that
  have a conflict, and the nodes that the branch changed. It MUST release the lock before it runs
  its validations and counts its migrations, which read the nodes and not the diff (FR-009). The
  merge runs all of this under the diff lock, as today. *Verify:* create a conflict on a schema vertex after the last diff
  update, request a calculation with no other diff update, and read the conflict in the result.

#### Requesting and storing the result

- **FR-006**: The pipeline of a proposed change MUST request a calculation for the check types
  `CheckType.ALL` and `CheckType.SCHEMA`, without first checking for data changes. It calls, in its
  own process, the component that the mutation `SchemaChangeBeforeMergeResultCalculate` calls, as
  it submits its other checks itself; it does not send the mutation. A request, from the pipeline
  or from the mutation, while a calculation waits or runs for the branch (FR-019) MUST start
  nothing and return the running task, with `started: false`. The result stores as its author the
  account that opened the proposed change or ran its checks. As today for every check but the
  repository checks, the pipeline requests no calculation when the branch is synchronized with Git
  and a repository has a merge conflict
  (`backend/infrahub/proposed_change/tasks.py`, `run_proposed_change_pipeline`). *Verify:* a
  pipeline on a branch with no data change stores a result; two requests in a row start one
  calculation.
- **FR-019**: A pre-merge calculation MUST hold a lock on its branch in the cache for as long as it
  runs, with a time to live of 60 seconds, and renew it several times per time to live, as the
  lock of the staged calculation does (`backend/infrahub/lock.py`, `LOCK_RENEWALS_PER_TTL`). The
  time to live MUST NOT limit how long a calculation runs: a calculation that waits for a
  validation that runs longer than the time to live, such as a uniqueness validation over many
  nodes, keeps the lock. After the worker of a calculation stops:
  - a request made after the lock expires MUST start a new calculation, which replaces the record
    (FR-008);
  - the query MUST return the status `FAILED`, with an error that states that the calculation
    stopped, for a `RUNNING` record whose branch holds no lock. The query reads the lock only when
    the record is `RUNNING`.

  Between the request and the moment a worker starts the calculation, no lock is held. For that
  time the request MUST write the stage "Waiting for a worker to start the calculation" (FR-013),
  and the calculation counts as running until the time of the setting
  `main.merge_failure_grace_period_seconds` has passed since the request. After that time, a
  calculation that still waits is read as `FAILED`, with an error that states that no worker
  started the calculation within that time, and a request starts a new one. This error is not the
  error of a calculation that stopped. When the worker starts within that time, it takes the lock,
  then writes the next stage; from then on only the lock tells whether the calculation runs. When
  the worker starts after that time and its record is still the waiting one, it calculates
  nothing and ends the record as `FAILED` with the same error, so the status never goes back to
  `RUNNING`. The description of the setting MUST name this use.

  When the lock of a calculation that still runs expires, because its renewals failed, a second
  calculation can start; the earlier one stops without writing when its record is gone (FR-009).
  The time to live of the lock of the staged calculation (30 minutes) does not change. *Verify:*
  stop a calculation at a stage without releasing its lock and let the lock expire: the query
  returns `FAILED` with the error, and a request returns `started: true`; a calculation whose
  validation runs longer than the time to live still holds the lock, reads `RUNNING`, and a
  request during it returns `started: false`; a calculation that no worker starts reads `RUNNING`
  with the waiting stage, then `FAILED` with the error that no worker started it once the time of
  the setting has passed, and a request then returns `started: true`; a worker that starts that
  calculation after the time of the setting leaves it `FAILED` and stores no step.
- **FR-007**: The default branch MUST be refused as the branch of a request, as the static contract
  states. *Verify:* a request for the default branch is refused.
- **FR-008**: Each branch MUST hold at most one pre-merge result at any time, with no versioned
  history. A calculation MUST delete the earlier result of the branch when it starts and create a
  running one in its place, as the staged calculation does. While the calculation runs, the query
  returns only the running record; after a calculation that ends as `FAILED`, it returns only the
  failed record with its error. The earlier result is not restored. *Verify:* after five pipeline
  runs, the branch holds one pre-merge result (SC-003); a read during a calculation, and a read
  after a failed calculation, return no validation of the earlier result.
- **FR-009**: The merge MUST run the validations of the pre-merge calculation before any write
  every time, and never reuse a stored result. The merge MUST store a pre-merge result only when
  its validations refuse it, for a failed validation of a step or a violated data-diff constraint.
  It then counts its migrations (FR-020) and stores the complete result in place of the earlier
  one. When the count or the write fails, the merge stores nothing and keeps its refusal, which
  states that the details could not be saved. An accepted merge, and a merge refused before its
  validations (FR-021), MUST leave the stored result as it is. A calculation that runs for the
  branch when the merge starts MUST NOT refuse the merge, and MUST NOT make the merge wait for its
  validations or its migration counts. The merge can wait while the calculation updates and reads
  the diff (FR-005), as it waits for any diff update of the branch. The diff lock has no time to
  live: when the worker of a calculation stops while it holds the diff lock, the merge waits until
  the scheduled task `clean-up-deadlocks` deletes the lock (`backend/infrahub/locks/tasks.py`), as
  it does today after the worker of a diff update stops. This feature does not change the diff
  lock. When the merge stores a result, it replaces the record, and the earlier calculation MUST
  stop without writing when its record is gone. *Verify:* acceptance scenario 4 of User Story 1,
  after which the stored result is the one the merge calculated, with its migration counts; after
  an accepted merge, the stored result is the one the checks calculated; a merge requested while a
  calculation waits at a stage is accepted and leaves the record of that calculation in place.
- **FR-010**: Nothing MUST calculate a pre-merge result during the upgrade, or during the rebase of
  a branch after the upgrade. A branch with no stored result MUST return null. *Verify:* acceptance
  scenario 3 of User Story 3.

#### Knowing when the result is out of date

- **FR-011**: `out_of_date` MUST read true after any of these events:
  - a schema change on the branch or on the default branch;
  - a rebase of the branch;
  - a staging or a discard of a schema change on the branch;
  - a change of the selected branch of a conflict on a schema vertex. The calculation stores
    `resolutions_hash`; the read compares it with the hash of the current selections. Today the
    hash is stored and compared nowhere.

  The GraphQL description of `out_of_date` MUST list the four events. A data change MUST NOT set
  it. *Verify:* one test per event; a data change leaves it false.
- **FR-012**: Nothing MUST start a calculation automatically when the result becomes out of date.
  *Verify:* after a rebase, no calculation task exists for the branch.
- **FR-013**: A running impact MUST expose `stage`, a text that names what the calculation is
  doing, written on the impact record as each stage starts. Both calculations MUST write it:
  - the staged calculation (IFC-3621) uses the stages that its error texts already name: reading
    the branch and its schema, checking the operations, planning the schema change, running the
    validations, counting the migrations, storing the impact
    (`backend/infrahub/core/schema_change/constants.py`);
  - the pre-merge calculation starts with "Updating the diff of the branch", which only it uses,
    and goes on with the stages of the list above that it runs. The plan sets which ones.
  - before either calculation starts, the request writes "Waiting for a worker to start the
    calculation" (FR-019 for the pre-merge calculation).

  `stage` is null when the calculation is not running. It is named `stage`, not `step`, because an
  impact already has `steps`. *Verify:* a test reads `stage` while the calculation waits at a stage.

#### Reading what the last merge found

- **FR-014**: A reviewer MUST be able to read the latest merge application of the branch, its
  `final_validations` included, through the field `merge_application` of the pre-merge result, as
  the static contract describes. The field `merge_application` exists only on the static contract,
  where it returns an example; this feature adds it with a resolver that reads the stored merge
  application. On the base branch the same record is read with the query
  `InfrahubSchemaChangeMergeApplication`. For each validation of `final_validations` the reviewer
  reads `result`, `error` and `failing_nodes`, and for the merge application `status` and `error`.
  The merge MUST NOT copy the final validations into the pre-merge result. A merge refused for a
  conflict on data or for a violated data-diff constraint MUST record a merge application with the
  status `REFUSED` and the text of the refusal. That application holds no step when the branch has
  no schema change. An accepted merge of a branch with no schema change records no merge
  application. *Verify:* User Story 2; the merge of a branch with no schema change and a conflict
  on data is refused, and the query `InfrahubSchemaChangeMergeApplication` returns the status
  `REFUSED`, the text of the conflict and no step.

#### Removing the Schema Integrity check

- **FR-015**: The pipeline MUST stop running the Schema Integrity check, and the merge of a
  proposed change MUST stop recording a Schema Integrity failure when the merge constraints are
  violated. *Verify:* after a pipeline run and after a refused merge, no Schema Integrity validator
  exists for the proposed change.
- **FR-016**: A graph migration MUST delete all nodes of the kinds `CoreSchemaValidator` and
  `CoreSchemaCheck`, and nothing MUST create a new one. The two kinds MUST stay in the core schema
  for this release, described as deprecated, with a pointer to
  `InfrahubSchemaChangeBeforeMergeResult`. Their GraphQL queries and mutations stay available. A
  module that `infrahubctl protocols` generates for a user schema imports every built-in protocol
  of the SDK, so removing the two protocols would break the modules that users committed. The
  kinds are removed in a later release, after `infrahubctl protocols` imports only the protocols
  that the generated module references. *Verify:* SC-004; the SDK protocols generated from the
  core schema equal those of the SDK version pinned before this feature.
- **FR-017**: The merge of a proposed change MUST keep its current order: its check of the
  selected branch of each data conflict (`keep_branch`) runs before the branch merge. *Verify:* a
  proposed change with a conflict that has no selected branch is refused before the branch merge.

### Key Entities

- **Pre-merge result** (`SchemaChangeImpact` of type `before_merge`, existing): gains
  `data_validations` (FR-001) and `stage` (FR-013). It holds one step for each schema change of
  both directions, and each planned migration of a step holds its counts (FR-020). Its stored `resolutions_hash` is now
  compared when `out_of_date` is read (FR-011). At most one per branch. While its calculation
  runs, a lock on the branch in the cache shows that a worker still calculates it (FR-019).
- **Staged impact** (`SchemaChangeImpact` of type `staged`, existing): gains `stage`.
- **Merge application** (existing): can hold no step, for a refused merge of a branch with no
  schema change (FR-014). It holds what the last merge of the branch found, also after a rollback.
- **Diff conflict and its selected branch** (existing): read by the plan. The mutation
  `ResolveDiffConflict` writes the selection and `CoreDataCheck.keep_branch` together.
- **`CoreSchemaValidator`, `CoreSchemaCheck`** (existing): their nodes are deleted, and the kinds
  stay in the schema as deprecated for this release (FR-016).

### GraphQL changes compared with the static contract

The static contract already holds:

- the query `InfrahubSchemaChangeBeforeMergeResult` (branch of the request);
- the mutation `SchemaChangeBeforeMergeResultCalculate`, which returns `ok`, `started` and `task`;
- `refusals`, the step statuses `PASSES`, `WOULD_FAIL`, `CONFLICT`, `NOT_CHECKED` and `SKIPPED`,
  `target_version`, the causes, `failing_nodes` with `hidden_count`, `merge_application`, and
  `data_changed`, which is null for a pre-merge result.

This feature only adds to it:

- `data_validations` (FR-001);
- `stage` (FR-013);
- the reasons for which a migration of a step has no count, when a new one is needed (FR-020);
- the two events missing from the description of `out_of_date`: a staging or a discard on the
  branch, and a change of a selected branch (FR-011);
- one sentence in the description of `refusals`: a refusal names a number of nodes and no node ID
  (FR-022). The examples of the static contract that list node IDs in a refusal no longer match.

It keeps the types `CoreSchemaValidator` and `CoreSchemaCheck`, described as deprecated (FR-016).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In every merge of the merge tests of schema changes where no validation
  depends on an earlier schema change of the same branch and the merge is not refused for a
  conflict on data (FR-018), the pre-merge result and the merge give
  the same outcome: refused before any write, or accepted.
- **SC-002**: For every merge refused before any write, except one refused for a conflict on data
  (FR-018), a reviewer who runs the checks names from the pre-merge result
  alone, without the task log, the schema change, the operation, the constraint and the number of
  failing nodes.
- **SC-003**: After any number of runs of the checks, a branch holds exactly one pre-merge result.
- **SC-004**: After the upgrade, no `CoreSchemaValidator` or `CoreSchemaCheck` node exists, and no
  proposed change is refused by a validator created before the upgrade.

## Assumptions

- The front-end team supports removing the Schema Integrity check, as it stated (brief).
- This feature is released together with IFC-3745 (owner, 2026-12-17), so no release has a Checks
  tab without the schema checks.
- The second update of the diff, right after the one the pipeline already runs, finds little to
  do. This was not measured.
- The Schema Integrity check sends no `infrahub.validator.*` event, so no event consumer depends on
  it. The artifact, generator and repository checks send these events through
  `backend/infrahub/core/validators/checks_runner.py`; the Schema Integrity check does not call it.
  (The brief states that only Git checks send them.)
- Every branch that exists at the upgrade must rebase before it merges (`NEED_UPGRADE_REBASE`), and
  the merge never depends on a stored result, so no result needs to exist after the upgrade.
- The mutation that requests a calculation keeps the access rule that it has on the static
  contract: it needs an authenticated account, and it does not need the permission to edit the
  default branch (it is in the exempt operations of
  `backend/infrahub/graphql/auth/query_permission_checker/default_branch_checker.py` at
  `5c81003379`). The brief does not state this rule. The owner confirmed on 2026-12-17 that it
  matches the request to recalculate a diff: the mutation `DiffUpdate` needs an authenticated
  account, is in the same exempt operations, and checks no other permission. The mutation that
  runs the checks of a proposed change checks no permission of its own
  (`backend/infrahub/graphql/mutations/proposed_change.py`).

## Out of Scope

- Conflicts on data in the pre-merge result (FR-018).
- `data_changed` on the pre-merge result.
- Calculating again automatically when the result is out of date.
- Removing the loop over `keep_branch` from `merge_proposed_change`. This is a separate cleanup,
  which first checks whether any path other than `ResolveDiffConflict` writes only one of the
  selection and `keep_branch`.
- A calculation started by the rebase after the upgrade.
- A Prefect progress artifact for a calculation. A calculation has no meaningful percentage, unlike
  the count of ended migrations that IFC-3619 reports.
- A stage for the merge's own update of the diff.
- Skipping the update of the diff when neither branch changed a schema vertex and the branch
  changed no node since the diff's `to_time`. The cost of an update that finds no change must be
  measured first.
- A field that returns, through the filter on the viewer's permissions, the nodes that a refusal
  of the merge as a whole counts (FR-022).
- A time to live on the diff lock (FR-009).
- A `force` argument on the request for a calculation. The merge of a branch with a staged schema
  change is refused with no argument that overrides the refusal, so the request takes none either.
- Front-end views (IFC-3745), SDK methods and CLI commands.

## Governance Gates Crossed (AGENTS.md "Ask First")

- Database schema or migration change: a graph migration deletes the nodes of two core kinds,
  which stay in the schema as deprecated. The owner decided the deletion in the brief.
- GraphQL schema change: the descriptions of the types `CoreSchemaValidator` and `CoreSchemaCheck`
  state that they are deprecated; the impact gains `data_validations` and `stage`.
- No new dependency, no CI change, no change to authentication or authorization: the existing
  filter on failing node IDs is reused.
