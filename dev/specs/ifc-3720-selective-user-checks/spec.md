# Feature Specification: Run user checks only for the check definitions and members a proposed change affects

**Feature Branch**: `feat-selective-user-checks-ifc-3720`

**Created**: 2026-12-11

**Status**: Draft

**Input**:

- the design document
  [INFP-506 Run user-defined checks only when a proposed change affects them](https://app.notion.com/p/421228b8302581608143cac79873a3bc),
  decisions D1 to D14 and the Behaviour section;
- the product card [INFP-506](https://opsmill.atlassian.net/browse/INFP-506);
- the product card [INFP-752](https://opsmill.atlassian.net/browse/INFP-752), whose must-haves
  decisions D8 and D9 cover;
- the user check part of GitHub issue [#11414](https://github.com/opsmill/infrahub/issues/11414);
- the Jira epic [IFC-3720](https://opsmill.atlassian.net/browse/IFC-3720).

The decision numbers (D1 to D14) in this specification refer to the design document.

## Context

Teams that review proposed changes with user-defined checks in a Git repository wait for every
check to run on every member of its target group, whatever the branch changes. Today:

- One customer passes all checks after a single change, and that change produced 55 results.
- Teams merge without a proposed change because the validators are slow.
- A failed check on nodes that the branch does not touch blocks the merge.
- Results are matched to members by display label. Two members with the same label share one
  result, and renaming a member creates a second result.
- Results of members that left the target group stay in the Checks tab.

With this feature, a proposed change runs, shows and waits for only the check definitions the
branch affects, and only for the affected members. The task log states why each check definition
and each member ran or did not run. Teams can also run one check definition from the UI or the
GraphQL API on any branch, for every member or for selected members, and view the last result.

### Terms

- **Check instance**: the stored last result of one check definition for one member of its target
  group, or for a global check, on one branch.
- **Full run**: a pipeline run of a proposed change, or a retry of all User checks. Only a full run
  deletes results and validators.
- **Scoped re-run**: a run in a proposed change over part of the check definitions or members, for
  example a re-run of failed checks only. It deletes nothing (FR-026 to FR-029).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A proposed change runs only the affected checks and members (Priority: P1)

A team changes one device on a branch and opens a proposed change. Only the check definitions that
read that device run, and only for that device. Check definitions that the branch does not affect
do not appear in the Checks tab, and the task log says why they did not run.

**Why this priority**: this is the problem the customers report. It removes the wait for unaffected
checks and the merge blocks from failures on nodes the branch does not touch.

**Independent Test**: on a check definition targeting a group of 400 devices, with check instances
on the default branch, change one device on a branch, open a proposed change and count the check
runs and results.

**Acceptance Scenarios**:

1. **Given** a check definition targeting a group of 400 devices, with check instances on the
   default branch, and the device is the root node of the check's query, **When** the branch
   changes one device and the pipeline runs, **Then** the check runs once, for that device, and
   the task log records why.
2. **Given** a check definition whose Python file, `watch` files, query, definition, target group
   and read data the branch does not change, **When** the pipeline runs, **Then** the proposed
   change has no validator for it, and the task log lists it as not run, with the reason.
3. **Given** run A failed `check_vlan_names` for `vlan-10`, and the branch then reverted the change
   to `vlan-10`, **When** a full run (run B) does not select `vlan-10`, **Then** the result for
   `vlan-10` is deleted, the validator is deleted when no results remain, and the check does not
   block the merge.

---

### User Story 2 - A baseline on the default branch (Priority: P2)

After a merge, a change to a check definition, or the first stored fingerprint of a check
definition, checks run on the default branch and create or update check instances. Later proposed
changes can then skip the members the branch does not affect.

**Why this priority**: without check instances on the default branch, the first run of each check
definition in every proposed change runs every member, and User Story 1 reduces only the later
runs.

**Independent Test**: merge a branch that changes one member's data and verify that the check runs
for that member on the default branch and updates its check instance.

**Acceptance Scenarios**:

1. **Given** a merge that changes one member's data, **When** the post-merge selection runs,
   **Then** the check runs for that member on the default branch and updates its check instance.

---

### User Story 3 - Run a check definition from the UI or the API (Priority: P3)

A user or an external CI pipeline runs a check definition on a branch, for every member or for
selected members, and reads the results from the check instances. Users start the run the same
way they run a generator definition today: from a Run action on the definition page or through
the GraphQL mutation.

**Why this priority**: it lets teams validate a branch without a proposed change, and gives
external CI pipelines a way to start checks and read pass or fail.

**Independent Test**: run a check definition for two selected members on a branch, through the UI
and through the GraphQL mutation, and read the check instances of those members.

**Acceptance Scenarios**:

1. **Given** a user with create and update permission on the check instance kind, **When** they
   run a check definition for two selected members on branch `feat-x`, **Then** the check
   instances of those members on `feat-x` hold the new results, and the Checks tab of the open
   proposed change does not change.
2. **Given** an external CI pipeline with an API token, **When** it runs `check_device` on branch
   `feat-x` with `wait_until_completion: true`, **Then** the call returns after every member has
   run, and the pipeline reads pass or fail from the check instances through GraphQL.

---

### User Story 4 - Retries run only their own type (Priority: P4)

A reviewer retries one group of checks in a proposed change, and only that group runs.

**Why this priority**: a retry of User checks today also runs repository checks, which adds wait
time that the reviewer did not ask for.

**Independent Test**: retry each group in a proposed change and list the checks that start.

**Acceptance Scenarios**:

1. **Given** a proposed change, **When** a user retries the User checks, **Then** no repository
   check runs.
2. **Given** a proposed change, **When** a user retries the Repository checks, **Then** no user
   check runs.

---

### Edge Cases

- A check definition selected in one full run and not selected in the next: its validator is
  deleted (FR-006).
- A member that leaves the target group: its result is deleted in the proposed change, and its
  check instance on the default branch remains until a run over every member (FR-014).
- A member that joins the target group: it runs in every run of the proposed change, because the
  branch adds its membership (FR-003).
- A merge into a read-write repository that changes data and delivers a commit: some members run
  twice, as artifact definitions do today. A follow-up card covers this (D3).
- A check that reads data through the SDK client inside its Python code, or from an external
  system: it is not selected when that data changes, the same as artifacts and generators (D11).
- A check definition created through the API: it never gets a fingerprint, so it runs every
  member in every proposed change (D13).
- A global check: it has one check instance. It runs when its query, its definition, its
  dependency files or a node kind that its query reads changes.
- Nodes created by generators in the same pipeline run: this feature does not change how the
  pipeline processes its steps. Any change waits for INFP-305 (see Clarifications).

## Requirements *(mandatory)*

### Functional Requirements

#### Selection in a proposed change

- **FR-001**: System MUST run a check definition in a proposed change only when the branch
  changes one of these:
  - its Python file;
  - a file listed under `watch`;
  - its GraphQL query;
  - its definition, such as the Python file path, the class name, the parameters or the timeout;
  - its target group;
  - data that its query reads, including changes to Profiles.

  A change to the Python file, a `watch` file, the query or the definition runs every member.
- **FR-002**: System MUST select the members of a targeted check the same way as the artifact
  selection for the same branch, query and target group: only the affected members when the
  query selects the member as its root node, and every member when the affected members cannot be
  determined.
- **FR-003**: System MUST run a member that has no check instance on the branch, and the task log
  MUST record that it had none. System MUST also run, in every run of a proposed change, a member
  whose membership of the target group the branch adds, so that a failed result of such a member is
  not deleted by a later run (see Clarifications).
- **FR-004**: System MUST run every member of a check definition that has no fingerprint, and the
  task log MUST record why (D13). After a merge, only that check definition runs every member.
  Other check definitions, artifact definitions and generators of its repository keep their own
  selection. This is narrower than D13, which runs every check definition of the repository (see
  Clarifications). A check definition without a query (possible only when created through the API or
  the UI) runs every member in a proposed change, and runs nothing after a merge or an import (see
  Clarifications).
- **FR-005**: A check definition without `watch` MUST count as changed whenever the branch imports
  a repository commit, because the commit ID is part of its fingerprint (D10). Otherwise, the
  data that the branch changes selects the members.

#### Results and cleanup in a proposed change

- **FR-006**: Only a full run MUST delete anything. A full run deletes:
  - every result of a selected check definition that does not belong to a member it runs, including
    the results of members that left the target group and results from before the upgrade whose
    display label matches no current member;
  - the validator of each check definition it did not select, including check definitions and
    repositories deleted on the branch.

  The task log MUST record each deletion and its reason.
- **FR-007**: A full run MUST keep the validator of each check definition for which it runs at least
  one member, so that a later scoped re-run of failed checks only remains possible. When it selects a
  check definition but runs none of its members, the validator has no results left and is deleted
  (D6).
- **FR-008**: A full run and any other run of the same check definition in the same proposed
  change MUST NOT run at the same time.
- **FR-009**: A failed result on the default branch MUST NOT appear in a proposed change or block
  its merge.
- **FR-010**: Each result MUST reference its check instance, and a re-run MUST find the result
  through that reference. A re-run updates the message, conclusion and severity of the result.
  A result that no check instance references is deleted when its check definition runs (owner
  decision, 2026-12-17, which replaces D7).

#### Check instances

- **FR-011**: System MUST store, on each branch, one check instance for each pair of check
  definition and member, and one for a global check. A check instance has a required relationship
  to its check definition and an optional relationship to its member, and records the conclusion,
  severity, message and time of the last run (D1, D8).
- **FR-012**: A check run MUST register the member's check instance as a subscriber of the query
  group of its query (D10). The check's query registers it, as the query of a generator does, so
  the change is made in the Python SDK.
- **FR-013**: A check run in a proposed change MUST create or update the check instances and their
  subscriptions on the source branch, as artifact generation does.
- **FR-014**: Only a run over every member MUST delete the check instance of a member that left
  the target group (D14).

#### Default branch

- **FR-015**: System MUST run checks on the default branch after a merge through the post-merge
  selection, including the generator cascade and held runs. The `selective_execution_after_merge`
  setting applies to checks (D3).
- **FR-016**: System MUST run every member when a repository import on the default branch creates
  or updates a check definition because its query, its definition or its dependency files changed
  (D3). An import on another branch starts no check run (D5).
- **FR-017**: System MUST run every member once when a check definition gets its first
  fingerprint on the default branch, whether from the first import after the upgrade or from the
  import of a new repository. This MUST NOT happen on other branches. The upgrade itself contains
  no logic for it (D4, D5).
- **FR-018**: A merge that does not affect a check definition with no check instances MUST run
  nothing for it. In a proposed change, a member without a check instance on the source branch
  runs (FR-003), so the first run of that check definition in a proposed change runs every member
  and creates their check instances on the source branch. Later runs of the proposed change select
  members from the branch changes. Every run of a proposed change runs every member of a check
  definition that has no fingerprint or no query (FR-004) (D2).
- **FR-019**: The repository import MUST store the dependency files and the fingerprint of each
  check definition, using its `watch` block (D10). The fingerprint MUST be computed from the same
  inputs as the fingerprint of a generator definition: the query, the content of the Python file
  and of the files under `watch`, the file path, the class name, the parameters and the target
  group. It MUST also include the timeout. A check definition without `watch` MUST also include
  the commit ID. A check definition without `watch` gets the
  same warning in the editor as a generator without `watch`.

#### Running and retrying

- **FR-020**: Users MUST be able to run a check definition the same way they run a generator
  definition: from a Run action on the check definition page that offers all members of the
  target group or selected members, and through a GraphQL mutation shaped like
  `CoreGeneratorDefinitionRun`. The run applies to the branch the user views. It requires create
  and update permission on the check instance kind, checked against the default branch or another
  branch in the same way as for a run of an artifact definition. Its results go to the check
  instances only (D9).
- **FR-021**: The mutation MUST accept `wait_until_completion`, as `CoreGeneratorDefinitionRun`
  does. When it is true (the default), the call returns after the run finishes. When it is false,
  the call returns a task ID at once.
- **FR-022**: A run from the UI or the API on a branch with an open proposed change MUST NOT
  change the Checks tab of the proposed change (D9).
- **FR-023**: A retry of User checks MUST run only user checks, and a retry of Repository checks
  MUST run only repository checks (D12).
- **FR-026**: `CoreProposedChangeRunCheck` MUST accept `check_type: USER` together with
  `validator_id`, with `validator_id` and `check_ids`, and with `retry_failed_only`. This amends the
  earlier statement that a scoped re-run is out of scope, as the work on IFC-3781 asks. Each of
  them is a scoped re-run:
  - `validator_id` runs the check definition of that user validator, for the members that the branch
    selects, as a full run does;
  - `validator_id` with `check_ids` runs the members of those results, whether or not their results
    passed and whether or not the branch selects them (`MemberRunReason.REQUESTED`);
  - `retry_failed_only` runs the members whose result is failure or unknown, in the validator named
    by `validator_id`, or in every user validator of the proposed change that has such a result.
  A result belongs to its member through its check instance (FR-010), never through its name.
  A request that no member can run, or that names a result of a member that left the target group,
  is refused and changes nothing.
- **FR-027**: A scoped re-run MUST NOT delete a result, a check instance or a validator (FR-006). A
  result that it does not run stays, even when its member left the target group or the branch no
  longer selects it. Only a full run removes them.
- **FR-028**: A scoped re-run MUST be refused while the validator has not completed, and when the
  proposed change is not open. It MUST leave the validator failed while a failed or unknown result
  remains that the run does not run, and while the validator failed with no such result and the run
  covers only some members, so that a run of passing members never turns a failed validator into a
  success. A member whose node no longer exists does not run, so its result remains.
- **FR-029**: A scoped re-run MUST store an unknown result for each member it runs before it starts
  the checks, so that a check that never starts stays findable by a later retry of failed results.
  A full run does not do this: it saves each result once, with its final state.

#### Task log

- **FR-024**: The task log MUST record:
  - in the task of each member, why it ran;
  - in the task of each check definition, how many members ran and how many did not, for each
    reason;
  - in the pipeline task, each check definition that did not run, and why.

#### Upgrade

- **FR-025**: A database from the previous release MUST load without errors. No existing node
  gets a required attribute or relationship. Open proposed changes keep their results until their
  next run, which runs every member and replaces them (owner decision, 2026-12-17). A branch must be
  rebased before its user checks and imports work again (research R19).

### Behavior compared with other validator types

`dev/guidelines/checks-pipeline.md` asks a change to the checks pipeline to compare the validator
types and record the differences. This feature changes user checks only, except for the retry
split in FR-023, which also changes what a retry of Repository checks runs.

- **Results of unselected members**: when a full run does not select a member, user checks delete
  its result (D6). Artifact checks keep it as a failure since PR #11724 (INFP-778), merged
  into `develop` on 2026-12-13. The difference is known and intended.
- **Members without a stored record**: a member without a check instance on the branch makes its
  check definition run, even when the branch changes nothing the definition depends on (FR-003,
  FR-018). An artifact definition runs only when the branch changes something it depends on; a
  member without an artifact runs only when its definition runs.
- **Missing fingerprint after a merge**: a check definition without a fingerprint runs alone
  (FR-004). An artifact definition or generator without a fingerprint makes every artifact
  definition and generator of its repository run every member. The difference is intended.
- **Selection**: user checks use the same selection as artifact definitions for the same branch,
  query and target group (FR-002), and the same limits as artifacts and generators for data read
  outside the query (D11).
- **Scoped re-run**: artifact checks and user checks both accept `validator_id`, `check_ids` and
  `retry_failed_only` in `CoreProposedChangeRunCheck`, and both refuse a run while the validator has
  not completed and keep the validator failed while a failed result remains outside the run. Artifact
  checks delete an unresolved check that matches no target in a failed-only retry; user checks delete
  nothing in a scoped re-run (FR-027).
- **Artifact, generator, data, schema and repository validators**: their selection and cleanup do
  not change. Selective regeneration for artifacts and generators is tracked in INFP-669.

### Key Entities

- **Check instance** (new): one for each pair of check definition and member, or one for a global
  check, stored per branch. Required relationship to its check definition, optional relationship
  to its member. Holds the conclusion, severity, message and time of the last run. Subscriber of
  the query group of its query.
- **Check definition** (existing): gains optional attributes for its dependency files, whether
  that list is complete, and its fingerprint, as generator definitions have.
- **Check result** (existing): gains an optional reference to its check instance.
- **User check validator** (existing): one for each check definition in a proposed change, created
  only when the check definition is selected.
- **Query group** (existing): links the nodes that a check query read to the check instance.
- **Full run and scoped re-run** (new terms): the two kinds of runs in a proposed change, defined
  under Terms.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On a branch that changes one member of a 400-member target group, where the member
  is the root node of the query, the check definition runs once, not 400 times.
- **SC-002**: On a branch that changes nothing a check depends on, the proposed change shows no
  validator for that check, and the task log lists it as not run, with the reason.
- **SC-003**: For the same branch, query and target group, a check runs for the same members as an
  artifact definition would regenerate.
- **SC-004**: For every member, the task log states why it ran. For every check definition, the
  task log states how many members ran and how many did not, for each reason.
- **SC-005**: After a re-run, two members with the same display label have two results, and a
  renamed member keeps one result.
- **SC-006**: A database from the previous release loads without errors, its open proposed
  changes keep their results, and the next run creates no duplicate result.
- **SC-007**: A retry of User checks starts no repository check, and a retry of Repository checks
  starts no user check.

## Assumptions

- For a result whose member was not selected, user checks delete it (D6), and artifact checks keep
  it as a failure since PR #11724 (INFP-778) merged. This difference is known and intended, and is recorded
  under *Behavior compared with other validator types*, as `dev/guidelines/checks-pipeline.md`
  requires.
- The reference from a result to its check instance (FR-010) lets future work (INFP-161) update a
  proposed change from a run outside it.
- The first import after the upgrade runs every check once on the default branch. The load equals
  one proposed change today. The release notes state this.
- A repository gets an import only when a branch has a new commit, so a repository that does not
  change after the upgrade keeps check definitions without a fingerprint. Those check definitions
  run every member in every proposed change and after every merge (FR-004), and get no baseline
  run (FR-017). The release notes tell users to add correct `watch` blocks to their check
  definitions and then reimport each repository (see Clarifications).
- The upgrade writes the new core schema on the default branch only. A branch gets it when it is
  rebased. Until then, proposed changes on that branch run every check definition for every member,
  as before the upgrade, and the task log asks for a rebase. A branch sees the check instances that
  the default branch had at its branch point, so the release notes tell users to rebase open
  branches after the first import on the default branch has finished.
- The merge check today refuses any validator that is not successful and accepts a missing
  validator, so deleting a validator removes it as a merge blocker.
- `watch` on check definitions is already in the SDK at the submodule pointer of this branch,
  `80d5153d`.
- The subscriber registration (FR-012) needs a pull request on the Python SDK (D10). While both pull
  requests are open, the submodule pointer here points at the pushed head of the SDK branch; it moves
  to the SDK merge commit before this repository's pull request merges.

### Governance gates

- Database schema: a new core node, optional attributes on the check definition, and an optional
  reference on the check result. The plan decides whether a migration is needed. Signed off
  through the approved design document.
- GraphQL schema: a new mutation to run a check definition, plus the generated types.
- Dependency: the plan decides whether registering the subscriber needs an SDK change.
- Authorization: a run requires create and update permission on the check instance kind, through
  the existing object permissions.
- Not crossed: CI/CD changes and new dependencies.

### Constitution alignment

- II. Branch-Safe by Default: check instances are stored per branch. Proposed-change runs write to
  the source branch, and UI or API runs write to the branch the user views.
- V. Query Performance & Efficiency: the selection reuses the artifact and generator selection.
  Each run writes one more node per member, the check instance.
- VII. Simplicity & Maintainability: no new selection logic and no new setting (D11).

## Clarifications

### Session 2026-12-11

- Q: Where is the last result of a check instance shown: the check definition page, the member's
  page, or both? → A: This release aims for faster proposed change pipelines, not for showing
  check instance results. A dedicated view of the results comes later. For now, it is enough that
  the check instances are available as nodes.
- Q: Is a check that reads nodes created by generators in the same pipeline run selected on that
  run? → A: This feature does not change how the proposed change pipeline processes its steps.
  Any change waits until the CI pipeline redesign (INFP-305) starts.
- Q: Is the subscriber registered in the SDK or in the backend? → A: The same way as for artifact
  definitions and generators today. Artifact definitions register in the backend and generators
  in the SDK, so the spec follows D10, which chose the generator approach (FR-012).
- Q: After a merge, does a check definition without a fingerprint make every check definition of
  its repository run every member, as D13 states? → A: No. Only that check definition runs every
  member (FR-004). The repository-wide rule comes from the first release of the post-merge
  selection, when every definition of a repository lacked a fingerprint together. A definition
  with a fingerprint is already selected when its own code changes, so running it adds no
  safety. Artifact definitions and generators keep the repository-wide rule, because changing it
  is outside this feature.
- Q: How do check definitions get a fingerprint in a repository that receives no import after the
  upgrade? → A: The upgrade does not reimport repositories (D4 stays). The release notes call out
  that users must add correct `watch` blocks to their check definitions and then reimport each
  repository.

### Session 2026-12-14

- Q: A full run selects a check definition but runs none of its members, so no result remains. Does
  it keep the validator (FR-007) or delete it (D6)? → A: It deletes it. FR-007 applies only to check
  definitions for which the full run runs at least one member. A validator with no results holds no
  failed check to re-run, and an empty validator would show as passed.
- Q: The first run creates a check instance for a member that the branch added to the target group,
  so later runs no longer see it as missing. Can a later run delete its failed result? → A: No. A
  member whose target group membership the branch adds counts as impacted in every run of the
  proposed change (FR-003). When the branch diff changes the members of a target group, each run
  compares the members of that group on the source branch with its members on the destination
  branch, and a member found only on the source branch counts as added.
- Q: A check definition without a query has no fingerprint, so FR-004 would run every member after a
  merge. Does it? → A: No. Only a definition created through the API or the UI can lack a query, and
  a check run reads the query from the Python class, not from the definition. In a proposed change it
  is always selected with the reason "no query" and runs every member; the task log of each member
  that has a subscribed check instance gives the reason "every member" with the detail "the check
  definition has no query". After a merge or an import it runs nothing and the
  task log records one line for it; it never gets a baseline, so proposed changes keep running every
  member of it.
- Q: Does the run mutation accept the name of the check definition? → A: Yes. `id` takes the ID or
  the name, as the artifact generation endpoint does, because an external CI pipeline knows the name.

## Out of Scope

- An instance-wide setting to turn off selective check runs (rejected, D11), and a per-check option
  to always run (deferred, D11).
- The import of `targets` and `class_name`, already fixed in #11045.
- Retrying all failed user checks of a proposed change from the summary or the group menu of the CI
  Pipeline tab. The backend accepts `retry_failed_only` without `validator_id` (FR-026); only the
  menu of a user validator and the card of a check use it.
- Tagging a run of a check definition with the members it runs for, so that it appears in the Tasks
  tab of each member. On Prefect 3.9.8 a flow run accepted 200,000 tags in a test, but the events of
  its state changes carry a limited number of related resources (100 by default, 500 in the Infrahub
  image) and leave out tags first, and a target group has no upper size, so the number of tags cannot
  be bounded.
- UI or API runs that update proposed change validators, and retrying one member from the task log
  (INFP-161).
- Re-running checks when the branch changes after the pipeline ran (INFP-523).
- Selective regeneration for artifacts and generators (INFP-669).
- The CI pipeline redesign (INFP-305). That work ships separately.
- Running checks from a node's page.
- A dedicated view of check instance results, on the check definition page, the member's page or
  elsewhere. In this release, check instances are available as nodes only (see Clarifications).
- Any change to how the proposed change pipeline processes its steps, including checks that read
  nodes created by generators in the same pipeline run (INFP-305).
- The artifact and generator parts of #11414.
- From INFP-752:
  - a check action for trigger rules, and what happens when such a check fails (use case 4, open
    question 4);
  - a new `infrahubctl` command that starts a run in Infrahub (open question 5);
  - the `infrahubctl check` bug with query variable names (SDK #445);
  - confirming the use cases with customers (goal 1), which is product work and not part of the
    build.

## Follow-ups

- A `dev/knowledge/` file for user checks, and an update of
  `dev/knowledge/backend/selective-merge-regeneration.md` to cover checks.
- Update INFP-506 to remove the instance-wide setting goal and the `targets` and `class_name` goal.
- A card to skip a held post-merge run when the import after the push already ran every member,
  for artifacts, generators and checks.
- Documentation and release notes:
  - when a check runs;
  - how to declare `watch` for a check;
  - that merges and imports on the default branch now start check runs;
  - that the first import after the upgrade runs every check once;
  - that users must add correct `watch` blocks to their check definitions and then reimport each
    repository, because a check definition without a fingerprint runs every member in every
    proposed change.
