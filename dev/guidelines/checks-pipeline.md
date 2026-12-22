# Checks pipeline scope

> Part of: `dev/guidelines/` | Related: [Backend checklist](backend/checklist.md)

Before changing Infrahub's proposed-change checks or CI pipeline, investigate whether the same
behavior applies to other validator and check types. This guideline covers the product's validation
pipeline; repository build and test workflows have separate concerns.

- Compare artifact, data, generator, repository, schema, and user validators. Include related
  background work when it shares the behavior being changed.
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
- Disable a failed-only artifact retry (`retry_failed_only`) while the definition runs: the
  workflow refuses it after the mutation returned `ok` (`_ensure_failed_retry_is_possible` in the
  same module).
- Do not count a check whose conclusion is `unknown` as failed while its validator runs: the checks
  being rendered have that conclusion until their result arrives.
- Do not expect every validator of a requested check type to run, and end a pending state when the
  wait for it ends. The pipeline runs a check only when the branch gives it something to check:
  - the data integrity check when the branch changes a node, and the schema integrity check when
    it changes a node or the schema (`has_node_changes`, `has_data_changes` in
    `backend/infrahub/proposed_change/branch_diff.py`)
  - an artifact definition when the branch changes the definition, its query, its Transformation
    file or the data it reads
  - only the repository checks when a Git repository of a source branch synced with Git has merge
    conflicts (`_validate_repository_merge_conflicts` in `tasks.py`)
