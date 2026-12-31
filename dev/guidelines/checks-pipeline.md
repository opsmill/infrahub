# Checks pipeline scope

> Part of: `dev/guidelines/` | Related: [Backend checklist](backend/checklist.md)

Before changing Infrahub's proposed-change checks or CI pipeline, investigate whether the same
behavior applies to other validator and check types. This guideline covers the product's validation
pipeline; repository build and test workflows have separate concerns.

- Compare artifact, data, generator, repository, and user validators with the branch's pre-merge
  schema checks. Include related background work when it shares the behavior being changed.
- Trace the shared schema, API, execution, and UI paths before adding a type-specific path. Check
  whether inputs, result states, permissions, and lifecycle semantics support the same behavior.
  When extending a shared GraphQL field, check its generic interface and concrete types together.
  For opt-in flags, preserve existing behavior when the flag is omitted or false.
- Implement common behavior at the shared layer when it fits. Keep type-specific behavior where
  its contract differs; shared presentation does not establish shared execution or retry semantics.
- Record which cases benefit and why any remain excluded in the design or PR description. Test
  representative types through the shared path and cover any meaningful differences. Investigating
  adjacent cases does not require implementing unrelated features.

For example, when adding failed-first ordering to artifact checks, inspect the shared
`CoreValidator.checks` relationship and `CoreCheck.conclusion` before choosing an artifact-only
query. If the same ordering applies to other validators, cover them through the shared query and
verify ordering across pagination. Assess retry eligibility separately from result ordering.

## Rules for a client of the run-check mutation

- Keep polling the validator list for a while after a request, not only while a validator runs:
  `CoreProposedChangeRunCheck` submits a workflow and returns `ok` before any validator is queued
  (`backend/infrahub/graphql/mutations/proposed_change.py`).
- Send `check_type: USER` and `check_type: REPOSITORY` as separate requests to run both kinds:
  `run_proposed_change_pipeline` in `backend/infrahub/proposed_change/tasks.py` runs only the user
  checks for `USER` and only the repository checks for `REPOSITORY`, so one of them alone leaves
  the other kind of check as it is.
- Disable a failed-only retry (`retry_failed_only`) while the validator runs: the workflow refuses
  it after the mutation returned `ok`. The artifact flow does it in `_ensure_failed_retry_is_possible`
  in the same module, and the user check flow in `UserCheckDefinitionValidation._validate_scoped`
  (`proposed_change/user_checks.py`), which also refuses every other scoped run of user checks.
- Send `check_type: USER` with `validator_id` (and `check_ids`, which needs it) or with `retry_failed_only`
  to run user checks again without deleting anything; only a run without them removes the results of members that the
  run does not select.
- Do not count a check whose conclusion is `unknown` as failed while its validator runs: the checks
  being rendered have that conclusion until their result arrives.
- Stop waiting for other checks when a repository of a source branch synced with Git has merge
  conflicts. The pipeline submits only repository checks in that case
  (`_validate_repository_merge_conflicts` in `tasks.py`).
- Before requesting `ALL` or `SCHEMA`, record the [pre-merge result](../knowledge/backend/schema-change-merge.md#the-before-merge-result)
  ID and status on the source branch. A previous `DONE` or `FAILED` result can remain visible until
  the pipeline starts a calculation. Wait for a different ID in that case. The pipeline can reuse a
  running calculation, and a new one can finish between polls. Bound the wait because the pipeline
  can stop before requesting the calculation. No validator reports it.
- Limit how long you wait for a validator to appear. Data Integrity runs only for changes to
  non-schema nodes (`has_node_changes` in `backend/infrahub/proposed_change/branch_diff.py`). An
  artifact definition runs when the branch changes the definition, its query, its Transformation
  file, or the data it reads.
