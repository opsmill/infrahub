# Feature Specification: View Internal and Scheduled Background Flows in the Tasks View

**Feature Branch**: `dp-20261201-surface-background-flows-infp-624`
**Created**: 2026-12-01
**Status**: Draft
**Input**: User description: "INFP-624"
**Jira**: [INFP-624](https://opsmill.atlassian.net/browse/INFP-624)

## Clarifications

### Session 2026-12-01

- Q: Who should be able to view internal flow runs and the scheduled-flow summary? → A: The same accounts that can open the Tasks view today. No new permission.
- Q: Which time period do the failure count and the recent runs of a scheduled flow cover? → A: The last 24 hours.
- Q: Where does the operator open the scheduled-flow summary? → A: In a separate tab of the Tasks view. The default tab stays unchanged.
- Q: The default list already shows some event-driven internal flow runs today. Does it keep them? → A: Yes. The default list stays exactly as it is, and it never shows scheduled flow runs (found during planning; see research.md R2).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Find a failed or stalled background flow (Priority: P1)

As an Infrahub operator, I want to list Infrahub's internal and scheduled background flows in the Tasks view and filter them by workflow type, so that I can see that a flow such as the Git repository sync or the deadlock cleanup has failed, been cancelled or stopped running, without querying the Prefect API or the database.

**Why this priority**: This is the problem the ticket reports. In one production incident, a lock stayed held for more than 10 days, and the flow that clears it was not visible in the product ([INFP-624](https://opsmill.atlassian.net/browse/INFP-624)). Every other story builds on a list of background flow runs that the operator can reach.

**Independent Test**: Open the Tasks view on an instance where the scheduled flows have run. Select the internal workflow type. Check that the runs of the Git repository sync and the deadlock cleanup appear with their state and timestamp.

**Acceptance Scenarios**:

1. **Given** the Tasks view is open with its default filters, **When** the operator does not change any filter, **Then** the list shows the same runs as before this feature and no runs of scheduled flows.
2. **Given** the Tasks view is open, **When** the operator filters by the internal workflow type, **Then** the list shows runs of internal flows, including the Git repository sync and the deadlock cleanup.
3. **Given** an internal flow run is in the list, **When** the operator views it, **Then** the operator sees the flow name, its workflow type, the run state and the time of the run.
4. **Given** an internal flow run is in the list, **When** the operator selects it, **Then** the operator can open the logs of that run.
5. **Given** a run of an internal flow failed or was cancelled, **When** the operator views the list, **Then** the failed or cancelled state is visibly different from a completed state.
6. **Given** the operator filters by the internal workflow type and also by a state such as failed, **When** the list loads, **Then** the list shows only internal flow runs in that state.

---

### User Story 2 - Review each scheduled flow in one summary (Priority: P1)

As an Infrahub operator, I want one summary row for each scheduled flow with its schedule, the state and time of its latest run, and its number of failures, so that I can judge the health of a recurring flow without reading its individual runs.

**Why this priority**: The ticket counts about 2,880 runs per day from two flows that run every minute ([INFP-624](https://opsmill.atlassian.net/browse/INFP-624)). The workflow catalogue has four such flows, so about 5,760 runs per day. A list of raw runs hides a stalled flow among thousands of rows. A summary shows it at once.

**Independent Test**: Open the scheduled-flow summary on an instance where the Git repository sync has run. Check that its row shows the schedule, the latest run state and time, and a failure count, and that selecting the row shows its runs from the last 24 hours.

**Acceptance Scenarios**:

1. **Given** internal flows that run on a schedule exist, **When** the operator opens the scheduled-flow tab of the Tasks view, **Then** each scheduled flow appears once with its name, its schedule, the state and time of its latest run, and the number of failed and cancelled runs in the last 24 hours.
2. **Given** a scheduled flow has recent failed or cancelled runs, **When** the operator views the summary, **Then** that flow's row shows the failures more prominently than a row with none.
3. **Given** a scheduled flow row in the summary, **When** the operator selects it, **Then** the operator sees the runs of that flow from the last 24 hours, including failed and cancelled runs, and can open the logs of each run.
4. **Given** a scheduled flow has not run at all, **When** the operator views the summary, **Then** its row shows that no run has happened, instead of showing a blank state.

---

### User Story 3 - Keep the default Tasks view unchanged (Priority: P2)

As an existing Infrahub user, I want the default Tasks view to keep showing only the runs it shows today, so that scheduled flow runs do not fill the list I already use.

**Why this priority**: The ticket requires that internal flows stay hidden by default. Today, the default list already shows the runs of some event-driven internal flows, such as the proposed-change checks, because these flows add the tag that the default list filters on while they run. Those runs stay in the default list. All other internal flow runs, including every scheduled flow run, stay hidden. Without this, about 5,760 runs per day from the every-minute flows would bury user-triggered runs.

**Independent Test**: Open the Tasks view with no filter selected before and after the feature is available. Check that the list, its columns and its filters give the same result for user-triggered and core workflows.

**Acceptance Scenarios**:

1. **Given** the Tasks view is opened with no filter, **When** the list loads, **Then** it contains no runs of scheduled flows, and the same runs as before this feature.
2. **Given** a user opens a Tasks view link saved before this feature, **When** the page loads, **Then** it shows the same runs as before.
3. **Given** the operator selects the internal workflow type, **When** the operator clears that selection, **Then** the list returns to its default content.

---

### Edge Cases

- A scheduled flow ran before the operator opened the view and has never failed: the summary shows a failure count of zero, not an empty cell.
- A flow is configured to cancel a new run while a previous run is still active, and the previous run hangs: the later runs are cancelled. The cancelled runs must be visible, so that the operator can tell the flow is stalled ([INFP-624](https://opsmill.atlassian.net/browse/INFP-624)).
- Internal flow runs have no branch and no related node: the view shows these fields as empty without an error.
- The number of internal flow runs is very large, as in a stuck deployment that produced 283,329 events ([Slack, 2026-07-22](https://opsmillworkspace.slack.com/archives/C09CD90PKRS/p1784737938125469)): the list loads in pages and the summary remains usable.
- A new internal flow is added in a later release: it appears under the internal workflow type without a change to the filter.
- An operator selects a workflow type that has no runs: the view shows an empty list with a message, not an error.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Operators MUST be able to filter the Tasks view by workflow type, with at least the types for user-triggered, core and internal workflows.
- **FR-002**: When the operator selects the internal workflow type, the Tasks view MUST list runs of internal flows, including recurring flows and event-driven flows.
- **FR-003**: The default Tasks view, with no workflow type selected, MUST list the same runs as it does before this feature. It MUST NOT list runs of scheduled flows, or runs of internal flows that it does not list today.
- **FR-004**: For each run of an internal flow, the view MUST show the flow name, the workflow type, the run state, the time of the run and a link to the logs of the run.
- **FR-005**: Failed and cancelled runs MUST be visibly different from completed runs in both the list and the summary.
- **FR-006**: The Tasks view MUST provide, in a separate tab, a summary with one row for each scheduled internal flow, showing the flow name, its schedule, the state and time of its latest run, and the number of failed and cancelled runs in the last 24 hours.
- **FR-007**: Operators MUST be able to open, from a summary row, the runs of that flow from the last 24 hours, including failed and cancelled runs.
- **FR-008**: The workflow type filter MUST be based on the workflow type that each flow already has. It MUST NOT depend on a fixed list of flow names.
- **FR-009**: The workflow type filter MUST work together with the existing Tasks filters, such as state.
- **FR-010**: The view MUST NOT offer actions that change a flow, its schedule or its concurrency, and MUST NOT offer an action to start a flow.
- **FR-011**: Any account that can open the Tasks view MUST be able to view internal flow runs and the scheduled-flow summary. This feature adds no new permission.

### Key Entities

- **Workflow type**: The category of a flow: user-triggered, core or internal. Each flow has one type. The internal type groups the flows that Infrahub runs for its own operation.
- **Internal flow**: A background flow that Infrahub runs for its own operation, either on a schedule or in response to an event. Examples are the Git repository sync and the deadlock cleanup.
- **Scheduled flow**: An internal flow with a recurring schedule. Its attributes are its name, its schedule, its concurrency behavior when a run is still active, and its runs.
- **Flow run**: One execution of a flow. Its attributes are the flow name, the workflow type, the state, the start time, and the logs.
- **Scheduled-flow summary row**: The latest run state and time, and the number of failed and cancelled runs in the last 24 hours, for one scheduled flow.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator can find out whether the Git repository sync and the deadlock cleanup are running, and the state of their latest run, in the Tasks view in under 1 minute, without using the Prefect API or the database.
- **SC-002**: After a scheduled flow fails or is cancelled, its failure is visible in the summary on the next time the operator opens or refreshes the view.
- **SC-003**: With no filter selected, the Tasks view shows 0 runs of scheduled flows and shows the same runs as before this feature.
- **SC-004**: 100% of the internal flows in the workflow catalogue appear under the internal workflow type, with no flow name listed in the filter definition.
- **SC-005**: On an instance where the four every-minute flows have run for 24 hours, the summary shows one row for each of these flows, not about 5,760 runs.

## Assumptions

- Access follows the Tasks view (FR-011). The ticket says to "consider gating behind admin perms" ([INFP-624](https://opsmill.atlassian.net/browse/INFP-624)). Internal flow runs show system activity, not infrastructure data, so this spec adds no permission. A permission can be added later if a customer asks for one.
- The ticket counts 16 hidden internal flows, 4 of them recurring. The workflow catalogue in this repository has more internal flows with a schedule (the Git repository sync, the deadlock cleanup, the anonymous telemetry send, the webhook configuration, the zombie flow run cleanup, the read-only repository reference check and the merge watcher). The spec uses the catalogue as the source and sets no fixed count.
- Showing the schedule of each flow requires information about the scheduled deployment of that flow. The ticket lists this as "optionally expose the scheduled deployments", and its acceptance criteria require the schedule to be shown. This spec treats the schedule as required.
- The summary and the runs of each scheduled flow cover the last 24 hours. This period includes at least one run of each daily flow, such as the anonymous telemetry send and the webhook configuration. Older runs stay available in the run list filtered by the internal workflow type.
- The operator's view of logs reuses the existing way of opening the logs of a task.
- Out of scope, as stated in the ticket: replacing the Prefect UI, changing schedules or concurrency, and a "trigger now" action, which the ticket lists as a possible follow-up.
- Related internal work: [INFP-709](https://opsmill.atlassian.net/browse/INFP-709), which the ticket names as the same gap in the systems OpsMill runs itself.
