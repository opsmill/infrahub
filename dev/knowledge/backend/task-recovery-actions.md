# Task Recovery Actions

> Part of: `dev/knowledge/backend/` | Related: [Async Tasks](async-tasks.md), [Webhooks](webhooks.md), [ADR-0014](../../adr/0014-generic-per-task-recovery-actions.md)

Which task runs expose Retry and Cancel in the task history, and how each task type carries out a
retry.

## Availability

A task run exposes recovery actions through the `available_actions` field of the GraphQL `Task`
type. `TaskActionGenerator` (`graphql/queries/task_actions.py`) derives the action set from the
run's workflow name and current state, with one rule per task type. The state of a finished artifact
check task does not say whether a check failed, so the task query then turns the retry down with the
reason it would be refused (`TaskActionGenerator.refuse_retry`). `InfrahubTaskRetry` and
`InfrahubTaskCancel` carry the actions out and apply the same rules again, so an action that no
longer applies is refused.

| Task type | Workflows | Retry | Cancel |
|-----------|-----------|-------|--------|
| Webhook delivery | `WEBHOOK_SEND` | Once the delivery has settled, or is being cancelled | While the delivery is in flight |
| Artifact check | `GIT_REPOSITORIES_CHECK_ARTIFACT_CREATE`, `REQUEST_ARTIFACT_DEFINITION_CHECK` | Once the run has finished, when it left a failed or unfinished check that can run again | Not offered |

Any other task type exposes no action. The delivery-specific behavior is in
[Webhooks](webhooks.md#delivery-operability).

## Retry dispatch

`InfrahubTaskRetry` checks that retry applies to the run, then hands the run to the first
`TaskRetryHandler` whose `supports()` accepts it (`graphql/mutations/task.py::TaskRetryDispatcher`).
The handler owns the authorization and the resubmission of its task type. It returns the run that
the task history lists for the retry, or none, and the mutation returns that run as `task`. To make
a task type retryable, add its availability rule to `TaskActionGenerator` and its handler to
`build_task_retry_dispatcher`.

The frontend shows one Retry button for every task type and words its confirmation from the workflow
of the task (`frontend/app/src/entities/tasks/ui/task-actions.tsx`). Its default wording says that
the retry creates a new task with the same settings. Give a task type its own wording there when its
retry does something else, as the artifact check retry does. The three task details pages render
the button: the page of the task history renders `TaskActions` in its title, and the pages under an
object and under a proposed change render it through `TaskDetailsHeader`
(`frontend/app/src/entities/tasks/ui/task-details-header.tsx`).

The frontend hides an action that is unavailable, with one exception. The run of an artifact check
task does not show whether a check failed, so the Retry button of such a task stays visible when the
retry is unavailable: it is disabled and its tooltip gives `unavailability_reason`.

## Artifact check retry

Do not retry an artifact check task by replaying the parameters stored with its run. They hold the
repository commit of the earlier run. A replayed run of one target also runs outside the lock of the
artifact definition, does not check that the proposed change is open and does not update the
conclusion of the validator. The handler submits the request that `CoreProposedChangeRunCheck`
submits for a failed-only retry. Both build it with
`proposed_change/check_run.py::CheckRunRequestBuilder`, which validates the selection of checks, the
state of the proposed change, and that the validator and the checks belong to it.

`ArtifactRetryPermissionGuard` checks default-branch view access to `CoreProposedChange`,
`CoreArtifactValidator` and `CoreArtifactCheck` before the task query or either retry mutation
reads check results. These kinds are branch-agnostic. A missing grant produces the same refusal
regardless of the check outcome. The guard applies to `CoreProposedChangeRunCheck` when
`retry_failed_only` is true.

- A `git-repository-check-artifact-create` task retries the check of its target. That is the check
  the run names in `check_id`. When the run names none, it is the validator's check of the same
  artifact. A name match is sufficient only for a single check without an artifact. The pipeline
  carries the task's `target_id` as `retry_target_id` through the refresh and definition workflows.
  The worker verifies that the check still matches this target and limits rendering to that ID,
  even when several targets share a display label.
- An `artifacts-generation-validation` task retries every failed or unfinished `CoreArtifactCheck`
  of the validator of its artifact definition. The validator's generic `checks` relationship can
  also contain other kinds of checks, which do not make a definition eligible for retry.

The task history reads the result of a task from the state of its run, and the flow that checks a
target records a failed render in the check and ends in a completed state. Whether a finished task
can be retried is therefore read from its check and its validator
(`proposed_change/artifact_task_retry.py::ArtifactTaskRetryPlanner`). The retry is refused in these
cases, in this order:

- The parameters of the run do not name a validator.
- The validator or the check is not found.
- The check of a target task passed.
- The checks of the validator are not complete. The flow refuses a failed-only retry of such a
  validator after the mutation has returned, so the retry is refused first. This also refuses a
  retry while the checks of the validator are still running.
- The validator passed, or the validator of a definition task has no failed or unfinished check.
- The proposed change is not found, or is not open.

The task query and the mutation share the planner. The query reports a refused retry as unavailable,
with the reason as `unavailability_reason`, and the mutation returns the same reason as its error
and submits nothing. The query runs the planner only when it selects `available_actions`, and the
planner reads the validators, checks and proposed changes of all the tasks of a page together, so
the number of database queries does not grow with the number of tasks. Keep both properties when
changing it: a page of the task history can hold one task per artifact target.

The mutation returns no `task` for an artifact check retry. The request goes to a run of
`REQUEST_PROPOSED_CHANGE_PIPELINE`, an internal workflow, which the task list shows only when its
type filter is set to Internal or All.
