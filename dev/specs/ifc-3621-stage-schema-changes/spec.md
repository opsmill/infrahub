# Feature Specification: Stage a schema change on a branch, view its impact, then apply or discard it

**Feature Branch**: `ifc-3621-stage-schemas`

**Created**: 2026-12-11

**Status**: Draft

**Input**: The idea brief `idea-brief.ujEL3E.md` for [IFC-3621](https://opsmill.atlassian.net/browse/IFC-3621).
Its sources are:

- Jira task [IFC-3621](https://opsmill.atlassian.net/browse/IFC-3621);
- the design document
  [INFP-719 Make schema migrations visible](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633),
  sections D1, N and M;
- the specification of the before-merge result, `dev/specs/ifc-3623-replay-migrations-on-merge/`:
  `spec.md` (FR-030), `research.md` (R28) and `tasks.md` (Phase 8);
- `dev/constitution.md` and `AGENTS.md`.

## Context

A schema owner who loads a schema change today cannot view what it will do to the data before it
runs. `POST /api/schema/check` returns the schema diff and the messages of the constraints that
fail, but not the migrations the change would run, how many nodes of each kind they change, how
many values they delete, or which nodes fail which constraint.

This feature is project D1 of the design document. The schema owner stages one schema change on a
branch. Staging writes no schema and no data: it stores the operations of the change and
calculates its impact on the branch's data. The schema owner reads the impact, fixes the nodes
that fail, and then applies the staged change or discards it.

Terms used in this specification:

- **Schema change**: the record of one schema change, with its operations, stored since project B
  of the design document. Its status `staged` already exists in `SchemaChangeStatus` and no code
  sets it yet.
- **Impact**: the record of what one or more schema changes would run on a branch, calculated
  without applying them (`SchemaChangeImpact`, from the IFC-3623 work). Today its only type is
  `before_merge`, and no code writes it yet.
- **Project N** ([IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714)): the impact of a merge
  on the default branch's data, calculated before the merge. It is Phase 8 of the IFC-3623 tasks,
  moved to a following pull request. This feature builds part of what N needs, and N builds on it.

This work is backend only: the REST API and the GraphQL API.

## User Scenarios & Testing *(mandatory)*

All three user stories are released together, in one release. The work can be split into a stack of pull requests (owner, 2026-12-12). Their order sets the
priority for this specification and for testing.

### User Story 1 - Stage a schema change and view its impact (Priority: P1)

The schema owner stages a schema file on a branch. They read the staged schema change and its
impact: the operations, the migrations with the number of nodes changed per kind and the number
of values deleted, every constraint checked, and the nodes that fail each constraint. They can
recalculate the impact, or discard the staged change. Nothing in the branch's schema or data
changes until they apply it.

**Why this priority**: viewing the impact before any write is the value of the feature. Applying
(User Story 2) depends on a staged change and its impact.

**Independent Test**: stage a schema file on a branch with known data, read the staged change and
its impact, and compare the branch's schema hash and node count per kind before and after.

**Acceptance Scenarios**:

1. **Given** branch `add-serial` with 12 devices that have no `serial`, **When** the schema owner
   stages "make `serial` mandatory" and reads the staged schema change, **Then** they view its
   operations, the migrations with node counts per kind and deletion counts, every constraint
   checked (the ones that passed with a total of 0), and the 12 failing devices. The schema and
   data of `add-serial` are unchanged.
2. **Given** a staged schema change on `add-serial`, **When** the schema owner discards it,
   **Then** the staged schema change and its impact are deleted, and the branch's schema and data
   are unchanged.
3. **Given** a staged schema change on `add-serial`, **When** the schema owner stages another
   schema file, **Then** the second change and its impact replace the first ones.
4. **Given** a staged schema change on `add-serial`, **When** the schema owner stages a file equal
   to the branch's current schema, **Then** nothing is stored, no calculation starts, and the first
   staged change and its impact stay unchanged.
5. **Given** a staged schema change whose impact was calculated, **When** a schema load, a rebase
   or a merge into the branch changes the branch's schema or `branched_from`, **Then** the impact
   reads `out_of_date`. **When** only data of a kind the impact names changes, **Then** the impact
   reads that data changed, in a separate field, and does not read `out_of_date`.

---

### User Story 2 - Apply a staged schema change (Priority: P2)

The schema owner fixes the failing nodes and applies the staged change. While the change is
staged, a merge of the branch is refused until the change is applied or discarded, and a schema
load through the API and dropdown and enum mutations on that branch are refused unless the user
passes `force`.

**Why this priority**: applying turns the viewed impact into the branch's schema. It needs User
Story 1.

**Independent Test**: stage a change with failing nodes, apply it and get a refusal, fix the
nodes, apply again, and read the branch's schema history.

**Acceptance Scenarios**:

1. **Given** the staged change from User Story 1, **When** the schema owner applies it while the
   12 devices still fail, **Then** the apply is refused. **When** they set a serial on all 12
   devices and apply again, **Then** the schema change becomes the next applied schema change in
   the branch's history, and the staged change and its impact are deleted.
2. **Given** a staged change whose apply fails partway, **When** the apply fails, **Then** the
   branch's schema and data are rolled back completely, and the schema change stays staged with
   the error and the impact recalculated at the apply.
3. **Given** a staged change on `add-serial`, **When** a user merges `add-serial`, directly or
   through a proposed change, **Then** the merge is refused and the proposed change stays `open`.
   **When** they apply or discard the change and merge again, **Then** the merge is accepted.
4. **Given** a staged change on `add-serial`, **When** a user loads a schema through the API or
   runs a dropdown or enum mutation on `add-serial` without `force`, **Then** it is refused; with
   `force` it is accepted and the change stays staged.
5. **Given** an apply on `add-serial` whose worker stops during the migrations, **When** a user
   writes on `add-serial`, loads a schema on it with or without `force`, or stages, recalculates,
   applies or discards on it, **Then** it is refused with a message that names
   `infrahub recover apply`. **When** an operator runs `infrahub recover apply add-serial`,
   **Then** the branch's schema and data are back to their state before the apply, the apply is
   recorded as failed, the schema change stays staged, and the branch accepts changes again.

---

### User Story 3 - View the schema a staged change would produce (Priority: P3)

A client reads the schema of a branch as it would be after the staged change is applied, in the
same format as the current schema.

**Why this priority**: it lets a client display the result of the staged change. It needs User
Story 1 and no other story needs it.

**Independent Test**: stage a change, read the schema with `staged=true`, apply the change, read
the schema without it, and compare.

**Acceptance Scenarios**:

1. **Given** a staged change on `add-serial`, **When** a client calls
   `GET /api/schema?staged=true` on that branch, **Then** the response holds the schema the staged
   change would produce, in the same format as the current schema.
2. **Given** a staged change on `add-serial` that is invalid (FR-009), **When** a client calls
   `GET /api/schema?staged=true` on that branch, **Then** the request is refused with the reasons
   the staged change is invalid.

---

### Edge Cases

- Staging again while a recalculation runs: the old recalculation stores nothing.
- Staging a file that changes nothing: it is ignored, and a change already staged stays with its
  impact (FR-003).
- A Git repository sync on a branch with a staged change: the schema load goes through and the
  impact reads `out_of_date` (FR-016).
- A merge into main runs while someone stages on main: the branch status check refuses the
  staging, because the merge changes main's schema one step at a time and the operations would be
  built against a half-merged schema.
- Data changes after the calculation: the field of FR-008 returns true. A constraint that
  involves a relationship to a peer of another kind is not covered.
- A checker raises an exception: the validation is stored as an error. Today the merge
  constraints record it as a failing node with the ID `"unknown"`
  (`backend/infrahub/core/merge/constraints.py:97`, `VALIDATION_ERROR_NODE_ID`).
- The forced rebase of an upgrade changes `branched_from` and the schema, so the impact reads
  `out_of_date`.
- A merge ignores a staged schema change on either branch. FR-030 of the IFC-3623 work already
  guarantees this.
- The worker of an apply stops partway: nothing rolls the apply back in the process, as for a load
  that stops today (`backend/infrahub/core/schema/update_coordinator.py:163-225` rolls back only on
  an exception). The branch can hold the new schema with partly migrated data, and the schema
  change is still `staged`. The branch takes the status `APPLY_FAILED`, and every change on it is
  refused until an operator runs `infrahub recover apply` (FR-021). The same happens when the
  update fails and its rollback does not complete.

## Requirements *(mandatory)*

Each requirement is followed by how it is verified.

### Functional Requirements

#### Staging, the impact and discarding

- **FR-001**: Each branch, main included, MUST hold at most one staged schema change. Staging
  again MUST replace the staged change and its impact. Staging MUST be refused only while an apply
  of the staged change runs, and after an apply stopped until it is recovered (FR-021). *Verify:*
  stage twice and read one staged change, the second; stage during an apply and get a refusal.
- **FR-002**: A REST endpoint next to `POST /api/schema/load` MUST stage a schema file. It MUST
  build the operations against the branch's current schema, store them as a schema change with
  the status `staged`, and start the impact calculation as a workflow that returns a task ID. Only
  the operations are stored, not the file. *Verify:* after staging, the branch's schema hash and
  the node count per kind are unchanged, and a staged schema change exists.
- **FR-003**: Staging a file that changes nothing compared with the branch's current schema MUST be
  ignored: no schema change is stored, no calculation starts, and a schema change already staged
  on the branch stays staged with its impact. *Verify:* stage a change, then stage a file equal to
  the branch's current schema, and read the first staged change and its impact unchanged.
- **FR-004**: The impact MUST hold:
  - the planned migrations, each with a list of counts, one entry per kind: the number of nodes
    of that kind the migration changes, and the number of values it deletes on them;
  - every constraint checked, the ones that passed included;
  - the failing nodes;
  - the calculation status (`running`, `done` or `failed`), its time, the ID of the task that
    calculates it, and the error of a calculation that failed. The error is a fixed text that
    names the stage that failed; the exception goes to the task's log, which the Tasks page of the
    web interface shows (owner, 2026-12-12). A failed apply keeps the error of a load (FR-012);
  - the invalid operations, each with its position, reason and the branch's current value
    (FR-009);
  - the error of a schema that the operations produce but that is not valid (FR-009).

  Deletion counts cover:
  - nodes, for `node.remove`;
  - attribute values, for `node.attribute.remove`;
  - peers, for `node.relationship.remove`;
  - the profile and template values that `attribute.unique.update` and
    `attribute.read_only.update` delete.

  The entries are on `InfrahubSchemaChangeMigration`, so that project C2 later adds the number
  of nodes completed to the same entries. A migration lists only the kinds whose nodes it would
  change (owner, 2026-12-12). Example: making `serial` unique on `DcimDevice`, with 12 devices,
  3 profiles and 2 templates that set `serial`, returns one entry for `ProfileDcimDevice` (3 nodes,
  3 deleted) and one for `TemplateDcimDevice` (2 nodes, 2 deleted). The migration does not change
  the 12 devices, so it lists no `DcimDevice` entry; the constraint `attribute.unique.update`
  checks them.

  The impact does not hold the schema diff: the response of the staging returns it, computed when
  the change is staged. The migrations and validations of the impact, with their causes, and the
  staged schema describe what the change does (owner, 2026-12-15).

  *Verify:* a component test with known data checks each count.
- **FR-005**: The impact MUST be stored as a `SchemaChangeImpact` of the new type `staged`, with
  the same steps, migration records, validation records and failing nodes as the impact record of
  the IFC-3623 work. This feature builds the impact repository, the impact builder, the planned
  migration records with their causes, the lock that allows one calculation per branch at a time,
  and the GraphQL impact type. The impact type returns its steps, migrations and validations with
  the existing types `InfrahubSchemaChangeStep`, `InfrahubSchemaChangeMigration` and
  `InfrahubSchemaChangeValidation`, which this feature only adds fields to, so that a client reads
  a planned migration as it reads an applied one. Project N later only adds to them, which is FR-030 of the IFC-3623
  work applied in the other order. *Verify:* a component test of the impact repository; a unit
  test of the impact builder with the default branch, one `direct` step and no diff read.
- **FR-006**: The existing `InfrahubSchemaChange` query, filtered by the status `STAGED`, MUST
  return the staged schema change of the branch of the request with its operations, as it does
  today. A new field `impact` on the schema change MUST return its impact, and returns null for a
  schema change that has none. No separate query is added. A new field `expected_version` on the
  schema change MUST return, for a staged change, the version an apply would assign when the field
  is read, as for any other apply: the branch's highest applied version plus one, or, for a branch
  with no applied schema change, the highest version of the default branch at its `branched_from`
  plus one, or 1. It is null for
  a schema change that is not staged. The validations of a step of the impact MUST be read in
  pages, with a new argument that filters them by constraint name, and their failing nodes in
  pages. A failing node MUST be named only to a viewer with `view` permission on its kind; other
  viewers get the count. The query keeps its current access rule: it needs an authenticated
  account, also when anonymous read access is on (`QUERIES_REQUIRING_AUTHENTICATION`,
  `backend/infrahub/graphql/schema.py:82`). *Verify:* `InfrahubSchemaChange(status: [STAGED])` on a branch returns the
  staged change with its `impact`, and an applied change returns a null `impact`; with the
  branch's highest applied version at 7, `expected_version` returns 8, and returns 9 after another
  schema change is applied to the branch; two viewers with different permissions read different
  pages of failing nodes and the same totals; an anonymous session is refused with anonymous read
  access on.
- **FR-007**: The impact MUST report `out_of_date` when the branch's schema hash or
  `branched_from` differs from the value stored at the calculation. A change to the data that the
  staged change affects does not set `out_of_date`; FR-008 reports it. The calculation, the apply
  and the staged schema view MUST read the branch's schema as stored in the database: when the
  worker's registry holds another schema hash, they refresh the branch first, and the impact stores
  the hash of the schema it used (owner, 2026-12-12). *Verify:* a schema load, a rebase and a merge
  into the branch each set it; a data change does not; a calculation on a worker whose registry
  holds an older schema of the branch calculates on the stored schema.
- **FR-008**: The impact MUST return, in a Boolean field `data_changed` separate from
  `out_of_date`, whether a node of a kind that a migration or a validation of the impact names,
  including the kinds that inherit from it, was created, changed or deleted since the calculation
  on the branch the change is staged on or on the global branch
  (`backend/infrahub/core/schema_change/staging/data_change_checker.py`). The changes on the
  default branch are not read when the change is staged on a user branch: a user branch reads the
  default branch only as of `branched_from` (`backend/infrahub/core/branch/models.py:288`), and a
  rebase already sets `out_of_date`. On the default branch, the field reads the default branch's
  own changes. The field is null while the calculation runs or when it failed. The field's
  description MUST state that a change to a peer of another kind is not read, although a
  constraint can involve it. Example: after the calculation of "make `serial` mandatory" on
  `add-serial`, someone sets a serial on 4 devices on `add-serial`; the field returns true. When
  the only changes are to 30 devices on main, it returns false. *Verify:*
  - a change to a node of a named kind on the branch returns true, and so do a node of that kind
    created and one deleted;
  - a change to a node of another kind returns false;
  - for a user branch, a change on main returns false;
  - with more changed edges than the limit below and none of the edges read changing a node of a
    named kind, the field returns null.

  The check MUST read at most a fixed number of changed edges of every branch,
  `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT` (owner, 2026-12-12), so reading it costs the same
  however old the impact is. It stops at the first edge read that changes a node of a named kind
  and returns true. When no edge read does and more edges changed after the calculation than that
  number, the field returns null, because the check cannot tell; the field's description says so.
  The SC-001 benchmark also measures this check, with an old impact and many writes on other
  branches.
- **FR-009**: The impact MUST return a list of invalid operations: one entry for each operation
  that no longer fits the branch's current schema, with the operation's position, a reason and the
  branch's current value. The reasons are:
  - `ELEMENT_REMOVED`: the operation changes an element that the branch's current schema no longer
    has; the current value is null;
  - `VALUE_CHANGED`: the operation changes a property whose current value differs from the
    `previous_value` stored in the operation;
  - `ELEMENT_EXISTS` (owner, 2026-12-12): the operation adds a kind, attribute or relationship
    that the branch's current schema already has, or renames a kind to a name it already has; the
    current value is the definition of that element on the branch. The applier raises
    `SchemaOperationTargetExistsError` for these
    (`backend/infrahub/core/schema_change/applier.py:116-120`, `:206-208`).

  When every operation fits, the impact MUST also return, in a field `schema_error`, the error
  of a schema that the operations produce but that is not valid, for example a relationship to a
  kind that a forced load removed (owner, 2026-12-12). It is the text a schema load shows for the
  same error (`backend/infrahub/api/schema.py:233-234`), and null when the schema is valid.

  The staged change is invalid when the list is not empty or `schema_error` is set. No migration
  or validation is calculated for an invalid staged change. This happens when the branch's schema
  changes after staging, through a forced schema load, a Git repository sync, a merge into the
  branch or a rebase. An invalid staged change cannot be applied; the schema owner discards it or
  stages again. A recalculation that finds every operation fits again, and the schema valid,
  empties the list and clears `schema_error`. The step
  status `CONFLICT` of the IFC-3623 work is not used, because it names a conflict between a branch
  and the default branch that a reviewer can resolve. Example: operation 1 changes the label of
  `serial` from "Serial" to "Serial number", and a forced schema load sets it to "S/N"; the entry
  is position 1, `VALUE_CHANGED`, "S/N". *Verify:*
  - stage a change, remove the element on the branch, recalculate, and read `ELEMENT_REMOVED` for
    that operation; apply it and get a refusal;
  - stage a change, change the property on the branch, recalculate, and read `VALUE_CHANGED` with
    the new value;
  - stage a change that adds an attribute, add the same attribute on the branch, recalculate, and
    read `ELEMENT_EXISTS` with the branch's definition;
  - stage a change that adds a relationship to a kind, remove that kind on the branch,
    recalculate, and read `schema_error`; apply it and get a refusal;
  - read `GET /api/schema?staged=true` for each case and get 422, not 500.
- **FR-010**: A GraphQL mutation MUST recalculate the impact as a workflow that returns a task ID.
  A recalculation still running when the staged change is replaced MUST NOT store its impact.
  When the workflow of a staging or a recalculation cannot be submitted, the impact MUST be set to
  `failed` with the text "The calculation could not be started."; a recalculation fails with
  `StagedImpactNotSubmittedError`, raised from the error of the submission. A staging answers 202 with the schema change ID and a null task ID when
  the impact was set to `failed` (owner, branch 2 review 2.3). When setting the impact to `failed`
  also raises, the impact stays `running` and the staging fails with `StagedImpactNotSubmittedError`;
  the schema change stays staged (`stager.py` and `calculation_submitter.py` in
  `backend/infrahub/core/schema_change/staging/`). An impact that stays `running` because its worker stopped is replaced by a
  recalculation; the calculation renews its lock while it runs, and the description of the
  impact's status MUST say that an impact `running` for longer than the calculation lock's time to
  live can still be running, and that an impact whose calculation stopped before it could store its
  result is also left `running`
  (owner, 2026-12-12; branch 2 review 1.1). *Verify:* replace the change during a recalculation and read only the new change's
  impact; a submission that fails leaves the impact `failed`; a recalculation of an impact left
  `running` replaces it.
- **FR-011**: A GraphQL mutation MUST discard the staged change and its impact. Discard MUST be
  refused on a merged branch, while an apply of that change runs, and after an apply stopped until
  it is recovered (FR-021), and allowed in every other branch status. The mutation MUST take a
  required `schema_change_id`, the ID of the staged change that the user reviewed; when the branch
  stages another change, the discard is refused with HTTP code 409
  (`StagedSchemaChangeReplacedError`) and nothing is deleted. *Verify:* discard on an open
  branch, on a merged branch and during an apply; discard with the ID of a replaced change and get
  the refusal.

#### Applying and the refusals

- **FR-012**: A GraphQL mutation MUST apply the staged change as a workflow that returns a task ID,
  under the same lock as a schema load. It MUST:
  - recalculate the impact;
  - stop on a failing node, or when the staged change is invalid (FR-009);
  - apply the operations with the `SchemaChangeApplier` of project B and run the migrations, at a
    timestamp taken after the recalculation, so the migrations change a node created on the branch
    while the impact was recalculated.

  The mutation MUST take a required `schema_change_id`, the ID of the staged change that the user
  reviewed; when the branch stages another change, the apply is refused with HTTP code 409
  (`StagedSchemaChangeReplacedError`) before the workflow is submitted.
  The workflow applies the staged change that the mutation read: when the branch holds another
  staged change by the time the workflow runs, the apply is refused with the same text as the
  mutation: "The schema change '<schema_change_id>' is not the one staged on branch '<branch>'.
  Read the staged schema change of the branch again, and review it before you apply or discard
  it." On success, the schema change becomes `applied` and the next one in the branch's history, and
  its impact is deleted. On failure, the branch's schema and data are rolled back, and the change
  stays staged with the recalculated impact. Each apply creates a schema change application with a
  new application type, linked to the schema change by a step, as a load is today. The error of a
  failed or refused apply is the `error` of that application, which a client reads through the
  schema change's `steps`; the schema change itself gets no error field. *Verify:* the acceptance scenarios of User Story 2.
- **FR-013**: Stage, recalculate and apply MUST use the same branch status check as a schema load
  (`BranchStatusChecker.check`), with the same errors. *Verify:* each is refused on a merged
  branch, on a branch that needs a rebase, and while a merge runs.
- **FR-014**: Stage, recalculate, apply and discard MUST need the `manage_schema` permission, plus
  `edit_default_branch` on the default branch. *Verify:* an account without the permission is
  refused for each.
- **FR-015**: While a change is staged on a branch, the following MUST be refused:
  - a merge of that branch, through `BranchMerge`, through `ProposedChangeMerge` of a proposed
    change of that branch, or through the update of such a proposed change to the state `merged`,
    which the merge button of the web interface sends (owner, 2026-12-12). No argument overrides
    this refusal: the user applies or discards the staged change, then merges (owner, 2026-12-15).
    All three paths call the same check before the proposed change is set to `merging`, so a
    refusal leaves it `open`. The merge flow checks again under the merge lock, and again under the
    graph lock, before it writes anything, so a change staged after the request was accepted and
    before the merge starts also refuses the merge; that refusal leaves the branch open and the
    proposed change `open`, and reaches a caller that waits for the merge as the error of the request;
  - unless the user passes `force`, which needs the permission of the action itself, a schema load
    through the API on that branch that changes the schema of the branch. A load that changes
    nothing is accepted and returns the unchanged hash;
  - unless the user passes `force`, a dropdown or enum mutation on that branch.

  Each refusal MUST name the branch and give no detail of the staged change, because the user may
  not have the permission to view it (owner, 2026-12-12):
  - a schema load and a dropdown or enum mutation: "A schema change is staged on branch
    '<branch>'. Apply it with SchemaChangeStagedApply or discard it with
    SchemaChangeStagedDiscard, or retry with force set to true.";
  - `BranchMerge` and the merge flow of a merge with no proposed change: "A schema change is
    staged on branch '<branch>'. Apply it with SchemaChangeStagedApply or discard it with
    SchemaChangeStagedDiscard before you merge the branch.";
  - `ProposedChangeMerge`, the update of a proposed change to `merged`, and the merge flow of a
    proposed change: "A schema change is staged on branch '<branch>'. Apply it with
    SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard before you merge the
    proposed change."

  The staged change MUST stay staged after a forced load or mutation. *Verify:* each merge path is
  refused and takes no `force`; a refused merge of a proposed change leaves it `open`; a merge whose
  flow starts after a change was staged is refused; a load and each dropdown and enum mutation are
  refused without `force` and accepted with it; a load that changes nothing is accepted; no
  refusal holds the ID, author or time of the staged change.
- **FR-016**: A schema load from a Git repository sync MUST pass `force`, because no person takes
  part in a sync who could pass it. The sync loads its schema through the SDK's `schema.load`
  (`backend/infrahub/git/integrator.py:1215`), which takes no `force` argument today
  (`python_sdk/infrahub_sdk/schema/__init__.py:446` and `:1012`). So the SDK's `schema.load` MUST
  get a `force` argument, in a separate pull request on `opsmill/infrahub-sdk-python` that lands
  before the submodule pointer moves here. The same pull request MUST add `--force` to
  `infrahubctl schema load`, which passes it to `schema.load`, so a person or a pipeline that
  loads schemas with `infrahubctl` can force the load (owner, 2026-12-12). *Verify:* a repository
  sync on a branch with a staged change loads its schema, and the impact reads `out_of_date`;
  `infrahubctl schema load --force` on that branch loads its schema.
- **FR-017**: Merges into the branch, rebases and upgrades MUST NOT be refused, and a staged change
  on main MUST NOT refuse merges into main. *Verify:* merge another branch into a branch with a
  staged change.

#### The staged schema view, branch deletion and the IFC-3623 tasks

- **FR-018**: `staged=true` on `GET /api/schema`, `GET /api/schema/summary` and
  `GET /api/schema/{schema_kind}` MUST return the schema the staged change would produce. It MUST
  be built in memory with the `SchemaChangeApplier` and cached in each worker. Staging again MUST
  create a staged change with a new ID. On each request, the worker reads the branch's schema hash
  and the ID of its staged change from the database, and uses the cached schema only when both
  match the ones it was built from, so a load, a replacement or a discard on another worker is
  seen on the next request even when a message between workers is lost. Each worker keeps at most
  one cached schema per branch. A discard, a successful apply, staging again and the deletion of
  the branch MUST also clear the branch's cached schema in every API server and task worker,
  through a broadcast message (owner, 2026-12-12), so memory is freed without a later request. When the staged change is invalid (FR-009), the request MUST be
  refused with 422 and the invalid operations or the schema error. The parameter keeps the access rule of these endpoints, which accept
  anonymous sessions when anonymous read access is on. *Verify:* compare the response with the
  schema after an apply of the same change; read it as an anonymous session with anonymous read
  access on; replace the staged change through one worker and read the new schema through
  another; discard through one worker and find the other's cache entry gone with no request.
- **FR-019**: Deleting a branch MUST delete its staged change and its impact. *Verify:* a
  component test of branch deletion.
- **FR-020**: The pull request that adds the impact calculation MUST add a note to T083, T084, T088, T089 and T093 of
  `dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md` stating which parts this feature
  provides. *Verify:* read the file.

#### Recovering an apply that failed without a complete rollback, or whose worker stopped

- **FR-021**: An apply MUST follow the failure pattern of a merge
  (`dev/knowledge/backend/merge-failure-recovery.md`):
  - It MUST hold a lock of its branch for its whole run, whose holder names the worker, as the
    merge lock does.
  - The branch MUST take the status `APPLYING` when the apply starts, and take back its status from
    before the apply when the apply is applied, refused, or fails with a rollback that completed.
  - The branch MUST take the status `APPLY_FAILED` when the rollback of a failed update does not
    complete, set before the apply releases its locks, and when the worker of the apply stops, set
    by a detection task that runs every minute and once when the API server starts. The worker
    counts as stopped when the branch is still `APPLYING`, the grace period of a merge failure
    (`merge_failure_grace_period_seconds`) has passed since the worker asked for the lock, and the
    lock names a worker that is not active. Within the grace period the apply counts as running,
    because a worker that just started may not have reported its first heartbeat yet.
  - While the branch is `APPLYING` or `APPLY_FAILED`, every write on the branch MUST be refused,
    data changes included, and every schema load, Git sync and merge of the branch, forced or not.
    The refusal of `APPLY_FAILED` MUST name `infrahub recover apply <branch>`.
  - Stage, recalculate, apply and discard MUST also be refused while a lock of a stopped apply is
    held with no running application, with a message that names the wait and
    `infrahub recover apply <branch>`.

  A new subcommand `infrahub recover apply`, next to `infrahub recover merge`, MUST:
  - find the branches in `APPLY_FAILED`, and the branches still `APPLYING` whose lock names a worker
    that is not active, for the branch it is given, or for every branch when none is given;
  - recover a branch still `APPLYING` whose lock is absent only with `--force`;
  - show what it will do and ask for confirmation, unless `--yes` is passed;
  - refuse, without `--force`, while a migration record of the apply is `running`, because a
    migration workflow of the apply can still run on another worker; with `--force`, set that
    record to `failed`. A `waiting` record refuses nothing, because the recovery sets the step of
    the apply to `failed` first, and a migration workflow that starts later writes nothing;
  - roll back the writes made at the timestamp of the apply's update on its branch, and restore the
    branch's schema hash and `schema_changed_at`;
  - record the apply application and its step as `failed` with the text "The worker that ran the
    apply stopped before the apply ended.", and leave the schema change `staged`;
  - release the impact lock and the apply lock of the branch and the global schema lock when their
    holder is not an active worker, also for a branch with no running application;
  - return the branch to `OPEN` and lift the write block.

  Running it again with nothing to recover reports so and changes nothing. *Verify:* a manual test
  on a local stack (quickstart, section 8); component tests of the recovery of a branch in
  `APPLY_FAILED`, of a branch still `APPLYING`, and of the locks of a stopped worker; component
  tests of the detection and of the write block.

#### Events

- **FR-022**: Staging, a discard and a successful apply MUST each send an event, modelled on the
  events of a merge (owner, 2026-12-12):
  - `infrahub.schema_change.staged`, after a staged change is stored, including one that replaces
    an earlier one; not sent when the file changes nothing (FR-003);
  - `infrahub.schema_change.discarded`, after a discard deletes the staged change;
  - `infrahub.schema_change.applied`, after an apply succeeds, with the branch's `SchemaUpdatedEvent`
    sent as its child, as a merge sends `BranchMergedEvent` with its `SchemaUpdatedEvent`
    (`backend/infrahub/core/merge/post_merge.py:137-157`).

  Each event holds the branch name and the schema change ID; `applied` also holds the version and
  the schema hash. No event holds the operations or the impact, because events can be read
  anonymously when anonymous read access is on (`InfrahubEvent` is not in
  `QUERIES_REQUIRING_AUTHENTICATION`, `backend/infrahub/graphql/schema.py:82-91`). The account is in
  the event's metadata, as for every event. A refused or failed apply sends no event, as a refused
  or failed merge sends none. The events get GraphQL event types, so the event list shows the
  branch and the schema change. *Verify:* each action sends its event with these fields; the
  applied event is the parent of the `SchemaUpdatedEvent`; a refused apply and a staging that
  changes nothing send none.

### Key Entities *(include if feature involves data)*

- **Schema change** (existing, project B): a staged change is a schema change with the status
  `staged`. It becomes `applied` on a successful apply.
- **Impact, `SchemaChangeImpact`** (existing record, IFC-3623 work): gets the type `staged` and a
  calculation status. It may get a link to the staged schema change, if the link from a step to
  its schema change is not enough.
- **Step, planned migration record, validation record, failing node** (existing or planned in the
  IFC-3623 work): this feature writes them for the first time. Planned migration records get a list
  of counts, one entry per kind, with a node count and a deletion count.
- **Schema change application** (existing): an apply creates one, with a new application type
  next to `load`, `merge` and `rebase`. It stores the branch's `schema_changed_at` before the
  apply, which the recovery of FR-021 restores.
- **Staged schema**: built in memory on request and never stored.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For the same schema file on the same data, the pull request that adds the
  calculation reports the time of `POST /api/schema/check` on the commit before this work and the
  time of the impact calculation, broken down by part: the operation check, the planning, the
  validations, the migration counts and the writing of the impact. No threshold applies (owner,
  2026-12-12): the calculation runs the check's validations and more, so it is expected to take
  longer. It is measured in `backend/tests/benchmark/intensive/` at two node counts, with nodes
  the benchmark creates of the `models/base/` kinds, and on the large generated schema of SC-003
  with its nodes.
- **SC-002**: With no data or schema change between the calculation and the apply, the apply
  changes the same number of nodes per kind and deletes the same number of values as the impact
  lists, and refuses on exactly the constraints and failing nodes the impact lists.
- **SC-003**: With `staged=true`, the first call to `GET /api/schema` on a worker processes the
  schema once, and a repeated call from the same worker takes the same time as a call without it.
  The benchmark reports the absolute times of the first call; the owner decided on 2026-12-14 that
  a first call is not held to twice a call without `staged`, because it processes the whole
  schema, which a call without it does not. It is measured on three schemas: the core models alone; the core models plus
  `models/base/` and the `models/examples/` extensions that load over it (contract and peering
  manager); and a large schema that the benchmark generates, so the times are known at a size larger than any schema in
  this repository (owner, 2026-12-12). The pull request that adds `staged=true` reports the
  absolute times of the three.

## Assumptions

- This feature branches from `develop`, which holds the IFC-3623 work. It uses `plan_direction`,
  `SchemaConflictResolutions`, validation records, failing nodes and `FailingNodeViewFilter` from
  that work. So it depends on project F2 of the design document as well as on projects B and K,
  which the design document lists.
- This feature is built before project N. No Phase 8 code exists yet: there is no
  `backend/infrahub/core/schema_change/before_merge/`.
- The IFC-3623 work, this feature and project N ship in the same release. Schema change records
  are on `develop` and not on `stable`, so no release holds them yet, and no data migration is
  needed for the new record fields.
- The results of the second spike (staging, merge refusal, apply after a fix, discard) still hold
  on the current code.

### Out of scope

- Front-end work, and SDK methods and `infrahubctl` commands other than `force` on `schema.load`
  and `--force` on `infrahubctl schema load` (FR-016), including `infrahubctl schema load --stage`.
  The server command `infrahub recover apply` (FR-021) is in scope. The front-end project adds a
  `force` option to the dropdown and enum changes (owner, 2026-12-12). A merge takes no `force`
  (FR-015).
- An Integration Docker test (owner, 2026-12-12). The recovery of FR-021 is tested by hand on a
  local stack. If such a test is written later, it must not run on every pull request.
- Staging more than one schema change on a branch at once.
- The impact of a merge on main's data, and everything else specific to project N: the
  `before_merge` type, freshness against changes on both branches, the run finder, and the merge's
  use of the stored result.
- Progress of the migrations of an apply (project C1).
- Warnings for deleted data in the response of a schema load
  ([IFC-3204](https://opsmill.atlassian.net/browse/IFC-3204)).
- Validation records that hold the fields, values and peers involved.
- Usage telemetry for staging, applies and discards (owner, 2026-12-12). The events of FR-022 let
  each deployment count its own use; OpsMill receives no count of it.

### Governance gates crossed (from `AGENTS.md`)

The owner accepted each gate crossed.

- **Database schema or migration changes**: new fields on records that no release holds yet, and
  perhaps an index. No data migration.
- **GraphQL schema modifications**: a query, three mutations (recalculate, apply, discard), the
  impact type, `force` arguments on the dropdown and enum mutations, and the GraphQL event type of
  the three events of FR-022 (owner, 2026-12-12). The REST API also changes: the staging endpoint, `staged=true` on three GET endpoints, and
  `force` on `POST /api/schema/load`. `schema/schema.graphql` and `schema/openapi.json` are
  regenerated.
- **Authentication or authorization changes**: no new permission, but new checks and
  registrations in the GraphQL permission checkers.

Not crossed: new dependencies, CI/CD workflow changes (the benchmarks go in
`backend/tests/benchmark/intensive/`), and edits to files installed from another repository.

### Constitution alignment

- **II, branch-safe by default**: merge behavior is specified: a merge ignores staged changes, and
  a merge of a branch with a staged change is refused until the change is applied or discarded. Discard, replacement and branch deletion
  permanently delete standalone records that branches do not version, as the impact replacement in
  the IFC-3623 work already does.
- **IV, test discipline**: no Integration Docker test, although the apply runs schema migrations
  (owner, 2026-12-12). The test of a stopped apply is manual, on a local stack.
- **V, query performance**: failing nodes are read in pages. SC-001 and SC-003 are the benchmarks.
- **VI, security and input boundaries**: every operation that writes needs authentication and the
  schema load permissions. Each read keeps the access rule of its endpoint: the staged schema
  change and its impact need an authenticated account, as `InfrahubSchemaChange` does today, and
  `staged=true` follows the schema read access, which accepts anonymous sessions when anonymous
  read access is on. Failing nodes are filtered by `view` permission.
- **VII, simplicity**: this feature builds the impact components for its own use only. Nothing is
  made general for project N in advance.
