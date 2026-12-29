# Feature Specification: Ordered schema changes at rebase, with their records and a rollback

**Feature Branch**: `ajtmccarty/ifc-3692-rebase`, based on `develop`

**Created**: 2026-12-21

**Status**: Draft

**Input**: The idea brief [idea-brief.md](idea-brief.md), written from the session of 2026-12-21
with the owner of [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692). Its sources are:

- Jira task [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692);
- the design document
  [INFP-719 Make schema migrations visible](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633),
  project F3;
- the specification of the merge, `dev/specs/ifc-3623-replay-migrations-on-merge/` (`spec.md`,
  "Out of scope"; `research.md`, R5 and R28; `contracts/internal-interfaces.md`);
- `dev/knowledge/backend/schema-change-merge.md`, `dev/knowledge/backend/merge-schema-checks.md`,
  `dev/knowledge/backend/schema-changes.md` and `dev/knowledge/backend/branch-status.md`;
- the related issues [IFC-3081](https://opsmill.atlassian.net/browse/IFC-3081),
  [IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121),
  [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697),
  [IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603),
  [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711),
  [IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712),
  [IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632),
  [IFC-3055](https://opsmill.atlassian.net/browse/IFC-3055) and
  [IFC-3491](https://opsmill.atlassian.net/browse/IFC-3491).

The requirements keep the numbers of the brief. The owner made the decisions of the brief in the
session of 2026-12-21. The decisions that this specification adds are listed under "Assumptions".
The owner made thirteen more decisions on 2026-12-22, in the review of the plan. [plan.md](plan.md)
lists them ("Decisions of the owner on 2026-12-22"), and this specification holds their result.

## Context

A schema owner rebases a branch so that the branch holds the current schema and data of the
default branch, and keeps its own changes. Today a rebase combines the schema loads of the branch
into one calculation. That calculation causes four problems:

- It loses the schema states between the loads of the branch
  ([IFC-3081](https://opsmill.atlassian.net/browse/IFC-3081)).
- It checks the schema changes that the default branch made after the branch was created against
  a combined schema that can hold the branch's older value, so the check can miss nodes that break
  a constraint, and can refuse a rebase that is valid
  ([IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121);
  `dev/knowledge/backend/merge-schema-checks.md`, "Limits").
- It fails with "Unable to find the field" after the default branch renamed a kind, an attribute
  or a relationship ([IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697)).
- It records nothing in the schema change history of the branch, so a reviewer cannot view what a
  rebase applied.

A rebase that fails after its first write also leaves the branch with a moved `branched_from` and
with some migrations applied.

This feature changes the rebase in three ways:

- A rebase applies the default branch's schema changes to the branch's nodes, and the branch's own
  schema changes to the nodes that the default branch gained. Each schema change is one step, with
  its own checks and migrations, as in a merge since
  [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623).
- The branch holds the record of its latest rebase as one application, with one step for each
  schema change that the rebase applied.
- A rebase that fails leaves the branch as it was before the rebase.

### The people who use this feature

- **Schema owner**: loads schema changes on a branch and rebases the branch. They need the rebased
  branch to hold the expected schema and data, and a failed rebase to leave a branch that they can
  still write to.
- **Reviewer**: reads the schema change history of a branch before merging it. They need to view
  what the latest rebase applied, step by step, and why a rebase was refused or rolled back.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Rebase a branch when the branch and the default branch both changed the schema (Priority: P1)

A schema owner rebases a branch that holds its own schema changes, after the default branch got
schema changes of its own. The branch receives the default branch's schema changes and keeps its
own. The schema owner and the reviewer then view the rebase in the schema change history of the
branch, with the migrations of each step.

**Why this priority**: This story replaces the combined calculation, which is the cause of
IFC-3081, IFC-3121 and IFC-3697 at rebase. The records of the rebase are what the reviewer reads.
The other stories depend on the steps that this story adds.

**Independent Test**: Rebase a branch with two schema loads onto a default branch that got two
schema loads and some new nodes after the branch's `branched_from`. Compare the schema and the
nodes of the branch with the expected result, then read the rebase's application through the
query `InfrahubSchemaChangeRebaseApplication`.

**Acceptance Scenarios**:

1. **Given** a branch with two schema loads, and two schema loads on the default branch after the
   branch's `branched_from`, **When** the schema owner rebases the branch, **Then**:
   - the query `InfrahubSchemaChangeRebaseApplication` returns one application of the type rebase,
     with four applied steps and the migrations of each step;
   - each node holds the values that the node table of FR-006 gives;
   - the branch is `OPEN`, and its `branched_from` is the time of the rebase.
2. **Given** a default branch that renamed a kind, an attribute or a relationship after the
   branch's `branched_from`, and a branch with no conflicting change, **When** the schema owner
   rebases the branch, **Then** the rebase succeeds, and the branch's nodes hold their values
   under the new name (FR-014).
3. **Given** a branch with schema changes and a default branch with none after `branched_from`,
   **When** the schema owner rebases the branch, **Then** the stored schema of the branch is
   identical to the stored schema before the rebase, the IDs of its elements included (FR-005).
4. **Given** a default branch with schema changes after `branched_from` and a branch with no
   schema change of its own, **When** the schema owner rebases the branch, **Then** the
   application of the rebase lists one step for each of the default branch's schema changes, and
   the nodes that the branch created or changed hold their values in the default branch's schema.
5. **Given** a branch and a default branch that changed the same schema property, for example
   the label of an attribute, **When** the schema owner rebases the branch, **Then** (FR-003):
   - with the default branch selected for the conflict, or with no selection, the rebase is
     refused before any write, and the branch is unchanged;
   - after the schema owner loads the default branch's value on the branch, the rebase is
     accepted, and the default branch keeps its own value after a merge;
   - with the branch selected for the conflict, the rebase is accepted, the branch keeps its own
     value, and the default branch holds the branch's value after a merge.
6. **Given** one of the cases of FR-004, for example an attribute that both sides renamed,
   **When** the schema owner rebases the branch, **Then** the rebase is refused before any write,
   the error names the element and what the schema owner does next, and the branch is unchanged.
7. **Given** a default branch that added a constraint after `branched_from`, and a node that the
   branch created or changed that breaks the constraint, **When** the schema owner rebases the
   branch, **Then** the rebase is refused before any write, and the refusal names the constraint,
   the element and the number of failing nodes (FR-013).

---

### User Story 2 - A rebase that fails leaves the branch as it was (Priority: P2)

A schema owner rebases a branch, and one step of the rebase fails. The branch returns to the data,
the schema, the `branched_from` and the status that it had before the rebase, and the schema owner
can write to the branch again. The schema change history shows that the rebase was rolled back.

**Why this priority**: A rebase with several steps has more points of failure than today's
rebase. Without the rollback, a failure leaves a branch that holds part of the rebase, which the
schema owner cannot repair. The story needs the steps of User Story 1.

**Independent Test**: Rebase the branch of User Story 1 with a failure injected in the migration
of one step. Compare the branch after the rollback with the branch before the rebase, then write a
node on the branch.

**Acceptance Scenarios**:

1. **Given** the branch of User Story 1, **When** a step of the rebase fails in a migration,
   **Then**:
   - the branch has the data, the schema, the `branched_from` and the status that it had before
     the rebase;
   - the application of the rebase has the status `rolled_back`;
   - the schema owner can write to the branch.
2. **Given** a rebase that stopped without rolling back, for example because the task worker was
   stopped, **When** the schema owner rebases the branch again, or the recurring merge watcher
   runs, **Then** the stopped rebase is ended first: it is rolled back, or finished when all its
   steps were applied. A new rebase starts from the branch that this leaves.
3. **Given** a rebase that is running, **When** a user writes data to the branch, loads a schema
   on the branch, rebases the branch a second time or deletes the branch, **Then** each request is
   refused (FR-009).
4. **Given** two failed rebases of a branch followed by one successful rebase, **When** the
   reviewer reads the rebase application of the branch, **Then** the branch holds one application
   of the type rebase, the successful one. After one more rebase that is rolled back, the branch
   holds only the rolled-back application (FR-007).

---

### User Story 3 - Rebase a branch that was open at the upgrade (Priority: P3)

After an upgrade of Infrahub, a schema owner rebases a branch that was created before the upgrade.
The branch and the default branch both loaded schemas before the upgrade, when schema changes were
not stored. The rebase builds the schema changes that are missing and applies them as steps, so
the branch ends in the same state as a branch created after the upgrade. A later merge applies
only the branch's own schema changes to the default branch.

**Why this priority**: The case happens once for each branch that is open at the upgrade to the
release that holds this feature. It needs the steps of User Story 1 and the rollback of User
Story 2.

**Independent Test**: Rebase a branch with the status `NEED_UPGRADE_REBASE` whose schema, and the
default branch's schema, changed before the upgrade. Read the rebase's application, then merge the
branch and read the steps of the merge.

**Acceptance Scenarios**:

1. **Given** a branch created before the upgrade, with schema loads on the branch and on the
   default branch before the upgrade, **When** the schema owner rebases the branch, **Then** the
   rebase applies, in this order: the schema changes built for the default branch, the schema
   change of the core schema update, the default branch's stored schema changes, and the schema
   changes built for the branch. The update of the branch's graph version then runs as today.
2. **Given** the rebased branch of scenario 1, **When** the reviewer merges the branch, **Then**
   the merge plans steps only for the branch's own built schema changes.
3. **Given** a default branch whose changes before the upgrade cannot be stated as one or two
   schema changes, for example two attributes that exchanged their names, **When** the schema
   owner rebases the branch, **Then** the rebase is refused before any write, and the error tells
   the schema owner to make the branch's changes again on a new branch (FR-010).

---

### Edge Cases

- A rebase with no schema change on either side has no step. It creates no application. It moves
  the branch's edges in batches and stores their start times, as every rebase does, so that a
  move that stops part way is restored (owner, 2026-12-22). It takes longer than today's rebase
  and has no limit from the memory of one transaction (SC-008).
- A schema change of the branch that is left with no operation, because a rule of the plan left
  out every operation, is removed from the schema change history of the branch.
- The branch has a schema conflict with no selection. The rebase is refused, with today's error
  for a conflict: it tells the schema owner to resolve the conflict in favour of the branch, in a
  proposed change or with the `ResolveDiffConflict` mutation, or to make both branches agree
  (FR-003).
- The branch changed the kind of an attribute, and the default branch changed the value of that
  attribute on a node that existed at `branched_from`. The diff reports a data conflict on the
  value (run 1), so the rule for data conflicts applies: the rebase is refused until the conflict
  is resolved in favour of the branch, or until the data is updated so that both branches agree
  (FR-003). A rebase keeps the branch's edges, so it cannot apply a selection in favour of the
  default branch (`dev/knowledge/backend/diff-conflicts.md`). This is the rule on this branch, on
  `develop` and on `stable`.
- A node that existed on the default branch at `branched_from` and that the branch changed
  receives the default branch's steps, as a node that the branch created does. The node set holds
  nodes and not edges, as in a merge. Run 2 shows that a migration then changes nothing on the
  part of the node that already has the new form, and migrates what the branch wrote, when the
  default branch's migration kept the vertex that the branch's edges are attached to. It does not
  reach the branch's edges when the migration replaced that vertex, which a rename of an attribute
  and a rename of a kind do. FR-004 refuses both cases, for a rename that the default branch made.
- The branch renamed an attribute, and the default branch changed the value of that attribute on a
  node that existed at `branched_from`. The diff holds a conflict on the value under the old name of
  the attribute (run 1), so the rule for data conflicts applies (FR-003). With the branch selected,
  the rebase is accepted and the branch reads its own value under the new name. Otherwise the rebase
  is refused with the error for a conflict. A merge refuses this case whatever the selection.
- The default branch removed an attribute, and the branch changed the value of that attribute on a
  node that existed at `branched_from`. The rebase is refused before any write, whether or not the
  branch is selected for the conflict: the diff holds a conflict on the value in which the default
  branch's side is a removal, so the rule "every other conflict" of FR-003 applies (run 5). Run 2
  moved the branch without the conflict rule, which is why it left the branch's value edge open on
  the removed attribute. A rebase therefore never leaves that edge.
- The default branch removed a kind, and the branch changed a node of that kind. The rebase is
  refused before any write, because the diff holds a conflict on the node (FR-004). Today this
  holds for a kind with no relationship. For a kind that has a relationship with a peer, today's
  rebase and today's merge both stop with `Unable to find the schema '<kind>' in the registry`,
  raised by the update of the branch's diff (run 2, second part).
- A step fails while the rollback of an earlier stopped rebase of the same branch is running. The
  branch stays `NEED_REBASE`, and the next rebase or the next run of the watcher rolls back again
  (FR-009).
- A rebase stops after its last step and before the branch is `OPEN`. Its application reads
  `applied` and the branch reads `NEED_REBASE`. The next rebase or the watcher finishes it: it
  removes the stored start times and sets `OPEN`. It does not roll back (FR-009).
- A user deletes a branch that was rebased and that has no schema change of its own. Every record
  of its rebases is deleted (FR-012).
- The default branch gets a new schema change while a rebase runs. The rebase applies the schema
  changes that the default branch held at the rebase time. The branch receives the later one at
  its next rebase.

## Requirements *(mandatory)*

In the requirements, "the default branch's steps" are the steps that apply the default branch's
schema changes to the branch, and "the branch's steps" are the steps that apply the branch's own
schema changes.

### Functional Requirements

#### The plan

- **FR-001, two directions.** A rebase MUST plan two directions, as a merge does: the default
  branch's schema changes applied to the branch's schema with the branch's names, and the branch's
  schema changes applied to the default branch's schema with the default branch's names. Each
  direction is in version order, and each schema change is one step with its own timestamp.
  - Why not one chain of steps: a node created on the branch already holds the branch's final
    names, so a step of the default branch that is planned against a schema from before the
    branch's renames would not find its fields.
  - This differs from `contracts/internal-interfaces.md` of IFC-3623, which says that the rebase
    plans one direction.
  - Verify: acceptance scenario 1 of User Story 1.
- **FR-002, plan before any write.** The plan MUST be complete before any write, and the rebase
  MUST be refused on any refusal that the rules of the merge's plan give
  (`dev/knowledge/backend/schema-change-merge.md`, "The plan"). Verify: one test for each refusal,
  each leaving the branch unchanged.
- **FR-003, conflicts.** A rebase MUST apply one rule to every conflict of the diff, whether the
  conflict is on data or on a schema property. The rule is today's
  (`dev/knowledge/backend/diff-conflicts.md`):
  - A conflict on an attribute, where the default branch's side is not a removal, lets the rebase
    through only when it is resolved in favour of the branch.
  - The same conflict with no selection, or resolved in favour of the default branch, refuses the
    rebase before any write. The error is today's: it tells the user to resolve the conflict in
    favour of the branch, or to make both branches agree. For a schema property, the user makes
    both branches agree by loading the default branch's value on the branch.
  - Every other conflict refuses the rebase until both branches agree.
  - A rebase leaves out no operation of the branch because of a conflict. When a conflict is
    resolved in favour of the branch, the default branch's operation on that property is left out
    of its step, and the step records it as left out because of the conflict, as the plan of a
    merge does with the same selection (owner, 2026-12-22). Otherwise the default branch's step
    would validate and migrate the branch's nodes for a value that the branch does not keep. The
    operations that a rule of the plan leaves out are not affected.
  - Decided by the owner on 2026-12-22. It replaces the rule of the brief, in which a rebase
    accepted a schema conflict resolved in favour of either side.
  - Today's rebase already applies this rule to every conflict of the diff, with no separate rule
    for a schema property (`rebase_branch`). It was run for data conflicts (run 1, and
    `backend/tests/component/core/test_branch_rebase.py`), and not for a schema conflict.
  - Verify: acceptance scenario 5 of User Story 1, with one test for a schema conflict in each
    state: no selection, the default branch selected, the branch selected.
- **FR-004, refusals before any write.** A rebase MUST be refused before any write in the cases
  below. The error names the element, both names and the nodes, where the merge's error for the
  same case does.
  - Both sides renamed the same element, as the merge refuses it.
  - The default branch renamed an attribute or a relationship, and the branch changed its value or
    its peers on a node that the branch did not create. The rebase is refused whatever the
    selection, because the value of the branch would stay on the old attribute, and the branch would
    read the value of the default branch (run 2). The error gives these steps: set the value on the
    branch back to its value when the branch was created, rebase the branch, then set the value
    again under the new name. The merge refuses the same case with the same text (owner, 2026-12-25).
  - The opposite direction is not a case of FR-004: the branch renamed an attribute, and the default
    branch changed its value on a node. The merge refuses it. A rebase follows the conflict rule of
    FR-003 (owner, 2026-12-25): it is accepted when the conflict on the value is resolved in favour of
    the branch, and refused otherwise with the error of FR-003. The branch then reads its own value
    under the new name (run 1), and a merge of the rebased branch gives that value to the default
    branch.
  - For a relationship that the branch renamed and whose peer the default branch changed, the rebase
    gives no refusal for the rename either. A conflict on a relationship refuses the rebase whatever
    the selection (FR-003, "every other conflict"). When the diff holds no conflict, the rebase is
    accepted, as the merge is, unless a validation refuses it (FR-013).
    - Run on 2026-12-25, for a relationship of cardinality one: the diff held no conflict. The rebase
      and the merge were accepted when only the default branch changed the peer, and the branch then
      read the peer of the default branch. Both were refused by the validation of the number of peers
      when both sides changed the peer.
    - Not verified: a relationship of cardinality many, and a diff that holds a conflict on a
      relationship that the branch renamed.
  - One side renamed a kind, and the other side changed nodes of that kind in a way that the merge
    refuses.
  - The branch renamed a kind, and the default branch added a reference to that kind.
  - The default branch renamed a kind, and the branch changed the peers of a node of that kind
    that existed at `branched_from`. The merge accepts this case, because the graph merge applies
    the branch's change to the node. In a rebase the branch's relationship edges stay on the
    node's vertex from before the rename, and the branch reads the relationship as empty (run 2).
    Run 2 found this case, and the owner confirmed the refusal on 2026-12-22.
  - The default branch removed a kind, and the branch changed a node of that kind. The refusal is
    the one for a data conflict on the node, and it tells the user to update the data so that both
    branches agree. It MUST be given whether or not the kind has relationships (owner, 2026-12-22;
    run 2, second part). Today the update of the diff raises an error when the kind has
    relationships. The fix of that update is part of this feature (owner, 2026-12-22), and it also
    changes what a merge does in the same case.

  Verify: one test for each case and each direction.

#### The steps

- **FR-005, the branch keeps its stored schema.** The rebase MUST move the branch's schema edges
  with its data edges, as today. Each of the branch's steps writes the schema differences that its
  operations cause, at the step's timestamp, then runs its migrations at that timestamp. No schema
  change of the branch is removed and created again.
  - A step writes a difference only where the plan changed something: an operation that a rule
    left out, or a path such as `human_friendly_id` that names a field that the default branch
    renamed.
  - Verify: acceptance scenario 3 of User Story 1.
- **FR-006, the nodes that each step migrates.** Both sets of nodes MUST be resolved before
  `branched_from` moves, because after the move every edge of the branch starts at the rebase
  time, and the two sets can no longer be told apart.

  | Node | Form before the rebase | Steps that migrate it |
  | --- | --- | --- |
  | Created on the branch | The branch's schema | The default branch's steps |
  | On the default branch at `branched_from`, changed on the branch | The default branch's schema, with the branch's edges for the changed fields | The default branch's steps |
  | Created on the default branch or the global branch after `branched_from` | The default branch's schema | The branch's steps |
  | On the default branch at `branched_from`, changed only on the default branch | The default branch's schema, plus what the branch's loads already migrated | None |
  | Changed on neither side | Unchanged | None |

  A set holds nodes, not edges. A step runs its migrations on every node of its set, and a
  migration changes nothing on a node that already has the new form, as in a merge (owner,
  2026-12-22; run 2).

  A relationship removal, and a migration of branch-local or branch-agnostic data, run on every
  node, as in a merge. Verify: SC-004.
- **FR-013, validated data.** Before any write:
  - each of the branch's steps MUST be validated against the default branch's current data and the
    branch's data, on every node of the kind;
  - the constraints that the default branch's steps add MUST be validated on the nodes that the
    branch created or changed, against the final schema.

  After the last step, the difference between the default branch's schema at the earlier
  `branched_from` and the branch's schema MUST be validated on every node of the branch, as the
  final check of a merge does on the default branch. A validation that does not pass rolls the
  rebase back. The validations before any write cannot find a node of the branch that breaks a
  constraint of a kind, an attribute or a relationship that the default branch renamed, because the
  node holds the previous name until the steps migrate it.

  Verify: SC-001.
- **FR-014, rename on the default branch.** A rebase after the default branch renamed a kind, an
  attribute or a relationship MUST succeed for a branch with no conflicting change. This replaces
  [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697). Verify: the tests listed for IFC-3697
  in `dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md`, "Follow-up: the rebase after a
  rename".
- **FR-011, the combined calculation is removed.** Today's three-way calculation MUST be removed
  from the rebase. Verify: the tests of the three user stories pass with the calculation deleted
  from the rebase.

#### Two defects of a schema load on a branch that this feature fixes

Both defects happen on a branch before any rebase, on a node that existed on the default branch
when the branch was created (run 1). The tests of SC-004 read such nodes.

- **FR-015, the value of an attribute whose kind the branch changed.** A read of a node on a
  branch MUST return the value of an attribute after the branch changed the kind of the attribute.
  Today the node manager and the GraphQL API return no value. The stored edges are correct, and
  the read of the attributes of a node does not use the status of an edge to choose between two
  edges of the branch that start at the same time. In scope by the owner's decision of 2026-12-22.
  Verify: after a change from Text to TextArea on a branch, the node manager and a GraphQL query
  return the value that the node had before the change.
- **FR-016, a rename on the branch after a value change on the branch.** After a branch changed
  the value of an attribute and then renamed the attribute, the renamed attribute MUST hold one
  value on the branch: the value that the branch set. Today it holds two active values, the
  branch's and the default branch's, and reads return the default branch's value.
  - The owner proposed on 2026-12-22 that the rename selects only the latest value edge, and said
    that the fix may belong to this work. The fix is not tested.
  - Whether the same happens for the other properties of an attribute (protected flag, owner,
    source) was not run.
  - Two searches of the open IFC issues on 2026-12-22 found no issue for this defect.
  - Verify: after a value change and then a rename on a branch, the renamed attribute has one
    active value edge on the branch, and the node manager and a GraphQL query return the branch's
    value.

#### The records

- **FR-007, the application of a rebase.** A rebase that has at least one step MUST record one
  application of the type rebase, with its steps, their migrations and its validations.
  - A branch keeps at most one application of a rebase: the latest, whatever its status (owner,
    2026-12-22). A successful rebase applies schema changes that the default branch's history and
    the branch's own schema changes already hold, so keeping each one would repeat them.
  - Each rebase removes the application of the earlier rebase of the branch when it starts, after
    it has ended a stopped rebase. This also holds for a rebase that ends with no step.
  - A merge does not read the application of a rebase.
  - Verify: acceptance scenario 4 of User Story 2.
- **FR-012, branch deletion.** Deleting a branch MUST delete every record of its rebases: each
  application of a rebase, its steps, their migration records and validation records, and the
  validation records attached to the application. Verify: SC-007.

#### A failed rebase

- **FR-008, rollback.** A failed rebase MUST roll back:
  - the writes of its steps on the branch and on the global branch;
  - the start times that the graph rebase moved on the branch's edges;
  - `branched_from`;
  - the status of the branch.

  Rules of the rollback:
  - It leaves in place the edges that the branch closed before the rebase, which hold the earlier
    values of fields that the branch changed more than once. A rebase deletes them only after its
    last step succeeded (plan, 2026-12-22: the move runs in batches, and a deletion cannot be
    undone).
  - The changes to the stored schema change records (moved names, removed operations, new
    versions) are written only after the last step succeeds, so a rollback has none to undo.
  - The update of the branch's graph version runs after the application closes, and keeps today's
    behaviour when it fails.
  - Verify: SC-003.
- **FR-009, write block.** The branch MUST have the status `NEED_REBASE` from the start of a
  rebase, before the plan is read, until the rebase succeeds, is refused or is rolled back.
  - A successful rebase sets `OPEN`. A refused or rolled-back rebase returns the branch to the
    status that it had before, which can be `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`.
  - A successful rebase sets `OPEN` only after the stored start times are removed from the
    branch's edges, because a merge copies every property of a branch edge to the default branch.
  - A second rebase is refused while a rebase of the branch runs. A deletion of the branch, a merge
    of the branch and a merge of a proposed change from the branch are refused while a rebase of the
    branch runs, and after one stopped, until it is ended.
  - A rebase is refused while an apply of a staged schema change of the branch runs, and after one
    stopped, until it is ended.
  - A rebase that stopped leaves the branch `NEED_REBASE`. What ends it depends on its
    application: `running` is rolled back, and `applied` is finished. With no application, the rebase is
    finished when `branched_from` had moved. Otherwise the start times of the edges and the status are
    restored.
  - A finished rebase that had stopped sets `NEED_UPGRADE_REBASE`, not `OPEN`, on a branch that had that
    status before, because the update of the branch's graph version has not run.
  - A stopped rebase is ended by the next rebase of the branch, and by the recurring merge watcher
    when no user rebases the branch again (owner, 2026-12-22).
  - The write block reaches each API worker as `NEED_REBASE` does today: through the refresh of
    the branches. An API worker that has not handled the refresh yet accepts a write on the
    branch, and a write later than the rebase time is not migrated by the default branch's steps.
    A block that every worker reads at once is out of scope (owner, 2026-12-22).
  - Verify: a data write, a schema load, a rebase, a deletion and a merge during a paused rebase are
    each refused; a rebase after a stopped rebase succeeds; the watcher ends a stopped rebase in each
    of the three states.

#### A branch that was open at the upgrade

- **FR-010, upgrade.** For a branch whose `branched_from` is before the upgrade, the rebase MUST
  build the schema changes that are not stored, from the difference between two schemas: one or
  two for the default branch's changes between `branched_from` and the upgrade, and one or two for
  the branch's own changes.
  - Step order: the schema changes built for the default branch, the schema change of the core
    schema update (validated as the core schema update validates it), the default branch's stored
    schema changes, the schema changes built for the branch.
  - The schema changes built for the default branch belong to the application of the rebase only.
    No read of the applied schema changes of a branch returns them, so a merge, a later rebase and
    the branch's list of schema changes never read them. They are deleted with the application.
  - The schema changes built for the branch are applied schema changes of the branch with the
    source `upgrade`. They are built before the rebase, so that they hold only what the branch
    changed.
  - When the default branch's changes cannot be stated as one or two schema changes, the rebase is
    refused before any write, and the error tells the user to make the branch's changes again on a
    new branch. The three known cases: an attribute takes the name that another attribute had, two
    attributes exchange their names, and a kind takes the name that another kind had.
  - Verify: User Story 3.

### Key Entities

- **Schema change**, **schema change application**, **step**, **migration record** and
  **validation record**: existing. The application type rebase exists, and nothing writes it
  today. Its description in the GraphQL schema reads "No application has this type yet."
- **Schema change built for the default branch at an upgrade rebase** (FR-010): a new variant of
  the schema change record, owned by one application of a rebase. It is not an applied schema
  change of any branch.
- **Start time of an edge before the rebase**: new. A value that each edge that a rebase moved holds
  only until the rebase ends, so that a rollback can restore the edge.
- **Branch status `NEED_REBASE`**: existing. Its new use is to refuse writes to a branch while a
  rebase of the branch runs.
- **Start of a rebase and status before it**: new. Two values that the branch holds from the start
  of a rebase until it ends, so that a stopped rebase can be told apart from a branch that needs a
  rebase, and the status can be restored.

The step is the smallest unit that is applied, given a timestamp and rolled back, as in a merge.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The steps to reproduce [IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121)
  give the result that the ticket expects. In addition, one test for each of the three rebase
  limits in `dev/knowledge/backend/merge-schema-checks.md` ("Limits") passes, and each of the
  three fails on today's rebase.
  - The ticket's own example already passes on today's rebase
    (`backend/tests/integration/schema_lifecycle/test_schema_validator_rebase.py`,
    `test_step_01_attr_regex_add_rebase_failure`), so it is not enough alone.
- **SC-002**: After a rebase that applied at least one schema change, the query
  `InfrahubSchemaChangeRebaseApplication` returns its application, with one step for each schema
  change applied and the migrations of each step, until the next rebase of the branch starts.
- **SC-003**: For a failure injected at each step position of a four-step rebase, the data, the
  schema, the `branched_from` and the status of the branch after the rollback equal those before
  the rebase, the edges that the branch closed before the rebase included.
- **SC-004**: For each migration type and each node row of FR-006, a rebase test asserts whether
  the migration ran on the node and what the node holds afterwards.
- **SC-005**: For each scenario of the test set that rebases and then merges, the merge is
  accepted and the default branch holds the expected values. This includes both accepted cases of
  acceptance scenario 5 of User Story 1.
- **SC-006**: Every refusal of a rebase leaves the data, the schema, the `branched_from` and the
  status of the branch unchanged, and names what the user does next.
- **SC-007**: After the deletion of a branch that was rebased, no record of its rebases is left.
  This includes a branch with no schema change of its own.
- **SC-008**: A rebase with no schema change on either side creates no application, leaves no
  stored start time on an edge, and succeeds at 400,000 edges on the branch, where today's rebase
  fails in the test container (run 4). Its time is measured beside today's at the sizes of run 4
  ([plan.md](plan.md), "PR 3").
  This criterion said "takes no longer than today" until the owner decided on 2026-12-22 that
  every rebase moves the edges in batches.

## Assumptions

From the brief:

- IFC-3692 ships in the same release as IFC-3623 (owner, 2026-12-21). IFC-3697 and IFC-3121 are
  closed when IFC-3692 merges.
- `NEED_REBASE` already refuses data writes and schema loads on a branch
  (`dev/knowledge/backend/branch-status.md`). `NEED_UPGRADE_REBASE` does not, so an upgrade rebase
  also sets `NEED_REBASE` while it runs.

Added by this specification, because the brief does not state them:

- The default branch's steps run first, then the branch's steps. The brief gives this order for
  an upgrade rebase (FR-010), and a merge uses it.
- A rebase that is refused before any write, by FR-002, FR-004 or FR-013, records an application
  with the status `refused`, its planned steps and the refusal text, as a refused merge does. It
  counts as a rebase that did not succeed for FR-007. A rebase refused for a conflict of the diff
  (FR-003, and the removed kind of FR-004) records a refused application in the same way, because
  the rebase uses the gate of the merge, which records every refusal (plan, 2026-12-22). This
  replaces "records nothing, as today".
- The statuses of the steps of a rolled-back application follow the merge: a step that ran reads
  `rolled_back`, the step that failed reads `failed`, and a step that did not start reads
  `not_reached`.
- The reviewer reads the application of a rebase through a new query,
  `InfrahubSchemaChangeRebaseApplication(branch: String!)`, which returns the latest rebase
  application of a branch, or null (owner, 2026-12-22). The existing history reaches an
  application only through a schema change of the branch of the request, so it cannot return the
  rebase of a branch that has no schema change of its own.
- The permission to rebase a branch, the events that a rebase sends and the tasks that it starts
  after it succeeds do not change.

## Runs made for this specification

The brief lists four runs that the specification must make. Each was made on 2026-12-21 as
component tests on the code of this branch, which call the rebase with its migrations run in the
same process. The test files are local and are not committed. Each result below is what a test
asserts, unless it is marked as not verified.

### Run 1: one side renamed or changed the kind of an attribute, and the other side changed its value

Test file: `backend/tests/component/core/test_local_ifc3692_rebase_data_conflict.py`.

The node existed on the default branch at `branched_from`, with the value `red`. The default branch
then set the value to `blue`.

- The branch renamed the attribute `color` to `paint`:
  - The diff holds one conflict, on the value of the attribute under its old name `color`. The
    default branch's side reads "updated" with `blue`, and the branch's side reads "removed". The
    diff holds no conflict on the node.
  - Today's rebase is refused before any write, with the text for conflicts that are not resolved
    in favour of the branch.
  - When the conflict is resolved in favour of the branch, today's rebase completes. The branch
    reads `paint` = `red`, and the default branch reads `color` = `blue`. The default branch's
    value does not reach the branch.
  - The result is the same when the branch also changed the value after the rename.
- The branch changed the kind of the attribute from Text to TextArea:
  - The diff holds the same conflict, and today's rebase is refused with the same text.
  - When the conflict is resolved in favour of the branch, today's rebase completes.

What this changes in the specification:

- The diff holds a conflict on the renamed attribute when the branch renamed it and the default
  branch changed its value. The merge's rule for this direction reads that conflict and refuses the
  merge whatever the selection.
- A rebase does not apply that rule of the merge. It applies the conflict rule of FR-003, so a
  selection in favour of the branch lets the rebase complete, as it does today (FR-004).
- The kind change is an ordinary data conflict, as the brief expected (see "Edge Cases").

Two observations of defects of a schema load on a branch, which FR-015 and FR-016 now cover. Both
happen on the branch before any rebase, and both were run again in `backend/tests/component/core/test_local_ifc3692_branch_value_reads.py`,
which prints the stored edges and reads the node five times through the node manager and five
times through a GraphQL query.

- A kind change on the branch, from Text to TextArea: the stored edges are correct, and the read
  is wrong.
  - The branch holds two value edges for the attribute, written at the same time: an active edge
    to the value `red` stored as a large value, and a deleted edge to the indexed value `red`.
  - The node manager and the GraphQL query both return no value for the attribute, in every read.
  - The query that reads the attributes of a node orders the value edges by branch level and start
    time only. With the status added to that order, as the other reads have it, the same query
    returns `red` in every read.
- A value change on the branch, then a rename of the attribute on the branch: the stored edges are
  wrong.
  - Before the rename the branch reads `green`, the value that it set.
  - After the rename the new attribute holds two active value edges on the branch with the same
    start time, one to `red` (the default branch's value) and one to `green`. The value change
    wrote no deleted edge for `red` on the branch, and the rename copied the latest edge to each
    value.
  - The node manager and the GraphQL query both return `red` in every read, so the rename replaced
    the branch's value with the default branch's value. The value that the diff holds for the
    attribute differed between runs.
  - Adding the status to the order of the read does not change the result, because the two edges
    differ only in their value.

Not verified: whether `develop` and `stable` behave the same, and any change of kind other than
Text to TextArea.

### Run 3: where "Unable to find the field" comes from

Test file: `backend/tests/component/core/test_local_ifc3692_rebase_after_main_rename.py`.

- The error of [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) comes from the combined
  calculation, not from a read of the branch's stored schema. For a branch with no change of its
  own, after the default branch renamed an attribute or a relationship, today's rebase raises
  `Unable to find the field <new name>` while it calculates the validations of the combined
  schema. The combined schema still holds the old name, and the calculation looks up the new one.
- The error is raised before the graph rebase, so the branch is unchanged: `branched_from` has not
  moved, the status is `OPEN`, and the node reads its value under the old name.
- After the default branch renamed a kind that has no relationship and that no other kind names,
  today's rebase of a branch with no change completes.
- A read of the branch's stored schema after `branched_from` moves is a second, separate failure.
  When a path of the branch's schema names an attribute that the default branch renamed, the read
  raises an error of the schema validation, with a different text for each property
  (`human_friendly_id`, `display_label`, `display_labels`, `order_by` and
  `uniqueness_constraints` were run). The same read passes when the branch's schema holds no such
  path.
  - With the validation of the schema turned off, the read passes for `display_label`,
    `display_labels` and `order_by`, and still raises for `human_friendly_id` and
    `uniqueness_constraints`.
  - Today's rebase never reaches this read on such a branch, because it fails earlier with
    "Unable to find the field".

What this changes in the specification:

- Removing the combined calculation (FR-011) removes the cause of IFC-3697 for a branch with no
  conflicting change (FR-014).
- A branch whose own schema names a renamed field in a path cannot be read with validation
  between the move of `branched_from` and the step that rewrites the path (FR-005). This is added
  to "Points that the plan must settle".

Not verified: the rebase started by the GraphQL mutation with its events, the stored schema read
after a renamed relationship or kind, and a renamed kind that has relationships.

### Run 2: the default branch's migrations on a node that the branch changed and did not create

Test file:
`backend/tests/component/core/migrations/schema/test_local_ifc3692_main_migrations_after_rebase.py`,
18 cases.

Each case ran these steps in order: the branch changes the node; a schema file is loaded on the
default branch, with its migrations; the branch's diff is updated and the node set of the merge
for "the default branch's schema changes on the branch's nodes" is resolved (the node was in it);
the graph rebase moves the branch; the same migrations run on the branch at a later timestamp,
restricted to that node set. The branch made no schema change, so the planner was not run.

| Schema change of the default branch | What the branch changed on the node | Edges that the run changed | The node read on the branch | Result |
| --- | --- | --- | --- | --- |
| Attribute rename (`color` to `paint`) | `color` | None | `paint` holds the default branch's value. The branch's value stays on an open edge of the old attribute. | Wrong |
| Attribute rename | Another attribute | None | The branch's value is kept | Right |
| Attribute kind change (Text to TextArea) | That attribute | On the branch: one value edge closed, one created | The branch's value | Right |
| Attribute kind change | Another attribute | None | Both values are right | Right |
| Attribute added | An attribute, or a peer | None | The new attribute holds the default branch's value. The branch's change is kept. | Right |
| Attribute removed | That attribute | None | The attribute is gone. The branch's value edge stays open on the removed attribute. | Right for reads |
| Attribute removed | Another attribute | None | The branch's value is kept | Right |
| Kind rename | An attribute | None | The new kind, with the branch's value | Right |
| Kind rename | A peer | None | The relationship reads empty. The branch's relationship edges stay on the vertex of the old kind. | Wrong |
| Relationship removed | That peer | On the branch: two relationship edges and one property edge closed | The relationship is gone | Right |
| Relationship removed | An attribute | None | The branch's value is kept | Right |
| Kind removed | An attribute, or a peer | None | The node is not found. The branch's edges stay open. | The diff update raised an error before the rebase |
| Attribute set to read-only, on a profile | That attribute, or another one | None | The attribute is gone from the profile. The branch's edge stays open. | Right for reads |
| Uniqueness constraint changed, on a profile | An attribute | None | As the two cases above | Right for reads |

What the run shows:

- No edge of the default branch or of the global branch was written or changed in any case. Every
  edge whose start or end time equals the step's timestamp belongs to the branch. The default
  branch reads the node the same before and after.
- The migrations changed nothing in 16 of the 18 cases. After the graph rebase the branch reads
  the form that the default branch already migrated, and the migrations select what the branch
  reads.
- The migrations do not reach the branch's edges on a vertex that the default branch's migration
  replaced. This gives the two wrong results:
  - The attribute rename with a changed value is the case that FR-004 refuses. The refusal was
    not run here. This is not the defect of FR-016. There the rename ran on the branch and copied
    two values to the new attribute. Here the rename ran on the default branch, and the migration
    on the branch ran on no node: after the rebase the old attribute is no longer active on the
    branch, so the migration does not select it, and the branch's value stays on it.
  - For the kind rename with a changed peer, the read that the merge's rule uses returned no node,
    so that rule does not refuse the case. FR-004 adds it for the rebase.
- When the default branch removed a kind, the update of the branch's diff raised
  `SchemaNotFoundError: Unable to find the schema 'TestingGizmo' in the registry`, so the node set
  could not be resolved. See the second part of this run.

Not verified: a change of namespace and a change of inheritance (the same migration as the kind
rename), a change of `unique` or `optional` on an attribute, an attribute added to profiles,
templates, branch-agnostic and branch-local fields, and what a later diff or merge does with the
open edges that are left on a removed or replaced vertex. A relationship rename has no migration.

Second part, of 2026-12-22: today's rebase and today's merge after the default branch removed a
kind of a node that the branch changed. Test file:
`backend/tests/component/core/merge/test_local_ifc3692_removed_kind.py`.

| The removed kind | Today's rebase | Today's merge |
| --- | --- | --- |
| Has no relationship | Refused: "Update the data so that both branches agree on these conflicts", with the path of the node | Refused: "contains conflicts with the default branch" |
| Has a relationship, and the node has a peer | `SchemaNotFoundError: Unable to find the schema 'TestingWidget' in the registry` | The same error |

- In the four cases the branch is unchanged: its status is `OPEN`, `branched_from` has not moved,
  and the branch reads its own value.
- The error is raised by the update of the diff, in the step that sets the labels of the
  relationships. That step looks up the kind of each node of the default branch's side of the
  diff in the default branch's schema, which no longer holds the kind.

### Run 4: the time of the pass that removes the stored start times

Test file: `backend/tests/component/core/test_local_ifc3692_rebase_temporary_property_timing.py`.

The Neo4j test container had a heap of 1 GiB and a page cache of 512 MiB. The branch held nodes
of one kind with 25 edges each: 800 nodes created through the node API, and the others copied
from one of them by a seed statement. The branch held no closed edge. Each time is the median of
5 runs (10 for the third column, 3 for the two largest sizes). Another test session ran on the
same machine, so the times vary by about 20% between runs.

| Edges on the branch | Today's graph rebase | Graph rebase that also stores the start time | Removal in one transaction | Removal in batches of 10,000 |
| --- | --- | --- | --- | --- |
| 20,000 | 0.183 s | 0.237 s | 0.097 s | 0.104 s |
| 200,000 | 2.085 s | 2.611 s | 1.197 s | 1.352 s |
| 300,000 | 3.482 s | 4.416 s | 2.114 s | 2.045 s |
| 400,000 | Fails | Not run | 2.69 s (one run) | 2.70 s |
| 2,000,000 | Fails | Not run | Fails | 21.7 s (13.5 s in an earlier run) |

What the run shows:

- The time grows about linearly with the number of edges: from 20,000 to 200,000 edges, each pass
  took 11 to 13 times longer.
- Storing the start time adds 25% to 30% to the graph rebase. The removal pass takes 53% to 61%
  of the time of today's graph rebase.
- The removal in one transaction fails at 2,000,000 edges with a memory error of the transaction,
  and leaves every property in place. The removal in batches works at that size.
- Today's graph rebase fails in this container at 400,000 edges, with
  `MemoryPoolOutOfMemoryError` (the limit of `dbms.memory.transaction.total.max`, 716.8 MiB). This
  limit exists before this feature.

What this changes in the specification: the removal pass must run in batches, so it is not one
transaction, and a rebase can stop while some edges still hold the stored start time. This is
added to "Points that the plan must settle".

### Run 5: today's rebase after the default branch removed an attribute that the branch changed

Test file: `backend/tests/component/core/merge/test_local_ifc3692_removed_attribute.py`, run on
2026-12-22 on `develop`.

The node existed on the default branch at `branched_from`, with `color` = `red`. The branch set
`color` to `green`. The default branch then removed the attribute `color`.

- The diff holds one conflict, on `data/<node>/color/value`. The default branch's side reads
  "removed" and the branch's side reads "updated" with `green`. The conflict is marked resolvable.
- Today's rebase is refused before any write, with "Update the data so that both branches agree on
  these conflicts". The result is the same after the branch is selected for the conflict.
- After the refusal the branch is `OPEN`, and it reads `color` = `green`.

What this changes in the specification: the edge case of the removed attribute is a refusal, and
the rebase leaves no open edge on a removed attribute.

Not verified: the two profile cases of run 2 (an attribute set to read-only, and a changed
uniqueness constraint), where run 2 also left the branch's edge open.

## Constitution alignment

- **I, Schema-Driven Integrity**: every refusal happens before any write (FR-002, FR-004), and
  each step is validated before any write (FR-013).
- **II, Branch-Safe by Default**: the rollback covers the branch and the global branch (FR-008).
  A rebase followed by a merge is tested (SC-005).
- **IV, Test Discipline**: schema migrations require integration tests with the full stack, in
  addition to component and functional tests.
- **V, Query Performance**: the selection of the applications of a branch needs an index. The
  time of the pass that removes the stored start times is measured (run 4).
- **VII, Simplicity**: the rebase reuses the planner, the step runner and the two node scopes of
  the merge, and the rollback of a schema load. Resuming a failed rebase was dropped in favour of
  the rollback.

## Governance gates crossed

- Database change: yes.
  - An index on the branch of a schema change application. A new index is an "ask first" item in
    `backend/AGENTS.md`; IFC-3692 names this one. The property is renamed from `branch` to
    `target_branch`.
  - A temporary property on the edges of the branch (the start time before the rebase).
  - A mark on the schema changes that an application owns (FR-010).
  - Two properties on the `Branch` vertex: the start of the rebase and the status before it
    (approved by the owner on 2026-12-22).
- GraphQL schema: yes. The description of the application type rebase changes, and one query is
  added, `InfrahubSchemaChangeRebaseApplication` (approved by the owner on 2026-12-22). The field
  `branch` of `InfrahubSchemaChangeApplication` is renamed to `target_branch`, and `source_branch`
  is set for a rebase (proposed by the owner on 2026-12-22). The type is not in the GraphQL schema
  of `stable`.
- New dependency: none.
- CI/CD workflow change: none.
- Authentication or authorization change: none.

## Out of scope

- Moving the branch's relationship edges to the new vertex of a node whose kind the default branch
  renamed. FR-004 refuses that rebase (owner, 2026-12-22).
- Carrying a value to a renamed field ([IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603),
  [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711)).
- Keeping the other side's changes to the nodes of a renamed kind
  ([IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712)).
- Moving the default branch's reference to a kind that the branch renamed.
- [IFC-3055](https://opsmill.atlassian.net/browse/IFC-3055) as a separate task. It is no longer a
  dependency, because FR-008 covers the rollback.
- Resuming a failed rebase from its applied steps.
- A new branch status and a recovery command. The detection of a stopped rebase without an action
  of a user is in scope since 2026-12-22 (FR-009).
- A write block that every API worker reads at once. A separate Jira issue covers the locking of a
  rebase and a merge; its key is not known here.
- Keeping the application of each successful rebase (FR-007).
- More than two built schema changes for one side of an upgrade rebase.
- A time limit for a rebase that has steps.
- Front end and SDK. In the CLI, only the rebase of the branches by `infrahub upgrade` changes: the
  command writes a heartbeat, so that a running worker keeps its locks.

## Points that the plan must settle

[research.md](research.md) settles each point below, in the decision named "Point" with the same
order.

- After the graph rebase, every edge of the branch starts at the rebase time. The rollback must
  restore the start times, and its deletion by timestamp must delete none of these edges.
- How a running rebase is told apart from a stopped one is not decided. The rebase workflow has no
  concurrency limit today.
- How a step limits the schema differences that it writes to those that its own operations cause
  is not decided.
- After `branched_from` moves, a read of the branch's stored schema with validation fails when a
  path of that schema names a field that the default branch renamed (run 3). The plan must say
  which read the rebase uses between the move and the step that rewrites the path, or rewrite the
  path before that read.
- The default branch's migrations do not reach the branch's edges on a vertex that the migration
  replaced or removed (run 2). The plan must say what the rebase does with the edges that stay
  open on such a vertex, and must test a merge after such a rebase (SC-005).
- The update of the branch's diff raises an error when the default branch removed a kind that has
  relationships, and the branch changed a node of that kind (run 2, second part). FR-004 requires
  a refusal in this case, and the fix of the update is part of this feature. A merge has the same
  error, so the plan must test the merge of such a branch as well.
- The pass that removes the stored start times must run in batches (run 4), so a rebase can stop
  after it succeeded and before every edge is cleaned. The plan must say how the next rebase tells
  these edges apart from the edges of a stopped rebase.
- The pass of a rollback that restores the start times covers every edge of the branch, as the
  graph rebase does. Today's graph rebase runs in one transaction and fails on a memory limit at
  400,000 edges in the test container (run 4). The plan must say whether the passes that this
  feature adds have the same limit.
- The read of the attributes of a node has a second place that orders edges without their status:
  the choice of the edge between the node and the attribute. The plan must say whether FR-015
  changes it too.
- The existing parts that the brief names for reuse: the planner and the deciders of
  `backend/infrahub/core/schema_change/replay/`, `GraphRollbacker`, the node scopes and
  `MigrationScopeSelector` of `backend/infrahub/core/migrations/schema/node_scope.py`,
  `SchemaDifferenceOperationBuilder`, `RenamedFieldChangeDetector`,
  `RenamedKindNodeChangeDetector` and `KindReferenceDecider`.

## Changes this specification needs in other documents

Not made yet:

- The description of [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692) states three points
  that this specification replaces: a failed rebase is resumed, the graph rebase leaves out the
  schema vertices, and the steps form one chain.
- The F3 section of the
  [design document](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633)
  states the same three points, and lists a complete rollback of a rebase as out of scope.
- [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) and
  [IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121) do not say that IFC-3692 delivers
  them.
- [idea-brief.md](idea-brief.md) states the earlier rule for conflicts in its FR-003, its
  SC-005 and its user journey P1: a rebase accepts a schema conflict resolved in favour of either
  side. It also states "on the branch's edges" in the node table of its FR-006, and lists no
  requirement for FR-015 and FR-016.
- `dev/specs/ifc-3623-replay-migrations-on-merge/spec.md`, "Out of scope", moves this acceptance
  criterion to the rebase: "a branch rebased with a schema conflict resolved in favour of main,
  then merged, keeps main's value on main". With FR-003 that rebase is refused.
- `dev/specs/ifc-3623-replay-migrations-on-merge/spec.md`, "Out of scope", states that the next
  rebase after a failed rebase applies only the steps that are not recorded as applied.
  `contracts/internal-interfaces.md` of the same directory states one direction for the rebase.
- When the feature is implemented: `dev/knowledge/backend/schema-changes.md` ("What a rebase
  writes", and "`rebase` exists but no code writes it"), the three rebase limits of
  `dev/knowledge/backend/merge-schema-checks.md`, and the use of `NEED_REBASE` in
  `dev/knowledge/backend/branch-status.md`.
