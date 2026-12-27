# Feature Specification: Run user-defined checks from the UI

**Feature Branch**: `ple-check-definition-run-ifc-3779`

**Created**: 2026-12-17

**Status**: Draft

**Input**: User description: "Add a Run action on the check definition page, as for generator and artifact
definitions. Make the CI Pipeline tab run user-defined checks correctly and say what each action runs. Add a Run
action on a node's page for each check whose target group contains the node, with a tooltip that says the run covers
this node only, and refactor the existing generator action where needed."

**Jira**: [IFC-3779](https://opsmill.atlassian.net/browse/IFC-3779), epic
[IFC-3720](https://opsmill.atlassian.net/browse/IFC-3720)

**Depends on**: backend pull request [#12068](https://github.com/opsmill/infrahub/pull/12068), which adds the
mutation that runs a check definition on a branch. This work is stacked on that branch.

**Relation to the parent spec**: [ifc-3720-selective-user-checks](../ifc-3720-selective-user-checks/spec.md) plans
the Run action on the check definition page in its Phase 13 (tasks T107 to T114). This spec takes over that phase,
and adds the Run action on a node's page, which the parent spec lists as out of scope. The parent spec does not
change.

## Clarifications

### Session 2026-12-17

- Q: Does the UI read the permission decision for the branch the user views, as the backend checks it? → A: Yes.
  The object permission query runs on the branch the user views, and the backend answers with a decision for that
  branch (allowed, allowed on the default branch only, allowed on other branches only, or denied). The UI turns it
  into allowed or not with a reason, and refuses edits on a merged branch.
- Q: Does the labelling rule of the CI Pipeline tab apply to the validator rows of every check type, or only to
  user-defined checks? → A: Every check type. Every validator row other than an artifact definition's runs its whole
  check type, so each is labelled with its type.
- Q: Should the Run actions say that the results go to the check instances and not to an open proposed change? → A:
  No. The Run actions of generator and artifact definitions do not say where their results go either, and none of
  them changes a proposed change's CI Pipeline tab. The notification links to the run's task, as for generators.
- Q: Which words does the Run popover use for the nodes of the target group? → A: "All targets" and "Selected
  targets", for check definitions and generator definitions alike, so the generator definition page does not change.
  The descriptions under them say "members of the target group", as they do today.
- Q: Do the group menus of the CI Pipeline tab name their scope too? → A: Yes. Each group's action names its group:
  "Run all artifact checks", "Run all Generator checks", "Run all user-defined checks" and "Run all system checks".
  The summary's "Run all checks again" stays, because it already says what it runs.
- Q: (code review) Do the fixes made for checks on a node's page also apply to generators? → A: Yes. A generator
  item on a node's page had the same gap: reopening the Actions menu while its request was pending enabled it again,
  so FR-012 now requires it to stay disabled. The run-started notification is one shared component, so the task link
  in the generator definition and instance pages' notification takes the shared link style.

### Session 2026-12-18

- Q: (code review) Must the Generators section behave as the Checks section when its list fails to load, and when
  the request for the permission to edit the default branch fails? → A: Yes. Both sections are in one Actions menu,
  so they must behave the same. Before, the Generators section was hidden in both cases. Now it shows a disabled
  "Could not load Generators" item when its list fails to load, and it stays shown on the default branch when the
  permission request fails; the backend still refuses a run that the user may not start. FR-012 records this.
- Q: What do the Run actions do on a branch whose schema has no check instance kind? → A: A branch
  created before the upgrade has no such kind until it is rebased. The Run action on the definition page is disabled
  with a tooltip that asks the user to rebase the branch, and the node page's Checks section does not appear
  (FR-005, FR-014).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Run a check definition from its page (Priority: P1)

A network engineer changes the query of a check, its Python file or its target group, and wants to know at once
whether the members of the target group still pass. From the check definition's page, they run the check on the
branch they view, for every member of the target group or for the members they choose, and follow the run in its
task.

**Why this priority**: this is the Run action that the parent spec requires (FR-020 there). Without it, a user can
run a check definition only through the GraphQL API or by opening a proposed change.

**Independent Test**: on a branch, open a check definition that has a target group, run it for two chosen members,
then open the task from the notification and confirm that it ran for those two members.

**Acceptance Scenarios**:

1. **Given** a check definition with a target group and a user allowed to run it, **When** they choose Run, then
   "All targets", **Then** a run starts for every member of the target group on the branch they view, and a
   notification links to its task.
2. **Given** the same check definition, **When** they choose Run, then "Selected targets", pick two members and
   confirm, **Then** a run starts for those two members only.
3. **Given** a check definition without a target group (a global check), **When** the user chooses Run, **Then**
   the run starts at once, with no choice of members, and a notification links to its task.
4. **Given** a user who is not allowed to run checks on this branch, **When** they view a check definition's page,
   **Then** the Run action is disabled and its tooltip says why.
5. **Given** a run request that the backend refuses, **When** the user starts it, **Then** a notification shows
   the reason the backend gave.

---

### User Story 2 - Run a check for one node from the node's page (Priority: P2)

A network engineer edits a device and wants to check only that device before they open a proposed change. In the
Actions menu of the device's page, they view the checks whose target group contains the device and run one of them
for this device only. Before they choose the item, its tooltip tells them that the run covers this device only, not
every member of the target group. The generator items in the same menu get the same tooltip, because they also run
for this node only.

**Why this priority**: it shortens the loop between editing a node and validating it, but it depends on the run
that User Story 1 builds, and a user can already run the whole check from its definition page.

**Independent Test**: open the page of a node that is a member of a targeted check's group, run the check from the
Actions menu, and confirm in the task that it ran for that node only.

**Acceptance Scenarios**:

1. **Given** a node that is a member of the target group of check definition `check_device`, **When** the user
   opens the Actions menu of the node's page, **Then** a "Checks" section lists "Run check_device".
2. **Given** that item, **When** the user hovers over it or moves the keyboard focus to it, **Then** a tooltip
   says that the run covers this node only and names the target group that the item does not run for.
3. **Given** that item, **When** the user chooses it, **Then** a run of `check_device` starts for this node only,
   and a notification names the check and the node and links to the task.
4. **Given** a check definition whose target group holds nodes of this node's kind but not this node, **When** the
   user opens the Actions menu, **Then** the item is disabled and its tooltip says that the node is not a member of
   the target group.
5. **Given** a global check, **When** the user opens the Actions menu of any node, **Then** the global check does
   not appear.
6. **Given** a generator definition that targets the node, **When** the user hovers over or focuses its "Run"
   item, **Then** a tooltip says that the run covers this node only.

---

### User Story 3 - CI Pipeline tab actions say what they run, and run only that (Priority: P3)

A reviewer of a proposed change reruns checks from the CI Pipeline tab. Each action's label and description say
what it runs, at every level: the summary, a group of validators, a validator row and a check card. Starting
user-defined checks no longer marks the system checks as running, and the other way round, because the backend now
runs each type alone.

**Why this priority**: the backend in #12068 already runs each check type alone. The tab still blocks one type
while the other runs and describes a pairing that no longer exists, so users wait for nothing and read wrong text.
No new capability is added.

**Independent Test**: in a proposed change, run the user-defined checks while the system checks are not running and
confirm that the System checks group stays available, and that every action's text names only what it runs.

**Acceptance Scenarios**:

1. **Given** user-defined checks that run, **When** the user opens the System checks group menu, **Then** its
   "Run all system checks" action is available.
2. **Given** the System checks group, **When** the user reads the description of its "Run all system checks"
   action, **Then** it does not say that it also runs user-defined checks.
3. **Given** a user-defined check's validator row, **When** the user opens its menu, **Then** the action is labelled
   "Run all user-defined checks", and its description says that it runs every user-defined check that the branch
   affects, not only this one.
4. **Given** a user-defined check's validator or check card, **When** the user opens its menu, **Then** it offers
   "Run again" and "Retry failed" on the validator, and "Retry" or "Run again" on a single check, because the backend
   accepts them since [IFC-3781](https://opsmill.atlassian.net/browse/IFC-3781).

---

### User Story 4 - Readable task names for check runs (Priority: P4)

A user opens the task list after a run and reads a name for each check run instead of the workflow's internal
identifier.

**Why this priority**: it is a small label change, and the run works without it.

**Independent Test**: start a run from a check definition's page and from a proposed change, then confirm that the
task list shows a readable name for each task.

**Acceptance Scenarios**:

1. **Given** a run started from a check definition's page or a node's page, **When** the user opens the task list,
   **Then** each task of that run has a readable name.
2. **Given** a task that ran before this change with a workflow that no longer exists, **When** the user opens the
   task list, **Then** it keeps the name it had.

### Edge Cases

- A check definition's target group has no members: "All targets" starts a run that has nothing to check, and the
  member picker of "Selected targets" lists nothing, so the user cannot confirm it.
- A node is a member of the target groups of several check definitions: the Checks section lists one item per
  check definition.
- A node is in a group only through a parent group: membership counts direct members only, as for generators, so
  the item does not appear.
- The user views the default branch without the permission to edit it: the Run action on the definition page is
  disabled with that reason, and the node page's Checks section does not appear, as the Generators section does not.
  When the request for that permission fails, the Run action and both sections stay available, and the error
  notification shows the backend's refusal.
- The check definition is deleted, or a run of it is already in progress, between the page load and the run: the
  backend's answer is shown in the error notification.
- The user starts a run, then starts a second one before the first request returns: the item or button that sent
  the request is disabled until the request returns. The other items stay available.
- A check definition or a node has a long name: the menu item, tooltip and notification show it in full or
  truncate it as the other menu items and notifications of the page do.

## Requirements *(mandatory)*

### Functional Requirements

#### Run action on a check definition's page

- **FR-001**: Users MUST be able to run a check definition from its page, on the branch they view.
- **FR-002**: For a check definition with a target group, the Run action MUST offer "All targets" and "Selected
  targets". "Selected targets" MUST offer only members of the target group, and MUST require at least one before
  the run can start.
- **FR-003**: For a check definition without a target group, the Run action MUST start the run at once, with no
  choice of members.
- **FR-004**: The run MUST start without waiting for it to finish. When the backend accepts the request, a
  notification MUST link to the run's task. When it refuses it, a notification MUST show the reason it gave.
- **FR-005**: The Run action MUST be disabled, with a tooltip that gives the reason, when the user is signed out,
  when the schema of the branch they view has no check instance kind (a branch created before the upgrade and not
  rebased since; the tooltip reads "Rebase this branch to bring it up to date with the default branch, then run
  checks."), when their account lacks the create and update permissions on check instances for the branch they
  view, or when the branch is the default branch and their account lacks the permission to edit it. These are the
  conditions under which the backend refuses the run.
- **FR-006**: While a run request is being sent, the action that sent it MUST be disabled.

#### Run action on a node's page

- **FR-007**: The Actions menu of a node's page MUST show a "Checks" section, after the "Generators" section, with
  one "Run <check definition name>" item for each check definition whose target group directly contains the node.
- **FR-008**: The section MUST also list, disabled, each check definition whose target group holds nodes of the
  node's kind but not this node. Its tooltip MUST say that the node is not a member of the target group and name
  the group, as the Generators section does.
- **FR-009**: Check definitions without a target group MUST NOT appear in the section.
- **FR-010**: Choosing an item MUST run that check definition for this node only.
- **FR-011**: An enabled item MUST show a tooltip, on hover and on keyboard focus, saying that the run covers this
  node only and not every member of the target group, and naming the group.
- **FR-012**: The "Run" items of the Generators section MUST show the same kind of tooltip, and each item MUST stay
  disabled while the request it sent is pending, as FR-013 requires for checks. The Generators section MUST also
  behave as the Checks section in two cases (see Clarifications, session 2026-12-18):
  - When its list of Generator definitions fails to load, it MUST show one disabled item, "Could not load
    Generators", with the tooltip "Open the menu again to retry."
  - On the default branch, when the request for the permission to edit the default branch fails, it MUST stay shown.

  Apart from these, the Generators section MUST NOT change.
- **FR-013**: When the backend accepts the request, a notification MUST name the check definition and the node and
  link to the task. When it refuses it, a notification MUST show the reason. Only the item that sent the request
  MUST be disabled while it is sent.
- **FR-014**: The section MUST NOT appear when the user cannot run check definitions on the branch they view, under
  the conditions of FR-005 (including a branch whose schema has no check instance kind), or when no check
  definition lists the node. When the list of check definitions that target the node fails to load, the section
  MUST show one disabled item, "Could not load checks", with the tooltip "Open the menu again to retry."
- **FR-015**: Menu items elsewhere in the application MUST keep their current tooltip behavior: a tooltip on an
  enabled item appears only where an item asks for it.

#### CI Pipeline tab of a proposed change

- **FR-016**: Starting user-defined checks MUST NOT mark the repository checks as running or block their actions,
  and starting repository checks MUST NOT do so for user-defined checks.
- **FR-017**: An action that requests both user-defined and repository checks MUST send a request for each type.
- **FR-018**: The descriptions of user-defined checks and repository checks, and of the System checks group's "Run
  all" action, MUST NOT say that one type runs the other.
- **FR-019**: Each action's label and description MUST state what it runs. Every validator row whose action runs
  every check of its type, and not only that validator, MUST be labelled with that type, for example "Run all
  user-defined checks". This applies to every check type other than artifacts. Each group's action MUST name its
  group, for example "Run all system checks". The notification that confirms a run MUST name the same scope as the
  action's label. The description for user-defined
  checks MUST say that the run covers the checks the branch affects, and can remove the results of checks that it no
  longer selects.
- **FR-020**: User-defined checks MUST offer "Run again" and "Retry failed" on their validator, and "Retry" or "Run
  again" on a single check. The backend accepts them since [IFC-3781](https://opsmill.atlassian.net/browse/IFC-3781),
  which replaces the earlier rule that the tab offers neither.
- **FR-021**: The CI Pipeline tab MUST NOT start the run of FR-001, because that run updates check instances only
  and leaves the proposed change's checks unchanged (parent spec FR-022).

#### Task list

- **FR-022**: The task list MUST show a readable name for the tasks of the new check workflows: the run request,
  the run trigger and the run of one check definition.
- **FR-023**: The task list MUST keep the names of the check workflows that the backend removed, for tasks that ran
  before this change.

#### Test data

- **FR-024**: The demo repository that developers and the end-to-end tests load MUST include a check definition
  with a target group, so that "Selected targets" and the node page's Checks section can be tested and shown.

### Key Entities

- **Check definition**: a user-defined check from a Git repository. It has a name, an optional target group, and
  a query. Without a target group it is a global check.
- **Target group**: the group whose members a check definition runs for.
- **Member**: a node of the target group, directly in the group.
- **Check instance**: the result of one check definition for one member (or for a global check) on one branch. A run
  from this feature updates check instances only.
- **Validator**: the record of one check type, or one check definition, in a proposed change's CI Pipeline tab.
- **Task**: the record of a run, which the user opens from a notification or the task list.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From a check definition's page, a user starts a run for every member in two actions (Run, then All
  members), and opens its task in one more.
- **SC-002**: From a node's page, a user starts a run of a check for that node in two actions (open the Actions
  menu, choose the item).
- **SC-003**: Every enabled "Run" item in a node's Actions menu, for generators and checks, states before it is
  chosen that it runs for this node only.
- **SC-004**: In the CI Pipeline tab, no action's label or description names a check type, a definition or a check
  that the action does not run.
- **SC-005**: In the CI Pipeline tab, starting one check type never makes the actions of another check type wait.
- **SC-006**: Every task that a run from this feature creates has a readable name in the task list.

## Assumptions

- The backend of #12068 is merged, or this branch stays stacked on it until it is.
- The run's results are read from the task log or from the check instance nodes. A view of check instance results
  is out of scope, as in the parent spec.
- Membership of a node in a target group counts direct members only, as the Generators section counts it.
- The permission check in the UI uses the decision for the branch the user views, as the backend does (see
  Clarifications). A refusal that the UI did not predict is still shown in the error notification of FR-004 and
  FR-013.

## Out of Scope

- Retrying all failed user-defined checks of a proposed change from the summary or the group menu of the CI Pipeline
  tab. The backend accepts it since [IFC-3781](https://opsmill.atlassian.net/browse/IFC-3781); only the validator
  menu and the check cards use it.
- Starting the run of FR-001 from the CI Pipeline tab (parent spec FR-022).
- A view of check instance results.
- Changes to the Run actions on a generator definition's page and on a generator instance's page, apart from sharing
  their parts with checks: their run notification uses the shared notification, whose task link has the shared link
  style. The definition page's Run checks only that the user is signed in; whether it should also check the default
  branch is not decided.
- Global checks on a node's page.
