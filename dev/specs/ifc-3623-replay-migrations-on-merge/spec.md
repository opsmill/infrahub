# Feature Specification: Ordered schema changes at merge, with their records and a before-merge result

**Feature Branch**: `ifc-3623-replay-migrations-on-merge`

**Created**: 2026-11-25

**Status**: Draft

**Input**: The idea brief `idea-brief-ifc-3623.md`, written from the interview of 2026-11-25 with
the owner of [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623). Its sources are:

- Jira task [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623), in the epic
  [IFC-3590](https://opsmill.atlassian.net/browse/IFC-3590);
- the design document
  [INFP-719 Make schema migrations visible](https://app.notion.com/p/402228b830258193b43ed097d965f633),
  project F2;
- the front-end design
  [INFP-719 Make schema migrations visible: front-end design](https://app.notion.com/p/41d228b83025811ab7a4e24180cf71b0)
  and its [decision log](https://app.notion.com/p/41d228b8302581a281ebfb12501c15aa);
- `dev/knowledge/backend/schema-changes.md`, `dev/knowledge/backend/schema-change-causes.md` and
  `dev/knowledge/backend/merge-schema-checks.md`;
- the specification of the link from each migration to the operation that caused it,
  `dev/specs/ifc-3614-migration-operation-link/spec.md`, which this branch is built on.

## Context

A reviewer merges a branch that holds several schema changes. Today the reviewer cannot view what
the merge will run on the default branch, or which nodes will refuse it. A refused merge gives one
error text. After the merge, nobody can view what it ran, step by step.

The stored records cannot show a merge today:

- A schema change application does not say what produced it. The front-end decision log labels
  applications "Run 1" and "Run 2" for this reason.
- Constraint validations are stored nowhere. A merge keeps only the violation text, in its error
  or in the Schema Integrity validator of the proposed change.
- The operations that a merge leaves out have no field.
- The default branch's schema changes that a merge runs on the branch's nodes have no record.
- Nothing orders or groups the applications of one merge.

A merge also combines the branch's schema loads into one calculation. The calculation loses the
states between the loads, and damages data when a branch uses a name again
([IFC-3081](https://opsmill.atlassian.net/browse/IFC-3081)).

This feature changes the merge and adds one stored result:

- A merge applies the branch's schema changes to the default branch in order, and records itself
  as one application with one step for each schema change.
- A before-merge result, stored for a branch, lists for each of the branch's schema changes the
  migrations it would run on the default branch and the validations that fail on the default
  branch's data.

The stored before-merge result, its request and its read moved to a following pull request, stacked
on this one (owner, 2026-12-07; tasks.md, Phase 8). Each statement of this specification on the
stored result, its calculation on request, its mark, its permissions and its locks (User Story 2,
FR-005, FR-014 to FR-017, SC-005 and SC-006) describes that pull request. Until it lands, the
merge runs the validations of each of the branch's schema changes itself, before any write, and
stores none of them. This pull request holds the record of an impact and its deletion rule, which
nothing writes yet.

The ordered application of schema changes at rebase is not part of this feature. A rebase keeps
today's combined calculation until a following task.

### The people who use this feature

- **Reviewer**: merges a proposed change. They need to view what the merge will run on the default
  branch and which nodes refuse it, before they merge.
- **Schema owner**: loads schema changes on a branch. They need to view what a merge ran, step by
  step, and to check that a data fix cleared a failing validation.
- **Front-end developer**: needs one response shape for a merge before it runs, while it runs and
  after it ends. The front-end design lists "the responses the views read" as not decided.

## Clarifications

### Session 2026-11-25

- Q: Applications stored on development databases since
  [IFC-3614](https://opsmill.atlassian.net/browse/IFC-3614) have one schema change and one timestamp
  each. Do they need converting? → A: No. The owner of IFC-3623 answered on 2026-11-25 that
  development databases are not a concern: the code is not released, so the record format can
  change without a conversion.
- Q: Does any validator's message hold something specific to the node, such as the duplicated
  value of a uniqueness check, that the node ID does not give? → A: Yes. The validators were read
  on 2026-11-25 ([research.md](research.md), R12).
  - Most messages add the offending value or the ID of a peer, which a viewer can also read on the
    node.
  - The number pool validators report the number pool as the failing node, and their message holds
    the reason, which the validator name, the field and the node ID do not give.

  So a validation record stores a short detail text for each stored failing node (FR-010). This
  replaces the brief's assumption that no message is stored. The full message is not stored,
  because it holds the display label of the node.
- Q: The skip rule of the design document does not state the case where the branch only removes an
  element that the default branch already removed. What does the merge do? → A: It leaves the
  removal out, with the reason "already removed on the default branch", and continues (FR-006).
- Q: Is a merge that is refused before any write a failed merge for the retention rule? → A: Yes
  (FR-011).

### Session 2026-11-26

The critique of 2026-11-25
([critiques/critique-20261125-2320.md](critiques/critique-20261125-2320.md)) raised these points.
The owner of IFC-3623 answered each one.

- Q: A branch sets `max_length: 10` on `name`, then `max_length: 50`, and holds a 30-character
  name. Checking every constraint of every step refuses the merge for ever. Which constraints does
  a step validate? → A: A step does not validate a constraint that a later schema change of the
  same branch replaces. After the last step, the merge validates the whole difference once, on
  every node, and rolls back on a failure (FR-003, FR-015). The session of 2026-12-01 moves the
  validation of each step to the before-merge result.
- Q: The default branch renames `model` to `hw_model`. The branch had changed the label of
  `model`, and is rebased. The branch's stored operation still names `model`, so the merge does not
  find it. What happens? → A: The rebase updates the names in the branch's stored operations for
  the kinds and fields that the default branch renamed (FR-026).
- Q: A branch that was open at the upgrade changed its schema before the upgrade, and the default
  branch's renames from before the upgrade are not stored. Where is the branch's schema change
  created? → A: At the end of the rebase that the upgrade forces, from the difference between the
  two schemas after the rebase. No upgrade migration creates it (FR-022).
- Q: The index migration of IFC-3614 was removed, so the graph version does not change and the
  upgrade marks no branch for a rebase. How is the rebase forced? → A: This feature adds one graph
  migration, which raises the graph version. The existing upgrade step then marks every open
  branch `NEED_UPGRADE_REBASE` (FR-027).
- Q: The branch renames `model` to `hardware_model`, and the default branch changes the kind of
  `model`. Which nodes does the default branch's kind change run on at the merge? → A: Every node
  that the merge copied from the branch, created or changed (FR-002).
- Q: A branch is created while a merge runs, between two schema changes. It reads the first and
  not the second. What happens? → A: Creating a branch is refused while a merge is applying schema
  changes (FR-028).
- Q: Both branches changed the list of choices of the same dropdown. → A: This is a conflict, as
  it is today. The reviewer selects one list (FR-024).

### Session 2026-12-01

The owner reviewed the plan and answered these points.

- Q: Which constraints does a step of a merge validate? → A: None. The before-merge result
  validates each of the branch's schema changes before any write, and a failure refuses the merge
  (FR-004). After the last step, the merge validates once, on every node, the schema changes of
  both branches. A failure rolls the merge back (FR-003).
- Q: The before-merge result covers the branch's schema changes only. Which check finds a default
  branch's schema change that the nodes copied from the branch break? → A: The validation of the
  data diff refuses the merge before any write when a field that the branch changed breaks it, as
  today. Otherwise the final check of the merge finds it: it validates the difference between the
  default branch's schema at `branched_from` and its schema after the last step, which holds the
  schema changes of both branches (FR-003).
- Q: Must a failure of the final check name the schema change that caused it? → A: No. The failure
  is recorded on the merge's application. The before-merge result names the schema change of each
  failure that it finds.

### Session 2026-12-03

The branch was rebased on the work of IFC-3614, which links each migration and each validation of
a schema load to the operations that caused it. Its specification states that IFC-3623 stores a
link from a validation record to its operation.

- Q: Does a validation record store the operations that caused it? → A: Yes, for the validations
  of a before-merge result. Each step's candidate already holds the causes of each validation. The
  validations of a merge's final check have no candidate and get no link, as the clarification of
  2026-12-01 allows (FR-010).
- Q: After a successful merge, which operations are the merge's migration records linked to? → A:
  The operations of the default branch's copy. The links move with the merge's step from the
  branch's schema change to the copy, so the branch's schema change keeps the records of its own
  loads only. A merged branch has the status `MERGED` and is not changed again, and the default
  branch holds what the merge ran (FR-025).
- Q: How does a user or the front end view what a merge ran, or why it was refused or failed? → A:
  Through one query that returns the latest merge application of a branch, by the branch's name.
  For a merged branch it returns the applied application, also after the branch is deleted. For a
  branch whose merge was refused or failed, it returns that application (FR-029).
- Q: Are the planned migrations of a before-merge result linked to the operations that would cause
  them? → A: Yes, as its validations are (FR-014). The migrations of an operation in the schema
  change history list only migrations that ran, so they leave out the planned ones.
- Q: What does a left-out operation list as its migrations? → A: Nothing. It is shown with the
  same type as any other operation, and its list of migrations is empty, because the step ran
  nothing for it.
- Q: After a refused merge, a new calculation replaces the validation records that refused it.
  Is a history of the validations kept? → A: No. Only the latest calculation is needed. The
  refused merge's application keeps its error text (FR-016).
- Q: The default branch adds `asset_tag` as Text, and the branch adds `asset_tag` as Number. The
  merge is refused. The schema owner then loads a schema on the branch that changes `asset_tag` to
  Text. The branch's first schema change still holds the addition as Number. Is the merge refused
  again? → A: Yes, since the session of 2026-12-07: an attribute or a relationship that both
  branches add under one name is refused whatever the two definitions. The answer of 2026-12-03
  was "No", with the element compared once, as it is after the branch's last schema change that
  changes it. That comparison still applies to a kind that both branches add. When a later schema
  change of the branch removes the element, nothing is compared and the addition is left out
  (FR-024).
- Q: The default branch renames `model` to `hw_model`, and the branch renames `model` to
  `hardware_model`. The merge is refused. The schema owner then renames `hardware_model` to
  `hw_model` on the branch. Is the merge refused again? → A: Yes for an attribute, since the
  session of 2026-12-07: the merge is refused when both branches renamed the attribute, whatever
  the two names. The same holds for a relationship since 2026-12-08. The answer of 2026-12-03 was
  "No". It still applies to a kind: only the name after the branch's last rename is compared with
  the default branch's name; when the two names are equal, the branch's renames are left out and
  the merge continues, and when they differ, the merge is refused (FR-021).
- Q: The default branch changes the label of `model`, and the branch removes `model`. The merge is
  refused as a conflict that cannot be resolved. What can the schema owner do to merge the
  branch? → A: The refusal stays as it is today, and no schema load on the branch clears it. The
  error names the two ways out: remove the element on the default branch as well, or make the
  branch's changes again on a new branch without the removal (FR-024).

### Session 2026-12-04

The owner reviewed how the proposed change uses the new calculation, and project D1 of the
[design document](https://app.notion.com/p/402228b830258193b43ed097d965f633), staging.

- Q: Must the Schema Integrity check of a proposed change use the calculation of the before-merge
  result? → Not in this feature. The check keeps today's calculation, and this feature changes no
  code of the checks of a proposed change (FR-018), except that the check leaves out the schema
  vertices of the data diff (owner, 2026-12-05). A later issue, project M of the design
  document, with its own design, makes the calculation of the before-merge result the only way
  that the check is calculated. It keeps the kinds `CoreSchemaValidator` and `CoreSchemaCheck`,
  and keeps them up to date from the stored result. This feature must allow it (FR-030). The
  questions on the Checks tab move to that issue (Out of scope).
- Q: The merge of a proposed change is refused because a validation of the before-merge result
  fails, or because a schema change cannot be applied. Is the refusal written to the Schema
  Integrity check? → No. The reviewer reads the refusal in the error of the merge, in the merge's
  application (FR-029) and in the before-merge result. A refusal by a constraint that the branch's
  data changes break is still written to the check, as today (FR-018).
- Q: What can the two later issues change in the records and the contracts of this feature? → They
  only add. No existing field, edge type, enumeration value or GraphQL field is renamed, removed
  or given another meaning (FR-030).
- Q: Must this feature build staging, project D1? → No. D1 is a later issue. Its impact of a
  staged schema change has the shape of the before-merge result, so this feature must allow it to
  reuse the records and the calculation (FR-030).
- Q: Is the impact of a staged schema change a second record type, next to the before-merge
  result? → No. One record type holds every calculated impact, with a type: the before-merge
  result is the first type, and D1 adds the second.

The owner then reviewed a test of the plan's assumptions against a local Infrahub stack and a
component test, run on 2026-12-04 with today's merge ([research.md](research.md), R7, R8 and
R27).

- Q: A step that applies the default branch's schema changes to the branch's nodes runs on the
  default branch with the branch's names, which the default branch's schema does not hold yet.
  Some migrations read the schema of the branch they write instead of the schema they are given,
  and the attribute removal then fails with "Unable to find the schema". What does a migration
  read? → Only the schemas it is given (FR-031).
- Q: The graph merge copies no branch-local data, and a node of a branch-agnostic kind is stored
  on the global branch. Which nodes do the branch's schema changes run on? → It depends on the
  data that each migration writes (FR-001):
  - branch-aware data: the nodes created on the default branch after `branched_from`, as planned;
  - data of a branch-agnostic kind: the same window, read on the global branch;
  - branch-local data, of a branch-local kind or of a branch-local attribute or relationship on
    any kind: every node of the kind on the default branch, as today's merge does. For a
    branch-local kind, every node of the kind is branch-local, so no smaller set exists. For a
    branch-local attribute or relationship on a branch-aware kind, no node on the default branch
    holds it, so every node of the kind needs it.
- Q: `BranchCreate` can run the creation in the background, after the mutation has returned. Where
  is a creation refused during a merge? → In the workflow that writes the branch, under a lock
  that the merge also takes when it sets its write protection (FR-028).
- Q: The merge of a proposed change is refused while a conflict of its Data Integrity check has no
  selected branch, and that check runs before the merge plans the schema changes. Must the merge
  of a proposed change plan the schema changes first? → No. The merge of a proposed change keeps
  its order, and this feature changes no code of it (FR-018).
  - Example: the branch removes `model`, and the default branch changes the label of `model`.
    The merge of the proposed change first asks the reviewer to select a branch for the conflict
    on `model`. After the selection, the merge is refused by FR-024, whichever branch was
    selected.
  - The before-merge result lists the refusal of FR-024 without a selection (research.md, R6), so
    a reviewer who reads it first learns that the merge is refused.
  - Inside the merge, the plan still runs before the check of conflicts that have no selected
    branch, so a `BranchMerge` mutation gives the error of FR-021 or FR-024 (research.md, R11).
    This needs a change to the mutation: today it refuses every conflict of the diff before the
    merge starts. Its check moves into the merge, after the plan: for a direct merge, every
    conflict still refuses the merge, but the plan's errors come first (research.md, R6 and R11;
    owner, 2026-12-05 and 2026-12-06). The merge of a proposed change keeps its gate, because
    there the reviewer can select a branch for such a conflict.
- Q: A merge can fail after its first write in the graph merge, in a step, at the final check
  or in the write of the copies. Does the final check need an error of its own? → No error that
  the user reads. Which part
  failed does not matter to the user. Every failure after the first write ends, after the
  rollback, with one error whose text names what failed (FR-032).
- Q: Is a check of the branch's graph version needed at the merge, next to the status
  `NEED_UPGRADE_REBASE`? → No. The status already refuses the merge through both entry points.
  The check only covered `infrahub db migrate` run on its own, which marks no branch, and the
  upgrade documentation describes that command as a tool for investigating a failure (FR-027).
- Q: A step saves the schema through the node write queries, which overwrite `updated_at` and
  `updated_by` without keeping the previous value. After a rolled-back merge, a schema vertex
  that a step saved can therefore show an empty or older `updated_at`. Must this feature change
  those queries? → No, but the merge must restore the values: the constitution requires this
  metadata for every change on the default branch, and the final check makes a rolled-back merge
  more likely. Once for each merge, before the first step that saves the schema, one query copies
  `updated_at` and `updated_by` into `previous_updated_at` and `previous_updated_by` on every
  schema vertex, and the rollback restores them from that copy (FR-033). The copies are not
  cleared after the merge.
- Q: A branch in `NEED_UPGRADE_REBASE` can still load a schema, and must: a conflict that blocks
  its rebase can need a schema load on the branch to clear it. The rebase that the upgrade forces
  then replaces those loads with its one or two schema changes. Is that acceptable? → Yes. The upgrade to
  this version happens once, and combining the schema changes loaded before and after the upgrade
  is acceptable as long as the merge gives the same schema (FR-022).
- Q: Both branches add `asset_tag`, and the branch then renames its `asset_tag` to `tag`. What
  does the merge do? → It adds `tag` and keeps the default branch's `asset_tag`, as today's merge
  does: on 2026-12-04, on a local stack, today's merge gave the default branch both attributes.
  The merge is refused only while the branch's attribute has the name of an attribute that the
  default branch added, after the branch's last rename (FR-024; the refusal replaced the
  comparison on 2026-12-07).
- Q: The default branch renames `serial` to `sn`, and the branch changes a value of `serial`. The
  check of the data diff before the merge reads the field under the branch's name and finds no
  constraint under the final name, so it validates nothing for it. Is that acceptable? → Yes. The
  final check validates `sn` on every node after the last step, and a failure rolls the merge back
  (FR-003, FR-032). The merge then fails after its first write instead of being refused before it.
  The prototype later showed that the branch's value is lost before the final check can see it;
  FR-034 now refuses this case before any write (session of 2026-12-05).
- Q: Branch-local data is rare. Does every step pay for it? → No. The branch support is read from
  the schema of each migration, with no query, and only a migration of branch-local data runs on
  every node of its kind (FR-001).
- Q: The number pool synchronizer writes the ID of a schema number pool into the stored schema of
  each branch, and stores no schema change. Must it store one, so that the merge carries the ID?
  → No. The pool is stored on the global branch, and the synchronizer runs after every merge and
  finds it by kind and attribute. On 2026-12-04 the default branch got the pool that a branch had
  created for the same attribute, and no second pool was created. The ID is not compared when the
  merge compares a kind that both branches add (FR-024). An attribute that both branches add is
  refused without a comparison (session of 2026-12-07).

### Session 2026-12-05

The owner reviewed the run of a prototype of the merge on a local Infrahub stack
([prototype-findings.md](prototype-findings.md)).

- Q: The default branch renames `serial` to `serial_no`, and the branch changes the `serial` of a
  node. On the stack, the merge wrote the branch's value on the attribute that the rename had
  closed, and the node kept its old value, with no error. What does the merge do? → It refuses
  before any write, and the error names the field, both names and the nodes, and tells the user to
  rebase the branch and set the value again under the new name (FR-034).
- Q: The branch renames `serial`, and the default branch changes the `serial` of a node. → The diff
  reports a conflict on the node, which `BranchMerge` already refuses. The refusal names the field,
  both names and the nodes, and tells the user to set the value on the default branch back to its
  value when the branch was created, then set it under the branch's name (FR-034; owner,
  2026-12-08).
- Q: Today's rebase fails with "Unable to find the field" for any branch once the default branch
  renamed an attribute, and FR-022, FR-026 and the exit of FR-034 rely on the rebase. What is
  done? → A bug in the epic IFC-3590, priority High, fixed after this feature and stacked on it,
  in the same release (owner, 2026-12-06; first decided as a fix on `develop` before this
  feature): the rebase lays only the branch's own schema changes over the default branch's
  schema, and refuses with the message of FR-034 when the branch changed a value of a field that
  the default branch renamed. No release holds this feature without that rebase, because FR-027
  makes a rebase required for every open branch (FR-035).
- Q: Must a value be carried to the new name instead? → Not in this feature. Carrying the value in
  the rebase and in the merge belongs with the ordered application at rebase
  ([IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692)).
- Q: The `BranchMerge` mutation refuses every conflict of the diff before the merge starts, so the
  errors of FR-021 and FR-024 never reach the user through it. What does the mutation check? → At
  first: its check skips the conflicts on the four schema kinds. On 2026-12-06, so that FR-034's
  message also reaches a direct merge, the owner moved the check into the merge: for a direct
  merge, the merge refuses every conflict, resolved or not, right after the plan, so the plan's
  errors come first and any other data conflict is refused with today's text. The merge of a
  proposed change keeps its gate (research.md, R6 and R11).
- Q: Both branches add the same element with the same definition, and the diff holds one schema
  vertex from each side, which can fail the uniqueness constraint of that schema kind. → The check
  of the data diff before the merge, and the constraints that the Schema Integrity check of a
  proposed change builds from the data diff, leave out the diff nodes of the four schema kinds.
  For the Schema Integrity check, this is the one exception to FR-018 (research.md, R11 item 4
  and R17). Since the session of 2026-12-07 the merge refuses an attribute or a relationship that
  both branches add, so the merge needs the exception only for a kind that both branches add. The
  Schema Integrity check still passes for an attribute that both branches add, and the merge of
  that proposed change is then refused (FR-024).
- Q: Must "an addition that the default branch already has" read the default branch's current
  schema? → No. It means a kind or element that the default branch added after `branched_from`,
  found through the name lineage. "Remove `a`, then add `a`" and "rename `a`, then add `a`" on the
  branch apply in order (FR-024; research.md, R5).
- Q: The default branch renames `InfraDevice`, and the branch adds a relationship whose `peer` is
  `InfraDevice`. In the prototype, schema processing failed in the step with "Relationship 'device' is
  referring an invalid peer 'InfraDevice'", and the reverse case failed the same way. What does the
  merge do? → It refuses before any write, in both directions, and the error names the reference,
  the old kind and the new kind (FR-036). The owner agreed the refusal on 2026-12-04; it was
  written on 2026-12-06. What the user does when the branch renamed the kind needs a rebase after a
  rename, so it is settled in [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) (owner,
  2026-12-06).
- Q: One side adds a `NumberPool` attribute to a kind that the other side renamed. The migration
  that adds the attribute gives a number to each existing node through the schema that the branch
  it runs on holds in memory, which does not hold the other side's name of the kind
  (research.md, R8, "The number pool path"). What does the merge do? → It refuses before any
  write, in both directions. The error names the attribute, the kind and its new name, and ends
  with the advice to rebase the branch (owner, 2026-12-06; research.md, R5, "Refusals").

### Session 2026-12-07

The owner decided on a defect that the functional tests of the merge found
([tasks.md](tasks.md), T060 and T060a).

- Q: Both branches add the optional Text attribute `asset_tag` to a kind that holds a node from
  before the branch. The merge succeeded, and that node then held two `asset_tag` attributes on
  the default branch. What does the merge do? → It is refused before any write. The owner's rule:
  "we should really be blocking any merge that adds an attribute that already exists on the
  default branch. Same with relationships." The owner's reason: it is a rare case, so the refusal
  breaks no workflow. An equal definition is refused too (FR-024).
- Q: Which ways out does the refusal name? → For an attribute: remove it on the branch, or rename
  it on the branch. For a relationship: remove it on the branch. Both ways out were run with a
  node from before the branch, and the node held one attribute after the merge (research.md, R5).
- Q: Both branches renamed the same attribute to the same name. → The functional test with a node
  from before the branch showed two attributes of the new name on the default branch after the
  merge, so the merge is refused before any write. A rename on the branch to the default branch's
  name no longer clears the refusal of FR-021. The error tells the user to make the branch's
  changes again on a new branch without the rename.
- Q: Both branches renamed the same relationship, or the same kind, to the same name. → Not
  changed on 2026-12-07: the branch's renames are left out. The functional run for a relationship
  showed no duplicate. A kind that both branches add or rename is not part of this decision. The
  owner changed the answer for a relationship on 2026-12-08 (below).

### Session 2026-12-08 (owner's rule on relationship names)

- Q: Can two different relationships end with one name on a kind after a merge? → No. The owner:
  "we need to block two different relationships having the same name, because every relationship
  needs a unique name on a given schema. Otherwise, code that tries to update the relationship
  could be pointing at one of two different relationship schemas." The merge is refused before
  any write in each of these cases (FR-024):
  - both branches add a relationship of the same name (refused since 2026-12-07);
  - one branch adds a relationship under the name that the other branch gave another
    relationship by a rename;
  - each branch renamed a different relationship to the same name.

  The functional runs of 2026-12-08 showed that the merge already refused the last two cases,
  with an error that named neither the second relationship nor a way out. The error now names
  the kind, the name, both relationships and what the user can do. The same rule and the same
  errors apply to attributes (research.md, R5, "Two different elements under one name").
- Q: Both branches renamed the same relationship to the same name. → The owner: "if [this case]
  is no longer handled by diff conflict detection, then we need to block this or make a conflict
  that the user can resolve." The functional run of 2026-12-08 showed no conflict in the diff and
  a merge that went through, so the merge is now refused before any write, as it is for an
  attribute (FR-021). A kind that both branches renamed to the same name is not changed.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Merge a branch that holds several schema changes, and view what the merge ran (Priority: P1)

A reviewer merges a branch with several schema changes. The default branch applies them in the
branch's order. The reviewer and the schema owner then view the merge as one application, with the
operations and the migrations of each step, and the validations that the merge ran after its last
step.

**Why this priority**: The merge is the change that removes the data damage of today's combined
calculation. The records of the merge are what every view of a merge reads. This story can be
delivered without User Story 2, because the merge refuses and rolls back correctly without a stored
result to view.

**Independent Test**: Merge a branch with three schema changes into a default branch that changed
after the branch was created. Compare the default branch's schema and data with the expected
result, then read the merge's application through the schema change history.

**Acceptance Scenarios**:

1. **Given** a branch with three schema changes and some data changes, and a default branch that
   got one schema change and two nodes after `branched_from`, **When** the reviewer merges the
   branch, **Then**:
   - the default branch applies the three schema changes in the branch's order, each at its own
     timestamp, on the nodes that have not been through them;
   - the default branch's schema change runs on the branch's nodes;
   - one application, linked to all four schema changes, lists the direction, status and
     migrations of each step, and the validations of the final check.
2. **Given** the same merge where the second of the branch's schema changes fails, **When** the
   merge ends, **Then**:
   - the default branch's schema and data are as they were before the merge;
   - the application is rolled back, and its steps read rolled back, failed and not reached;
   - the next merge of the branch replaces that application.
3. **Given** a failed merge in which a later step added a branch-agnostic attribute, **When** the
   merge ends, **Then** the default branch no longer holds that attribute.
4. **Given** a default branch that removed `rack_position`, and a branch that removes
   `rack_position` and adds `rack_unit`, **When** the reviewer merges the branch, **Then** the
   default branch holds `rack_unit`, and the application lists the removal as left out, with the
   reason "already removed on the default branch".
5. **Given** a branch and a default branch that both renamed the same attribute, to different
   names, **When** the reviewer merges the branch, **Then** the merge is refused before any write,
   and the error names the attribute and both new names.
6. **Given** a branch that removes an attribute that the default branch changed, **When** the
   reviewer merges the branch, **Then** the merge is refused before any write as a conflict that
   cannot be resolved, and the error names the two ways out of FR-024.
7. **Given** a branch that was open at the upgrade and whose schema changed before the upgrade,
   **When** the reviewer merges it after the upgrade, **Then** the default branch's schema and data
   equal the result of today's merge for the upgrade example of the design document (project B,
   "Schema changes of branches open at the upgrade"). The example's last step, the default branch
   removing a generic from a kind's `inherit_from`, cannot occur, because a schema load cannot
   remove a generic (owner, 2026-12-08).

---

### User Story 2 - View what a merge would run before merging (Priority: P2)

Moved to a following pull request (owner, 2026-12-07; see Context).

A reviewer requests the before-merge result for a branch. For each of the branch's schema changes,
they view the migrations it would run on the default branch and the validations that fail on the
default branch's data.

**Why this priority**: The reviewer learns that a merge will be refused, and why, before they
merge. This story depends on the in-memory application of the schema changes that User Story 1
builds.

**Independent Test**: On a branch that makes an attribute mandatory, with a node on the default
branch that has no value for it, request the before-merge result and read it. Then merge, and
compare the refusal with the result.

**Acceptance Scenarios**:

1. **Given** a branch that makes `serial` mandatory, and a default branch with a device created
   after `branched_from` that has no serial, **When** the reviewer requests the before-merge
   result, **Then**:
   - the result lists the schema change with its migrations;
   - the result lists the validation as Would fail, with a total of 1 and the device's ID;
   - neither branch is changed.
2. **Given** that stored result and no change on either branch, **When** the reviewer merges,
   **Then** the merge is refused before any write, with the same failing validation.
3. **Given** a branch that adds a mandatory attribute without a default value to a kind that has
   nodes on the default branch, **When** the reviewer merges, **Then** the merge is refused before
   any write.
4. **Given** a stored result, **When** a schema is loaded on the default branch, **Then** the
   result is marked out of date.
5. **Given** two viewers, of whom only one can view the kind of the failing nodes, **When** each
   reads the result, **Then** the first reads the total and the node IDs, and the second reads the
   total alone.

---

### Edge Cases

- A branch has no schema change: the before-merge result is empty. The merge stores no application
  when it also has no step for FR-002. When the default branch has schema changes since
  `branched_from` that the branch's nodes have not been through, the merge stores an application
  that holds those steps alone. The brief states "the merge stores no application" without this
  condition; FR-002 and FR-012 need the application for the timestamps of those steps.
- The default branch's schema changes since `branched_from` include the schema change of a core
  schema update: the schema of its step is checked as the core schema update checks it. A change
  to a property that has no migration is accepted, and a user's schema load refuses it
  ([IFC-3620](https://opsmill.atlassian.net/browse/IFC-3620)). This is a check of the schema. As
  every step, the step validates no constraint (FR-003).
- A kind renamed on both branches: the merge is refused when the two last names differ, and the
  branch's renames are left out when they are equal. The sources state the refusal for an
  attribute only; see Assumptions. A relationship renamed on both branches is refused whatever
  the two names (FR-021; owner, 2026-12-08).
- Both branches renamed the same attribute or the same relationship, and the merge was refused:
  no schema load on the branch clears the refusal. A rename on the branch to the default branch's
  name gives a second refusal, which tells the user to make the branch's changes again on a new
  branch without the rename (FR-021; owner, 2026-12-07 and 2026-12-08).
- Each branch renamed a different attribute, or a different relationship, of a kind to the same
  name, or the default branch added an element under the name that the branch gave another
  element by a rename: the merge is refused, and the error tells the user to make the branch's
  changes again on a new branch without the rename. A later rename on the branch to another name
  does not clear the refusal (FR-024; owner, 2026-12-08).
- A branch that was not rebased after the upgrade: its status `NEED_UPGRADE_REBASE` refuses the
  merge (FR-027). Its schema changes from before the upgrade are not stored, and the graph merge
  no longer copies schema vertices.
- A branch in `NEED_UPGRADE_REBASE` that loads a schema before its rebase: the rebase replaces the
  schema change of that load, with the others, by the schema changes of FR-022.
- Both branches changed the list of choices of the same dropdown, or the values of the same
  enumeration: the diff reports a conflict, and the reviewer selects one list (FR-024).
- A branch that reuses the name of a branch that was merged and deleted: the records of the
  earlier merge are kept unchanged, also when the new branch's merge fails and is recovered.
- Every operation of a schema change is left out: its step is a skipped step.
- A failing node was deleted or renamed after the calculation: its label is read when a viewer
  requests it, and a deleted node shows its ID only.
- A viewer requests a calculation while one runs for the branch, or while the branch is merging:
  the request starts nothing and returns the running task.
- A viewer requests a new before-merge result after a failed merge: the new result replaces the
  stored result, and the failed merge's application is kept.
- The default branch's schema change fails a validation on the branch's nodes. The before-merge
  result does not cover the default branch's schema changes.
  - When a field that the branch changed already breaks the constraint, the validation of the data
    diff refuses the merge before any write, as today.
  - When a migration of the merge writes the value that breaks it, the final check finds the
    failure and the merge rolls back (FR-003).

  Today's merge can miss this case (`dev/knowledge/backend/merge-schema-checks.md`, "Limits").
- A branch is deleted:
  - the applications of its schema loads are deleted, with their steps and records;
  - an application of a merge of the branch that is not applied is deleted, with its steps and
    records;
  - an applied application of a merge of the branch is kept, with its steps, which are linked to
    the default branch's copies. A skipped step loses its link to the branch's schema change and
    keeps its summary.
- "Add `asset_tag` with a default value, then make it unique", with two devices created on the
  default branch after `branched_from`: the before-merge result reports Passes, and the merge fails
  at the final check and rolls back (FR-003, FR-015).
- Both branches added the same attribute or the same relationship, and the merge was refused: a
  schema load on the branch that removes the element clears the refusal, and so does a schema
  load on the branch that renames an attribute to a name that the default branch does not have. A
  schema load on the branch that makes the two definitions equal does not clear it (FR-024;
  owner, 2026-12-07).
- The default branch renamed a field, and the branch changed its value on a node: the merge is
  refused before any write (FR-034). Without the refusal the value is lost, because the graph
  merge writes it on the attribute that the rename closed.
- The branch renamed a field, and the default branch changed its value on a node: the diff reports
  a conflict, and the merge is refused with the message of FR-034.
  [IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632) describes the case of a proposed change
  whose reviewer selects the default branch.
- A node of a branch-local kind that existed before `branched_from`, or a branch-local attribute
  that the branch adds to a branch-aware kind: the branch's migration wrote on the branch only,
  and the graph merge copies no branch-local data. The step runs the migration on every node of
  the kind on the default branch (FR-001).
- A node of a branch-agnostic kind created after the branch's schema load: it is stored on the
  global branch, and the step runs the branch's migration on it (FR-001).
- The branch renamed a kind, and the default branch removes an attribute of that kind: the step
  that applies the removal to the branch's nodes names the kind as the branch does, and the
  migration reads that name from the schema it is given (FR-031).
- One side adds a `NumberPool` attribute to a kind that the other side renamed: the merge is
  refused before any write, in both directions, with "The branch added the NumberPool attribute
  'counter' to the kind 'TestingTag', which the default branch renamed to 'TestingMarker'. Rebase the
  branch.", or "The default branch added the NumberPool attribute 'counter' to the kind
  'TestingTag', which the branch renamed to 'TestingMarker'. Rebase the branch." (owner,
  2026-12-06; research.md, R5 and R8). A `NumberPool` attribute added to a kind
  that no side renamed is not refused. The same refusal covers a `NumberPool` attribute added to a
  generic when the other side renamed a kind that inherits from it, with "[...] added the
  NumberPool attribute '<name>' to the generic '<generic>', and [...] renamed the kind '<kind>',
  which inherits from it, to '<new>'. Rebase the branch." (owner, 2026-12-08).
- A branch creation submitted before a merge that applies schema changes, and run during it: the
  creation is refused (FR-028).
- A merge that this feature accepts is requested through a proposed change: the Schema Integrity
  check keeps today's combined calculation (FR-018), and a proposed change with a failing check is
  not merged. The proposed change can therefore refuse a merge that the `BranchMerge` mutation
  accepts. One test runs the check for one case, and a one-time run of the cases of SC-001 and the
  cleared refusals of FR-021 and FR-024 records their conclusions in the pull request description
  and in `dev/knowledge/backend/merge-schema-checks.md`: no case that was run failed the check, and
  the check passed in two cases that the merge refuses (both branches add the same attribute with
  the same definition, and the branch changed an attribute that the default branch removed)
  ([t064a-schema-integrity-conclusions.md](t064a-schema-integrity-conclusions.md)). What the check
  concludes for other cases is not known.
- The default branch renames a kind, and the branch changes a value on a node of that kind: the
  value reaches the node under the new kind, with no refusal. The kind migration moves the node's
  `IS_PART_OF`, `HAS_ATTRIBUTE` and `IS_RELATED` edges, and the attribute keeps its active
  `HAS_VALUE` edge (owner, 2026-12-06). The existing component test
  `backend/tests/component/core/diff/merge/test_target_branch_migration.py` covers it: the default
  branch renames `TestCar` to `Test2NewCar`, and the branch's attribute, property and relationship
  changes reach the migrated nodes. FR-034 does not apply to a kind rename.

## Requirements *(mandatory)*

Each requirement ends with how to verify it.

### Functional Requirements

#### The merge

- **FR-001**: A merge MUST apply the branch's schema changes to the default branch in the branch's
  order, each step at its own timestamp, on the nodes that have not been through its migrations.
  Each migration of a step runs on the nodes that the data it writes requires:
  - branch-aware data: the nodes created on the default branch after `branched_from`. The graph
    merge copies the branch's migration of every older node;
  - data of a branch-agnostic kind: the nodes of the kind created after `branched_from`, which are
    stored on the global branch;
  - branch-local data, of a branch-local kind or of a branch-local attribute or relationship on
    any kind: every node of the kind on the default branch. The graph merge copies no
    branch-local data.

  Verify:
  - merge three schema changes and compare the default branch's history and data;
  - a branch adds an attribute with a default value to a branch-local kind, a branch-local
    attribute to a branch-aware kind, and an attribute to a branch-agnostic kind. Each kind has a
    node that existed before the branch and a node created on the default branch after the
    branch's schema load. After the merge, every node holds its attribute on the default branch.
- **FR-002**: A merge MUST first apply the default branch's schema changes made since
  `branched_from` to the branch's nodes, in the default branch's version order, when the branch
  was not rebased after them. The branch's nodes are every node that the merge copies from the
  branch, created or changed. Verify:
  - the default branch adds `asset_tag`, the branch creates three devices, and after the merge the
    three devices hold `asset_tag`;
  - the branch renames `model` to `hardware_model`, the default branch changes the kind of `model`,
    and after the merge a device that existed before the branch holds `hardware_model` with a value
    of the new kind.
- **FR-003**: After the last step, the merge MUST validate once, on every node, the difference
  between the default branch's schema at `branched_from` and its schema after the last step. A
  failure MUST roll the merge back completely.
  - The difference holds the schema changes of both branches, so the default branch's schema
    changes are validated on the nodes that the merge copied from the branch. The before-merge
    result does not cover them.
  - A step validates no constraint. The before-merge result validates each of the branch's schema
    changes before any write (FR-004, FR-015). Until the stored result lands, the merge's check
    before any write runs these validations for each step that applies a branch's schema change,
    at most two steps at a time (`SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY`), and stores none.

  Verify:
  - "add `asset_tag` with a default value, then make it unique", with two devices created on the
    default branch after `branched_from`, fails at the final check and leaves the default branch
    unchanged;
  - "set `max_length: 10`, then `max_length: 50`", with a 30-character value, merges;
  - "make `serial` unique, then rename it to `sn`", with the same value on a node of each branch,
    fails at the final check and leaves the default branch unchanged;
  - the default branch, which holds no device, adds `asset_tag` with a default value and then makes
    it unique; the branch creates two devices; the merge gives both devices the default value,
    fails at the final check and leaves the default branch unchanged.
- **FR-004**: Before any write, a merge MUST refuse when a validation of the before-merge result
  would fail or a schema change conflicts with the default branch's schema. Until the stored
  result lands, the validations are those that the merge runs before any write (FR-003); the
  error lists each failed validation, and the refused merge's application keeps that text and no
  validation record. The failing nodes of a refused merge are stored and listed with the
  before-merge result (T095a; owner, 2026-12-08). Verify: acceptance scenario 2 of User Story 2; in this pull request, a merge
  of a branch whose schema change fails a validation on the data that the merge would write is
  refused before any write.
- **FR-005**: The merge MUST calculate and store a new before-merge result first, unless neither
  the branch nor the default branch has any change since the stored one was calculated. In that
  case it uses the stored result. The diff calculation already skips its work on the same test.
  Verify: merge twice, with and without a change in between, and count the calculations. Moved to
  a following pull request (owner, 2026-12-07; see Context).
- **FR-006**: A removal of an element that the default branch already removed MUST be left out,
  with the reason "already removed on the default branch", and the merge continues. Verify:
  acceptance scenario 4 of User Story 1.
- **FR-007**: A merge MUST give the expected result for a branch that today's rebase produced.
  Verify: rebase a branch with today's calculation, merge it, and compare the default branch's
  schema and data with the expected result.

#### The records

- **FR-008**: A merge MUST store one application, linked to every schema change it applied in
  either direction. Each link holds the step's order, direction, timestamp, status and left-out
  operations. Verify: read the application after the merge of acceptance scenario 1 of User
  Story 1.
- **FR-009**: Each migration record, and each validation record of a before-merge result, MUST
  state which schema change it belongs to. The validation records of a merge's final check belong
  to the merge's application. Verify: SC-002.
- **FR-010**: A validation record MUST hold the constraint, the kind and field, the result, the
  total of failing nodes, and their IDs up to a fixed limit.
  - Each stored ID has a detail text: the part of the validator's message that follows the node,
    or nothing when the validator gives none.
  - A validation that passed is stored with a total of 0.
  - A validation that could not run is stored as an error, not as a failing node.
  - A validation record of a before-merge result is linked to each operation of its schema change
    that caused the validation, with the value `stated` or `derived`, as a schema load links a
    migration record. A validation record of a merge's final check has no link.

  Verify:
  - a validation with more failing nodes than the limit stores the full total and as many IDs as
    the limit;
  - the failing validation of acceptance scenario 1 of User Story 2 is linked to the operation
    that makes `serial` mandatory, as `stated`.
- **FR-011**: A merge that was refused before any write, or that failed, MUST keep its application
  until the next merge of the branch, which deletes it with its migration and validation records.
  A successful merge's application is kept. Verify: fail a merge, merge again, and find one
  application.
- **FR-012**: Merge recovery MUST read each step's timestamp from the application's links. Verify:
  stop the worker during a merge, recover, and compare the default branch with its state before the
  merge.
- **FR-013**: The records MUST serve a rebase without a change of shape: an application of type
  rebase, the `branched_from` from before it, and a status for each step. Verify: the GraphQL
  contract and the record model hold these fields.

#### The before-merge result

FR-014 to FR-017 moved to a following pull request (owner, 2026-12-07; see Context). FR-018 and
FR-019 are not moved.

- **FR-014**: For each schema change of the branch, in order, the result MUST list:
  - the operations that would apply;
  - the operations left out, each with its reason;
  - the migrations it would run on the default branch, each linked to the operations that would
    cause it, with the value `stated` or `derived`;
  - each validation as Passes or Would fail;
  - each refusal of the merge that belongs to the schema change, found by the same detection that
    the merge runs.

  The result also holds a list of refusals of the merge as a whole, which belong to no step: each
  refusal of FR-034, with the text of FR-034, in both of its cases (owner, 2026-12-06). The merge
  stores such a refusal the same way, on the application and not on a step. The status of the
  result is refused when that list is not empty, so a reviewer reads it first.

  The migrations of an operation in the schema change history do not list the planned migrations
  of a before-merge result.

  Verify: acceptance scenario 1 of User Story 2, with the operation of each planned migration;
  and the migrations of the operation that makes `serial` mandatory list no planned migration.
- **FR-015**: A validation reads the data the merge would write, as it is when the result is
  calculated, with no prediction of what an earlier migration of the same branch will write. A
  validation that depends on such a migration reports Passes. A constraint that a later schema
  change of the same branch replaces is not validated: the later schema change changes the value
  that the constraint checks, also when schema processing calculates that value from another one,
  or renames or removes the element or its kind. Verify:
  - "add `asset_tag` with a default value, then make it unique" reports Passes, and FR-003 then
    fails the merge;
  - "set `max_length: 10`, then `max_length: 50`", with a 30-character value, reports Passes for
    both schema changes;
  - "make `serial` unique, then not unique", with two devices that share a serial, reports Passes
    for both schema changes. The second schema change sets `unique: false` and removes `serial`
    from `uniqueness_constraints` and `human_friendly_id`, three operations: a schema load with
    `unique: false` alone stores no operation, because schema processing keeps `serial` unique
    from the other two (research.md, R9).
- **FR-016**: The result is stored for the branch, replaced by each new calculation, and holds the
  time it was calculated. No earlier calculation is kept, also when it refused a merge: the
  refused merge's application keeps its error text only. It is marked out of date when either branch gets a new schema change or
  the branch is rebased. Data changes do not mark it. Verify: load a schema on the default branch
  and read the mark.
- **FR-017**: Any authenticated user MUST be able to request and read the result.
  - The IDs of failing nodes are returned only for kinds the viewer can view. Other viewers get the
    total.
  - At most one calculation runs for a branch at a time.
  - A request while a calculation runs, or while the branch is merging, starts nothing and returns
    the running task.

  Verify: two users with different permissions, and two requests at the same time.
- **FR-018**: The Schema Integrity check of a proposed change MUST keep today's calculation, and
  this feature MUST NOT change the code that writes to it, with one exception: the constraints
  that the check builds from the data diff MUST leave out the diff nodes of the four schema kinds,
  as the merge does (research.md, R11 item 4 and R17; owner, 2026-12-05).
  - A merge of a proposed change that FR-004 refuses therefore writes nothing to the check.
    Today's merge writes the constraint failures of the branch's schema changes there; this
    feature stores them in the before-merge result and in the merge's application. Until the
    stored result lands, they are kept only in the error text of the merge's application.
  - A refusal by a constraint that the branch's data changes break is written to the check, as
    today.

  Verify:
  - the existing tests of the check pass without a change;
  - the check records the same failure as today when a validator raises;
  - after a merge of a proposed change that FR-004 refuses, the Schema Integrity check holds the
    result that it held before the merge;
  - both branches add `asset_tag` to one kind with the same definition, and the check passes with
    no conflict on a `SchemaAttribute` (the exception; tasks.md, T064b), and a diff summary with a
    `SchemaAttribute` node gives no constraint on it (component test of T064b). The merge of that
    proposed change is refused by FR-024 (owner, 2026-12-07); the check does not report it;
  - the one functional test of T064a asserts the conclusion of the check for one case, and the
    one-time run of the other cases is recorded in the pull request and in `merge-schema-checks.md`.
- **FR-019**: Each step of the result has a direction. This feature fills only the branch's schema
  changes on the default branch. Verify: the GraphQL contract.

#### Requirements carried from IFC-3623

The brief carries these four unchanged. The owner changed how FR-022 is done on 2026-11-26, and
when FR-021 refuses on 2026-12-03.

- **FR-020**: The schema that the merge builds from the schema changes MUST be saved by kind and
  name, never by vertex ID. The graph merge leaves out the vertices of `SchemaNode`,
  `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship`. Verify: merge a branch that removes
  `ports` and then adds `ports`, and compare the default branch's stored schema with the expected
  schema.
- **FR-021**: A merge where the branch and the default branch both renamed the same attribute or
  the same relationship MUST be refused before any write, whatever the two names (owner,
  2026-12-07 for an attribute, 2026-12-08 for a relationship).
  - When the name that the element has after the branch's last schema change that renames it
    differs from the default branch's name, the error names the element and both new names, and
    tells the user to make the branch's changes again on a new branch without the rename.
  - When the two names are equal, the error names the element and the new name, and tells the
    user to make the branch's changes again on a new branch without the rename.
    - For an attribute, each branch's rename wrote an attribute of its own, under the new name,
      on every node of the kind, and a merge would leave a node from before the branch with two
      attributes of that name. A rename on the branch to the default branch's name therefore does
      not clear the first refusal.
    - For a relationship, the diff reports no conflict when both branches give the same name, and
      the merge went through on 2026-12-08 with one relationship of that name and no duplicate.
      The owner's rule of 2026-12-08 asks for a refusal, or for a conflict that the user can
      resolve, when the conflict detection of the diff does not stop the merge. The refusal is
      the smaller change (research.md, R5, "Two different elements under one name").
  - A kind that both branches renamed is refused only when the two last names differ. When they
    are equal, the branch's renames are left out, each with its reason, and the merge continues.

  Verify:
  - acceptance scenario 5 of User Story 1;
  - after that refusal, rename the attribute on the branch to the default branch's name and merge:
    the merge is refused again, with the second error, the default branch keeps its name, and a
    node from before the branch holds one attribute of that name on the default branch;
  - both branches rename the same relationship to the same name, and the branch adds a peer to a
    node from before the branch: the merge is refused, the default branch holds one relationship
    of that name, and the node holds only the peers that it had on the default branch.
- **FR-022**: Each branch that is open at the upgrade and whose schema changed MUST get one or
  two schema changes that hold its changes: the first holds every rename and the second every
  other operation, so a rename followed by a change of a property merges (owner, 2026-12-06). The rebase that the upgrade forces creates it, from the
  difference between the default branch's schema and the branch's schema after the rebase. The
  brief says that the upgrade migration creates it; the owner changed this on 2026-11-26, because
  the default branch's renames from before the upgrade are not stored. A schema change that the
  branch loaded between the upgrade and that rebase is replaced by it, because the difference
  already holds it. A swap or a chain of renames across the branch's loads, such as `a` to `b`
  and `b` to `a`, or `a` to `b` and `b` to `c`, cannot be applied in one rename phase: the rebase
  is refused before any write, with an error that names the kind and the attributes, and the
  branch stays `NEED_UPGRADE_REBASE`. The error ends with the advice "Make the branch's changes
  again on a new branch, and make each rename that reuses a name in a separate schema load."
  (owner, 2026-12-08, decision 91): such a swap made across several schema loads of a new branch,
  through a temporary name, merges correctly with this feature, each value following its
  attribute's ID; before this feature, the merge ran the net renames on every node and left the
  values under the old names (component test
  `test_merge_of_renames_that_reuse_a_name.py`, commit `97ff29cc4b`). [IFC-3642](https://opsmill.atlassian.net/browse/IFC-3642) would
  allow lifting the refusal.
  Verify:
  - acceptance scenario 7 of User Story 1;
  - a branch that changed its schema before the upgrade loads one more schema change after it, is
    rebased and is merged: the default branch's schema equals the branch's schema before the
    merge, and the branch's history holds one or two schema changes of the source `upgrade`;
  - a branch that renamed an attribute and then changed its kind before the upgrade is rebased and
    merged: the history holds two schema changes of the source `upgrade`, and the merge succeeds;
  - a branch whose loads swap two attribute names, or chain two renames, has its rebase refused
    with an error that names the kind and the attributes and ends with that advice, and stays
    `NEED_UPGRADE_REBASE`.
- **FR-023**: Today's combined calculation MUST be removed from the merge. The rebase keeps it
  until the following task, with the two additions of FR-022 and FR-026. Verify: no merge code
  path calls the combined calculation, and the rebase tests pass with the same schema and data.

#### Requirements from IFC-3623 and the design document that the brief does not restate

The brief names IFC-3623 and the design document as sources, and moves only the rebase items out
of IFC-3623. These two requirements state, for the merge, what those sources hold.

- **FR-024**: Before any write, the merge MUST apply all the schema changes to the default branch's
  schema in memory, with the conflict rules of the design document:
  - a change to an element that the default branch removed is left out when a later schema change
    of the branch also removes the element; otherwise the merge is refused, and the error tells the
    user to remove the element on the branch as well;
  - a resolved conflict on a schema property decides the final value: in favour of the branch, the
    operations that change the property are applied; in favour of the default branch, they are left
    out, each with its reason;
  - an unresolved conflict on a schema vertex refuses the merge, and the error tells the user to
    select the branch to keep for the conflict in a proposed change and merge the proposed change;
  - a schema element removed on one branch and changed on the other is a conflict that cannot be
    resolved, and refuses the merge. When the branch removed the element and the default branch
    changed it, no schema load on the branch clears the refusal, and the error names the two ways
    out:
    - remove the element on the default branch as well. FR-006 then leaves the branch's removal
      out;
    - make the branch's changes again on a new branch, without the removal;
  - an addition of a kind, attribute or relationship that the default branch already has follows
    the rules below. "Already has" means an element that the default branch added after
    `branched_from`, found through the name lineage, and not by name in its current schema
    (research.md, R5; owner, 2026-12-05). An element that both branches have had since
    `branched_from` is not such an addition, so the branch's removal or rename of it and its later
    addition of the same name apply in order:
    - "remove `a`, then add `a`" on the branch: the default branch ends with `a` as the branch's
      addition defines it;
    - "rename `a` to `b`, then add `a`" on the branch: the default branch ends with `b` and the new
      `a`.

    For an attribute or a relationship that the default branch added after `branched_from`
    (owner, 2026-12-07: "we should really be blocking any merge that adds an attribute that
    already exists on the default branch. Same with relationships."):
    - the merge is refused before any write, whatever the two definitions: an equal definition is
      refused too, and so is a definition that differs only by `number_pool_id`, `order_weight`
      or `id`. Each branch's addition wrote an attribute of its own on every node of the kind, and
      a merge would leave a node from before the branch with two attributes of that name. The
      error names the element, the kind and the ways out: for an attribute, remove it on the
      branch or rename it on the branch; for a relationship, remove it on the branch;
    - when a later schema change of the branch removes the element, the addition, the branch's
      later operations on the element and the removal are left out, each with its reason, and the
      default branch keeps its element;
    - when a later schema change of the branch renames the element to a name that the default
      branch does not have, the element is added with its last name, the branch's renames of it
      are left out, each with its reason, and the default branch keeps its element. When the last
      name is one that the default branch added, the merge is refused. For a relationship, this
      way out is not in the error: both relationships keep the identifier that their kind and
      their peer give them, and a kind cannot hold one identifier twice, so the merge is refused
      unless the two relationships were added with different identifiers.

    A schema load on the branch that removes the element, or that renames an attribute, therefore
    clears the refusal. A schema load that makes the two definitions equal does not.

    Two different attributes, or two different relationships, MUST NOT end with one name on a
    kind after a merge (owner, 2026-12-08: "every relationship needs a unique name on a given
    schema"). The merge is refused before any write, and the error names the kind, the name, both
    elements and what the user can do, in these cases too:
    - the branch adds an element under the name that the default branch gave another element of
      the kind by a rename after `branched_from`. The rules of an addition that the default
      branch already has apply: a later removal of the element on the branch, or a later rename
      of it on the branch to a name that the default branch does not have, clears the refusal,
      and the error names both. The rename is a way out for a relationship as well, because the
      added relationship and the renamed one have different identifiers;
    - the default branch adds an element under the name that the branch gave another element by
      a rename;
    - each branch renamed a different element of the kind to the same name.

    In the last two cases the error tells the user to make the branch's changes again on a new
    branch without the rename. A later rename on the branch to another name does not clear the
    refusal, because the step of the first rename still cannot be applied. Before 2026-12-08 the
    merge already refused the three cases, with an error that named neither the second element
    nor a way out, and a removal or a rename on the branch did not clear the first one
    (research.md, R5, "Two different elements under one name").

    For a kind that the default branch added after `branched_from`, the addition is compared with
    the default branch's definition once, as the kind is after the branch's last schema change
    that changes it (not part of the decision of 2026-12-07):
    - when the two definitions are equal, the addition and the branch's later operations on the
      kind are left out, each with its reason. The `number_pool_id` of a NumberPool attribute is
      not compared, because the number pool synchronizer sets it outside any schema change;
    - when they differ, the merge is refused, and the error names the kind and the properties
      that differ, and tells the user to set the same values on the branch or rename the kind on
      the branch;
    - a later removal or a later rename of the kind on the branch follows the two rules above.

    The design document leaves an addition that the default branch already has out without a
    comparison; the comparison was added after the critique of 2026-11-25, and the refusal of an
    attribute and a relationship on 2026-12-07.

  Verify: acceptance scenarios 4 and 6 of User Story 1, one test that removes the attribute of
  acceptance scenario 6 on the default branch as well and then merges, one test for a conflict
  resolved in favour of each branch, and, each with a node that existed before the branch:
  - both branches add an attribute with the same definition: the merge is refused before any
    write, and the node holds one attribute of that name on the default branch;
  - both branches add an attribute with a different kind: the merge is refused;
  - after a schema load on the branch that sets the default branch's kind, the merge is refused
    again;
  - after a schema load on the branch that removes the attribute, the merge succeeds, and the
    default branch keeps its attribute;
  - after a schema load on the branch that renames the attribute to `tag`, the merge succeeds,
    the default branch holds both `asset_tag` and `tag`, and the application lists the branch's
    rename as left out;
  - both branches add a relationship: the merge is refused, and succeeds after a schema load on
    the branch that removes the relationship;

  and one test each for "remove `a`, then add `a`" and "rename `a` to `b`, then add `a`" on the
  branch, with no change to `a` on the default branch.
- **FR-025**: After a successful merge, the default branch's schema change history MUST hold its
  own copy of each of the branch's schema changes that had at least one operation applied, numbered
  after the default branch's latest version. The copy holds only the operations that ran on the
  default branch, with the default branch's names: an element that the default branch renamed is
  named as the default branch names it. A failed merge leaves no copy. The merge's step moves to the copy, and the links
  of its migration records move from the branch's operations to the copy's operations. Verify:
  - read the default branch's history after acceptance scenarios 1 and 2 of User Story 1;
  - after acceptance scenario 4 of User Story 1, the copy's operation that adds `rack_unit` lists
    the merge's migration, and the branch's operation that adds `rack_unit` lists only the
    migration of the branch's load.

#### Requirements added by the owner on 2026-11-26

- **FR-026**: A rebase MUST update the names in the branch's stored operations for each kind,
  attribute and relationship that the default branch renamed since the branch's previous
  `branched_from`. Verify: the default branch renames `model` to `hw_model`, the branch changes the
  label of `model`, the branch is rebased and merged, and the default branch holds `hw_model` with
  the branch's label. This test rebases after a rename, so it is delivered with
  [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) (FR-035); this feature tests the name
  update of the rebase on its own (tasks.md, T046).
- **FR-027**: The upgrade to the version that holds this feature MUST set every open branch to
  `NEED_UPGRADE_REBASE`. A merge refuses such a branch through that status, as today, until the
  branch is rebased:
  - the `BranchMerge` mutation refuses with "Cannot merge branch '<name>' with status
    'NEED_UPGRADE_REBASE'";
  - the merge of a proposed change refuses with "The branch must be upgraded and rebased prior to
    merging the proposed change".

  Verify: upgrade with an open branch that changed its schema, and try to merge it before and
  after a rebase.
- **FR-028**: Creating a branch MUST be refused while a merge is applying schema changes, whatever
  starts the creation: the `BranchCreate` mutation, a creation that runs in the background, or the
  import of a Git branch. The workflow that writes the branch refuses it, under a lock that the
  merge also takes when it sets its write protection, so a creation requested before the merge and
  run during it is refused too. A merge of a branch that has no step allows it, as today. Verify:
  - create a branch during a merge with two schema changes, and during a merge with none;
  - submit a creation in the background before a merge with two schema changes, let it run during
    the merge, and find it refused.

#### Requirements added by the owner on 2026-12-03

- **FR-029**: Any authenticated user MUST be able to read the latest merge application of a branch
  by the branch's name, from a request on any branch.
  - It returns the application with any status: running, refused, failed, rolled back or applied.
  - The applied application of a merged branch is returned after the branch is deleted.
  - While a branch with that name exists, only an application of a merge of that branch is
    returned, not one of an earlier branch with the same name that was merged and deleted.
  - A merge refused because the branch is `NEED_UPGRADE_REBASE` (FR-027), or by the data
    conflict gate of the entry point (research.md, R11), stores no application, so nothing is
    returned for it.

  Verify: read it during a merge, after a refused merge, after a failed merge, after a successful
  merge and the deletion of the branch, and for a new branch that reuses the name of a merged and
  deleted branch.

#### Requirements added by the owner on 2026-12-04

- **FR-030**: The records and the calculation of the before-merge result MUST serve two later
  issues without a change of shape:
  - staging (project D1 of the design document): the impact of a staged schema change on any
    branch, the default branch included, is stored as a second impact of that branch, with the
    same steps, migration records, validation records and failing nodes, and is planned with the
    same rules;
  - the Schema Integrity check of a proposed change kept up to date from the stored before-merge
    result, which then is the only way that the check is calculated (project M of the design
    document).

  "Without a change of shape" means that a later issue only adds: a record field, an edge type, an
  enumeration value, a GraphQL field or a component. No existing field, edge type, enumeration
  value or GraphQL field is renamed, removed or given another meaning.

  Verify:
  - research.md, R28 lists what each later issue adds, and names no existing field, edge type,
    enumeration value or GraphQL field that it renames, removes or gives another meaning;
  - the version field of a step and the descriptions of the step statuses name the target branch
    of the step, not the default branch;
  - one planner test plans a single schema change with the default branch's schema as its target;
  - a schema change with the status `staged`, on either branch, changes nothing in a merge.
- **FR-031**: A schema migration MUST read the schema of its kinds, and of the kinds that inherit
  from them, only from the previous and new schemas that it is given, and never from the schema
  that the branch it writes holds in memory. A step that applies the default branch's schema
  changes to the branch's nodes runs on the default branch with the branch's names, which the
  default branch's schema does not hold until the branch's own steps run. Verify: each migration
  type runs on a branch whose schema in memory does not hold the kind of the migration, and gives
  the same data as on a branch that holds it. One exception (owner, 2026-12-06): the migration
  that adds a `NumberPool` attribute still reads that schema to give a number to each existing
  node, and the merge refuses, before any write, an addition of a `NumberPool` attribute to a
  kind that the other side renamed (research.md, R8, "The number pool path").

- **FR-032**: A merge that fails after its first write MUST end, after its rollback, with one
  error, whatever failed: the graph merge, a step, the final check or the write of the copies. The
  error's text names what failed, and holds no value of a node:
  - for a step: the schema change of the step, and the save or the migration that failed, with
    its schema path. The error that the save or the migration raised goes to the task log only,
    because it can hold database details;
  - for the final check: each failed constraint, with its kind, its element and the number of
    failing nodes;
  - for the graph merge: "the merge of the branch's data failed, and the task log of the merge
    holds its error", because the error of the graph merge can hold node values and database
    details (owner, 2026-12-08, decision 94).

  The text ends with what the user does next, which depends on the rollback: when it succeeded,
  "The merge was rolled back and the default branch is unchanged. Fix the cause and merge
  again."; when it did not run or failed, "The merge could not be rolled back. An administrator
  runs `infrahub recover merge`." (owner, 2026-12-08).

  The merge of a proposed change returns that text as it is, as it does for a failed merge today
  (FR-018). Verify: inject a failure in the graph merge, at each step, at the final check and in
  the write of the copies, and read the error through the `BranchMerge` mutation and through the
  merge of a proposed change.

- **FR-033**: A rolled-back merge MUST restore the `updated_at` and `updated_by` of every schema
  vertex that a step saved to their values from before the merge. Once for each merge, after the
  checks before any write and before the first step that saves the schema, one query copies
  `updated_at` and `updated_by` into `previous_updated_at` and `previous_updated_by` on every
  schema vertex and on the attribute and relationship vertices of the schema vertices. The
  rollback restores them from that copy, as it restores the vertices that a migration changed. The
  copies are not cleared when the merge ends. Verify: fail a merge whose two steps save the same
  schema vertex, and compare the vertex's `updated_at` and `updated_by` with their values before
  the merge, through the rollback of the merge and through the merge recovery.

- **FR-034**: A merge MUST refuse before any write when a node's value of a field changed on one
  branch while the other branch renamed the field:
  - the default branch renamed the field and the branch changed the value: the error names the
    field, both names and the nodes (the first 10, and the total), and tells the user to rebase
    the branch and set the value again under the new name. A node that the branch created is not
    counted, because the merge loses no value of it;
  - the branch renamed the field and the default branch changed the value: the error names the
    field, both names and the nodes, and tells the user to set the value on the default branch
    back to its value when the branch was created, then set it under the branch's name (owner,
    2026-12-08, because the exit below is not built). The refusal clears when the branch's value
    under its name equals the default branch's value.

  Detection reads the renames that the planner already holds and the changed fields and the
  conflicts of the diff that the merge already reads; it runs no query on the nodes. The
  before-merge result runs the same detection and lists the refusal in the refusals of the merge as a whole
  (FR-014), so the result and the merge agree in every case of the test set
  (SC-005). Ideally the checks before the merge find every case, but a case outside the test set
  may still be found only by the merge (owner, 2026-12-06); none is known.
  Verify: one functional scenario through the `BranchMerge` mutation for each direction, the
  refusal, and the merge after the exit. The merge after the exit of the first case needs a
  rebase after a rename, so it is delivered with IFC-3697 (FR-035). The exit of the second case
  is not in the first pull request: the refusal stays until the default branch's value is set
  back, and a follow-up ticket builds the exit (owner, 2026-12-08; research, R29):
  [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711).
- **FR-035**: A release MUST NOT hold this feature without a rebase that works after the default
  branch renamed a kind, an attribute or a relationship, and that refuses with the first message
  of FR-034 when the branch changed a value of a field that the default branch renamed. The bug
  [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) (epic IFC-3590, priority High) fixes both after this feature, stacked on it (owner,
  2026-12-06; Changes this specification needs in other documents).
  - Why it blocks the release: the upgrade sets every open branch to `NEED_UPGRADE_REBASE`
    (FR-027), so without the fix a branch created before a rename on the default branch can be
    neither rebased nor merged; and the exits of FR-034 and FR-036 tell the user to rebase.
  - The tests that rebase after a rename on the default branch go with the bug, not with this
    feature (tasks.md, the follow-up after Phase 9).
  - `develop` holds this feature without the fix between the two merges. A release branch cut in
    that window would ship that state, so the two are merged together or the bug blocks the
    release.

  Verify: a branch with no change is rebased after the default branch renamed an attribute; a
  branch that changed the value of the renamed attribute is refused.
- **FR-036**: A merge MUST refuse before any write when a relationship that one side added with a
  `peer`, or a kind that one side added or changed with an `inherit_from`, names a kind that the
  other side renamed, and no later schema change of the adding side moves that reference. The
  rename, applied to the adding side's schema, would leave that reference naming a kind that no
  longer exists (research.md, R5; owner, 2026-12-04; written on 2026-12-06). The same applies to
  every other schema property whose value names a kind, such as `parent`, `children` and
  `hierarchy` of a hierarchical kind (owner, 2026-12-06); the full list is read from the schema
  definitions (T073c).
  The list (2026-12-07): `inherit_from`, `hierarchy`, `parent` and `children` of a kind, and `peer`
  and `hierarchical` of a relationship. `used_by` names kinds too, and is not checked, because
  schema processing calculates it again (research.md, R5).
  - Example: the default branch renames `InfraDevice` to `InfraHardware`, and the branch adds the
    relationship `device` to `InfraInterface` with `peer: InfraDevice`. The merge is refused with
    "The relationship 'device' of 'InfraInterface' refers to the kind 'InfraDevice', which the
    default branch renamed to 'InfraHardware'. Rebase the branch." The rebase moves the reference
    (FR-026), and the merge then passes.
  - When the branch renamed the kind and the default branch added the reference, the text says
    "which the branch renamed to <new>" and ends "Make the branch's changes again on a new branch
    without the rename." (owner, 2026-12-08; tasks.md, T108). Whether a rebase would also clear
    it is not known: after a rebase, the branch would hold the default branch's reference to a
    kind that the branch renamed, and whether the rebase accepts that has not been run. Finding it
    needs a rebase after a rename, so it is settled in
    [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) (owner, 2026-12-06; tasks.md,
    "Follow-up: the rebase after a rename").
  - Without the refusal, schema processing fails in the step with "Relationship 'device' is
    referring an invalid peer 'InfraDevice'", which does not say why the kind is missing.

  Verify: both directions are refused with their text; after a rebase, the first one merges. The
  merge after a rebase is delivered with IFC-3697 (FR-035).

  Nodes of a renamed kind (owner, 2026-12-08; T073h; the fix in the graph merge is [IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712)): a merge MUST also refuse before any write
  when one side renamed a kind and the other side, after `branched_from`, changed a node of that
  kind that was on the default branch at `branched_from`, in a way that the merge carries wrongly:
  - the branch renamed the kind, and the default branch deleted the node, added one of its
    attributes, or added or removed one of its peers. The error names the kind, both names
    and the nodes (the first 10, and the total), and tells the user to make the branch's changes
    again on a new branch without the rename;
  - the default branch renamed the kind, and the branch added an attribute to the node. The error
    names the same, and tells the user to make the branch's changes again on a new branch created
    after the rename.

  A new value of an attribute that existed at `branched_from` is not refused, on either side;
  neither is an attribute that the default branch removed when the branch renamed the kind, because
  only a schema change removes an attribute and the merge applies it to the node's new vertex too
  (owner, 2026-12-08); and neither are a peer set, a node deleted or a value changed on the branch when the default
  branch renamed the kind: these merge correctly (research.md, R5, "Nodes of a renamed kind").
  Verify: each refused case leaves the default branch unchanged and stores the refused
  application; a value changed on the default branch merges under the new kind.

### Key Entities

- **Schema change** and **schema change operation**: existing, unchanged.
- **Schema change application**: existing. Its definition changes to "one load, merge or rebase
  that applied one or more schema changes to a branch".
  - A load stays an application linked to one schema change.
  - The application of a merge is applied, refused, failed or rolled back as a whole.
  - The design document defines one application for each schema change at each merge. This
    specification replaces that definition.
- **Link between an application and one of its schema changes**: new. It is one step of the
  application.
  - It holds the order, direction, timestamp, status and left-out operations of that step.
  - The statuses `skipped` and `rolled back` describe a step.
- **Migration record**: existing. It belongs to one step, not to an application, so it states the
  schema change of that step.
- **Link from an operation to a migration record**: existing. A schema load writes it, with the
  value `stated` or `derived`, for each operation that caused the migration. A step of a merge
  writes it too, from the operations of the step's own schema change. After a successful merge,
  the links of the merge's migration records start at the operations of the default branch's
  copy. A step of a before-merge result writes it for its planned migration records.
- **Validation record**: new. See FR-010.
  - In a before-merge result, it is linked to the operations that caused it, each `stated` or
    `derived`.
  - The kind and display label of a failing node are not stored. They are read when a viewer
    requests a page, so a renamed node shows its current label, and the view permission is checked
    on its current kind.
- **Before-merge result**: new. One for each branch, with the same step shape as an application.
  It is stored as an impact of the type "before merge". An impact is what one or more schema
  changes would run on a branch, calculated without applying them; D1 adds a second type for the
  impact of a staged schema change (FR-030). This pull request holds the record and its deletion
  rule; the following pull request writes it (see Context).

The step is the smallest unit that is applied, given a timestamp and rolled back. A schema update
saves the schema and then runs its migrations at one timestamp, and the migrations of one schema
change run in the fixed phases of [IFC-3616](https://opsmill.atlassian.net/browse/IFC-3616) across
all its operations.

## Success Criteria *(mandatory)*

### Measurable Outcomes

The test set of SC-002 and SC-005 is every merge that the functional tests of this feature run:
the acceptance scenarios, the verifications of the functional requirements and the cases of
SC-001.

- **SC-001**: The cases of [IFC-3558](https://opsmill.atlassian.net/browse/IFC-3558),
  [IFC-3559](https://opsmill.atlassian.net/browse/IFC-3559),
  [IFC-3598](https://opsmill.atlassian.net/browse/IFC-3598) and both cases of
  [IFC-3081](https://opsmill.atlassian.net/browse/IFC-3081) give the expected schema and data on
  the default branch, when the branch is merged with the `BranchMerge` mutation. The merge of a
  proposed change also depends on the Schema Integrity check, which keeps its calculation
  (FR-018).
- **SC-002**: For every merge in the test set, with none missing and none extra:
  - every operation applied or left out, every migration run and every validation of the final
    check is listed under the merge's application;
  - every validation that the merge ran before any write is listed under the before-merge result
    that the merge used. This part applies from User Story 2, because the check before the merge
    of User Story 1 stores no validation.
- **SC-003**: No node goes through the same migration twice in one merge, with one exception. A
  schema change that changes the kind of an attribute on a generic and on each kind that inherits
  it holds one kind migration for the generic and one for each inheriting kind. The step runs all
  of them, so the nodes of the inheriting kinds are converted twice, as a schema load converts
  them today ([IFC-3602](https://opsmill.atlassian.net/browse/IFC-3602)).
- **SC-004**: With a failure injected at each step in turn, the default branch after the merge is
  identical to the default branch before it, the `updated_at` and `updated_by` of every vertex
  included (FR-033).
- **SC-005**: Where no validation depends on an earlier schema change of the same branch, the
  before-merge result and the merge agree in every case of the test set. A case outside the test
  set may still be found only by the merge (FR-034).
- **SC-006**: A reviewer can name the schema change, the operation that caused the failure, the
  constraint and the number of failing nodes of a refused merge from the stored result alone,
  without reading a task log.
- **SC-007**: The pull request reports the duration of a merge with 0, 1, 3 and 10 schema changes
  next to today's merge of the same branches, and names the slowest part. No limit is set, because
  the change is required at any duration.

## Assumptions

- A validation on an attribute that an earlier schema change of the same branch renamed follows
  FR-015, and can report a wrong Passes.
- The validator, its field and the detail text of FR-010 are enough to explain a failure, so the
  full message of the validator is not stored for each failing node.
- A kind that both branches renamed: the merge is refused when the two last names differ, with an
  error that names the kind and both new names, and the branch's renames are left out when they
  are equal (FR-021). The design document states the refusal for an attribute. A kind rename also
  migrates data, so this specification applies the refusal of two different names to it. Whether
  a merge leaves a duplicate when both branches renamed a kind to the same name was not run. A
  relationship rename has no data migration: a relationship that both branches renamed to the
  same name merged with no duplicate on 2026-12-07 and on 2026-12-08, with a node from before the
  branch. That merge is refused since 2026-12-08, by the owner's rule (FR-021).
- A validation of the before-merge result reports "Passes" or "Would fail". The stored record uses
  the same three results as the validation of an application: passed, failed and error.
- At a merge, the graph merge writes no edges on `SchemaNode`, `SchemaGeneric`, `SchemaAttribute`
  or `SchemaRelationship`, and each step's operations write them. The owner of IFC-3623 stated
  this, and the merge now does it: the graph merge leaves out the nodes of every kind of the
  internal schema (FR-020). One value
  is written after the merge and not by a step: the `number_pool_id` of a NumberPool attribute,
  which the number pool synchronizer sets on the default branch when the merge ends.
- The limit on stored failing nodes is a named constant chosen when planning.
- A merge that is refused before any write counts as a failed merge for FR-011.
- The application of a dropdown or enum mutation, and of the core schema update, has the type
  load, because each applies one schema change directly to one branch.
- The application of a merge reads `failed` when the merge stopped after its first write and the
  rollback did not complete, for example because the task worker stopped. It reads `rolled back`
  once the rollback completes, in the merge itself or in the merge recovery. The brief names the
  four statuses and does not define `failed` apart from `rolled back`.
- Applications stored on development databases are not converted (clarification of 2026-11-25).
- The validations of the final check of FR-003 belong to the merge's application and to no single
  schema change. FR-009 applies to the validations of a before-merge result.

## Constitution alignment

- **I, Schema-Driven Integrity**: FR-015 allows a wrong Passes before the merge. FR-003 enforces
  every constraint of both branches' schema changes after the last step, on every node, and rolls
  the merge back on a failure.
  - "During migration" (owner, 2026-12-06): no step validates a constraint. While the steps run,
    the merge holds the write protection of today's merge (research.md, "How a merge handles schema changes today"; R8), and no branch
    can be created (FR-028), so no other write depends on a state between two steps; a failure
    rolls back every step (FR-003, FR-032), so the database never keeps a state
    that breaks a constraint. Whether a reader can view the state between two steps while the
    merge runs is not known.
- **II, Branch-Safe by Default**: the schema change records stay outside the branching model. A
  branch deletion deletes them for good, which the principle permits and
  `dev/knowledge/backend/schema-changes.md` documents. This feature also deletes records for good
  at four moments that are not a branch deletion:
  - the next merge of a branch deletes its merge application that is not applied (FR-011);
  - a new calculation replaces the before-merge result (FR-016), in the following pull request;
  - the rebase that the upgrade forces replaces the schema changes that the branch loaded between
    the upgrade and that rebase (FR-022);
  - the merge recovery deletes the copies on the default branch (FR-012, FR-025). The merge
    itself deletes them too, when it fails after it wrote them.

  The principle permits a hard delete for a branch deletion only, and does not say whether it
  covers records outside the branching model. The owner decided on 2026-12-04 that it covers
  branch-aware graph data only, as the code already reads it: the diffs are deleted for good
  (`backend/infrahub/core/diff/query/delete_query.py`, `backend/infrahub/core/diff/query/save.py`),
  and so are the schema change records of a deleted branch
  (`backend/infrahub/core/schema_change/repository.py`). The constitution is not changed: these
  deletions are a deliberate exception to the text of the principle. Each deletion needs
  documentation and tests. The owner confirmed this on 2026-12-06, after the consistency
  analysis flagged it; no amendment of the constitution is planned.
- **III, Type Safety and Explicit Contracts**: the GraphQL contract is defined before the
  implementation, and is the input that the front-end design waits for.
- **V, Query Performance and Efficiency**: failing nodes are limited and paged, and the duration is
  measured (SC-007).

## Governance gates crossed

The brief records these gates. Each one needs the approval that `AGENTS.md` asks for before the
implementation starts.

- Database schema or migration change: validation records and their links to the operations that
  caused them, the step record between an application and a schema change, the record of an
  impact (the stored before-merge result, which the following pull request writes), one graph
  migration that changes
  no data and raises the graph version (FR-027), and six new indexes.
- Branch lifecycle change: creating a branch is refused while a merge applies schema changes
  (FR-028), and a rebase rewrites stored operations (FR-022, FR-026).
- GraphQL schema modification: new fields on the schema change history and a read of the latest
  merge application of a branch (FR-029). A read of the before-merge result and a mutation to
  request it are in the following pull request.
- Authentication or authorization change: FR-017, in the following pull request.
- Not crossed: a new dependency, a CI/CD workflow change, a new REST endpoint, a core schema
  definition change.

## Out of scope

- The ordered application of schema changes at rebase. A rebase keeps today's combined calculation
  until a following task. This feature adds two steps to it: the update of names (FR-026) and the
  schema change of a branch open at the upgrade (FR-022). Agreed for the following task:
  - the branch is set to `NEED_REBASE` before the first write of a rebase and back to `OPEN` only
    after its last step succeeds, so data writes and schema loads on the branch are refused for the
    whole rebase and after a failed one;
  - after a failed rebase, the next rebase applies only the steps that are not recorded as applied,
    using the `branched_from` from before the failed rebase;
  - a failed rebase keeps its application until the next rebase replaces it, and a successful
    rebase's application is kept.
- Not decided for that task: the default branch's schema changes reach the branch's stored schema
  when `branched_from` moves, before any migration runs. Which writes bring the branch's own schema
  edges to their final form, and whether a complete rollback of a rebase
  ([IFC-3055](https://opsmill.atlassian.net/browse/IFC-3055)) is needed first, are not known.
- Two acceptance criteria of IFC-3623 that move to that task:
  - the test for [IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121);
  - "a branch rebased with a schema conflict resolved in favour of main, then merged, keeps main's
    value on main".
- The before-merge result for the default branch's schema changes on the branch's data, and for a
  rebase.
- Node counts for the migrations of the before-merge result.
- A link from a failure of a merge's final check to the schema change that caused it. The
  before-merge result names the schema change of each failure that it finds (clarification of
  2026-12-01).
- A merge that accepts an attribute that both branches renamed to different names
  ([IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603)).
- Front-end views, SDK methods and CLI commands for the new records.
- Staging, project D1 of the design document. A later issue; this feature must allow it (FR-030).
- Keeping the Schema Integrity check of a proposed change up to date from the stored before-merge
  result, as the only way that the check is calculated. A later issue, project M of the design
  document, with its own design. This feature changes no code of the check except the filter of the schema vertices (FR-018) and must allow
  the later issue (FR-030). Questions for that issue:
  - When a merge of a proposed change fails at the final check of FR-003, is the failure recorded
    on the Schema Integrity check? Example: "add `asset_tag` with a default value, then make it
    unique", with two devices created on the default branch after `branched_from`. The
    before-merge result reports Passes (FR-015), so a check that is calculated from it passes
    too. The merge then fails at the final check, which stores its validations on the merge's
    application only (FR-009).
  - Is a merge of a proposed change that FR-004 refuses written to the Schema Integrity check?
    This feature writes nothing (FR-018).
  - Does a requested calculation (FR-017) update the Schema Integrity check of each open proposed
    change of the branch? Today the checks of a proposed change run when it is created and when a
    user runs them again. Its merge is refused while the check is failing, before the merge reads
    the before-merge result, so a result that reads Passes after a data fix does not let the
    proposed change merge until its checks run again.
  - How is the check marked out of date? It has no mark like that of FR-016.
  - Where does a proposed change list the constraints that the branch's data changes break? The
    check validates them today, and the before-merge result does not list them, because they
    belong to no schema change (research.md, R28).

## Changes this specification needs in other documents

Each item says when it was done; the others are not done.

- Two issues in the epic IFC-3590, which exist:
  - the ordered application at rebase: [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692);
  - keeping the Schema Integrity check of a proposed change up to date from the stored
    before-merge result, with the questions listed in "Out of scope":
    [IFC-3693](https://opsmill.atlassian.net/browse/IFC-3693).
- [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623): add the before-merge result, and move
  out the rebase items and the two acceptance criteria above. Done before 2026-12-06; on 2026-12-06 IFC-3623 also got the
  decisions of 2026-12-04 to 2026-12-06 (FR-021, FR-028, FR-032 to FR-036, the refusals, IFC-3697).
- [IFC-3624](https://opsmill.atlassian.net/browse/IFC-3624), project E of the design document: its
  view of the branch's schema changes on the default branch moves into IFC-3623. Done before 2026-12-06;
  checked on 2026-12-06, no further change needed.
- The design document: the definition of an application, which applications of failed merges are
  kept, and the delivery of the merge before the rebase.
- The design document and IFC-3623, for the decisions of 2026-11-26: the rebase creates the schema
  change of a branch open at the upgrade; a rebase updates the names in stored operations; a step
  skips a replaced constraint and the merge ends with one validation of the whole difference; the
  wider node set for the default branch's schema changes; no branch creation during a merge with
  schema changes.
- The design document and IFC-3623, for the decisions of 2026-12-03 on a refused merge:
  - a kind that the default branch already has is compared once, with the branch's later
    changes to the kind (FR-024). The decision of 2026-12-03 also covered an attribute and a
    relationship, which the decision of 2026-12-07 refuses (below);
  - a kind renamed on both branches is refused only when the two last names differ (FR-021). The
    decision of 2026-12-03 also covered an attribute and a relationship, which the decisions of
    2026-12-07 and 2026-12-08 refuse whatever the two names (below);
  - the error for an element that the branch removed and the default branch changed names the
    two ways out (FR-024).
- The design document, for the decisions of 2026-12-04. IFC-3623 got the decisions of FR-028 and
  FR-032 on 2026-12-06 (above); the other items of this list are not done for IFC-3623 either:
  - the nodes of a step depend on the branch support of the data that each migration writes,
    and a migration of branch-local data runs on every node of its kind (FR-001);
  - a migration reads only the schemas it is given (FR-031);
  - a branch creation is refused in the workflow that writes the branch (FR-028);
  - an addition renamed later on the branch to a name that the default branch does not have is
    added with its last name (FR-024);
  - a merge that fails after its first write ends with one error (FR-032);
  - the `number_pool_id` of a NumberPool attribute is not compared when a kind that both branches
    add is compared, and reaches the default branch through the number pool synchronizer after the
    merge (FR-024);
  - the rebase that the upgrade forces replaces the schema changes loaded after the upgrade
    (FR-022);
  - a merge checks no graph version; the status `NEED_UPGRADE_REBASE` refuses it (FR-027);
  - the check of the data diff before the merge does not validate a field that the default branch
    renamed; the final check does (FR-003). FR-034 replaces this item for a field whose value the
    branch changed: the merge is refused before any write (decision of 2026-12-05, below).
- The design document, for the decisions of 2026-12-05 and 2026-12-06:
  - a value changed on a field that the other branch renamed is refused before any write, in both
    directions (FR-034);
  - the rebase after a rename on the default branch is fixed by IFC-3697, stacked on this feature,
    in the same release (FR-035);
  - a reference to a kind that the other side renamed is refused before any write (FR-036);
  - the Schema Integrity check of a proposed change leaves out the schema vertices of the data
    diff, the one exception to FR-018;
  - the conflict check of the `BranchMerge` mutation moves into the merge, after the plan, and
    refuses every conflict of a direct merge there (research.md, R11);
  - "an addition that the default branch already has" means an element that the default branch
    added after `branched_from` (FR-024).
- The design document and IFC-3623, for the decision of 2026-12-07. Whether either document was
  updated is not known:
  - a merge is refused before any write when both branches add an attribute or a relationship of
    the same name to a kind, whatever the two definitions (FR-024);
  - a merge is refused before any write when both branches renamed the same attribute, whatever
    the two names (FR-021).
- The design document and IFC-3623, for the decision of 2026-12-08. Whether either document was
  updated is not known:
  - a merge is refused before any write when it would leave two different attributes or two
    different relationships under one name on a kind: one branch adds the element and the other
    renamed another element to that name, or each branch renamed a different element to that
    name (FR-024);
  - a merge is refused before any write when both branches renamed the same relationship,
    whatever the two names (FR-021).
- Done 2026-12-06: the bug [IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697) in the epic IFC-3590, priority High, linked to
  [IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121) as a symptom of the same cause, fixed
  after this feature and stacked on it, in the same release (owner, 2026-12-06): the rebase fails after
  the default branch renamed an element, and must refuse a branch that changed a value of a field
  that the default branch renamed (FR-035). Draft text:
  [prototype-bug-rebase-after-rename.md](prototype-bug-rebase-after-rename.md).
- Done 2026-12-06: [IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632) states FR-034's
  second case, delivered by IFC-3623, and stays open;
  [IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603) got its case 3 and the current
  refusals ([prototype-findings.md](prototype-findings.md), "Other open items").
- Done 2026-12-06, as [IFC-3698](https://opsmill.atlassian.net/browse/IFC-3698), scoped to failed schema loads with both ways open: the node write queries keep the previous `updated_at` and `updated_by`, so that a
  failed schema load restores them on the schema vertices, as a rolled-back merge does through
  FR-033.
