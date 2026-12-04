# Feature Specification: License agreement and evaluation, Community side (licensing stage 1)

**Feature directory**: `dev/specs/infp-472-license-agreement`
**Created**: 2026-12-03
**Status**: Ready for planning
**Source**: [design doc](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357) (design doc, INFP-472), stage 1 only
**Ticket**: [INFP-472](https://opsmill.atlassian.net/browse/INFP-472)

## Summary

A team that runs a replacing edition of Infrahub has to accept the Infrahub license agreement by setting
`INFRAHUB_LICENSE_AGREEMENT` to `eval` or `yes`. An evaluation lasts 30 days from the first start with
`eval`; afterwards every UI visitor views a banner and nothing is disabled. This specification covers what
Infrahub Community provides for that: the license states, a replaceable license service whose Community
default answers "may start" and `not_required`, the setting, the startup step, the start of the evaluation
on the Root node, the license object on `GET /api/info`, the upgrade output, the telemetry block, the
Compose entries and the test-container mapping. The rules that read the setting live in the edition that
replaces the service and are out of scope here.

## User Scenarios & Testing

### User Story 1 - An operator cannot start a server without accepting the agreement (P1)

When the license service answers that the process may not start, the API server and the task worker stop
at startup with an error that names `INFRAHUB_LICENSE_AGREEMENT`. Every `infrahub` command still runs.

**Independent test**: replace the license service with one that answers "no" and start the API server and
the task worker; both stop with the error. With the Community default both start.

#### Acceptance scenarios

1. Given a service that answers "no", when the API server or the task worker starts, then it stops with an
   error that names `INFRAHUB_LICENSE_AGREEMENT`, before it serves requests or runs flows.
2. Given a service that answers "yes", when either process starts, then it logs one line with the license
   state and starts.
3. Given a service whose answer raises an error, when either process starts, then the error is logged and
   the process starts.
4. Given Infrahub Community with or without `INFRAHUB_LICENSE_AGREEMENT`, when either process starts, then
   it starts and logs the state `not_required`.
5. Given a bare `LICENSE` variable in the environment, when any Infrahub process loads its settings, then
   loading succeeds.

### User Story 2 - Every visitor views the end of an evaluation (P1)

The info endpoint returns a license object with the state and, for an evaluation, its start and its end
in UTC, plus who views a banner; the UI counts the days from the end date. A caller who is not signed in receives
the same object when anonymous access is on.

#### Acceptance scenarios

1. Given the state `evaluation_ended`, when anyone calls `GET /api/info`, then the object names the state,
   the accepted value, the start and end of the evaluation, and a banner for all users that
   cannot be dismissed.
2. Given any other state, then the banner audience is `none`.
3. Given anonymous access on and no sign-in, then `GET /api/info` returns the same license object.
4. `GET /api/config` returns nothing about licensing.
5. Given a service whose state query raises an error, then `GET /api/info` still answers, with the state
   `unknown` and no banner.

### User Story 3 - The evaluation start is recorded once (P1)

The Root node holds an optional evaluation start. A helper sets it in one query only when it is empty (a
missing value or the stored text `NULL`) and returns the stored value; a replacing service calls it.

#### Acceptance scenarios

1. Given an empty value, when the helper runs, then it stores the time given and returns it.
2. Given a stored value, when the helper runs again, then nothing changes and the stored value is returned.
3. Given two calls at the same moment, then one time is stored and both return it.
4. Given a stored value, when an upgrade saves the Root node whole, then the value is kept.
5. Given a database created before this change, when the Root node is read, then the value reads as empty
   and needs no migration.

### User Story 4 - Operators and OpsMill learn the state (P2)

`infrahub upgrade` and `infrahub upgrade --check` report whether the agreement is accepted and the state,
and always exit zero because of licensing. The daily telemetry snapshot adds a license block for a
replacing edition (state, accepted value, evaluation start and end as text), and nothing for Community.

#### Acceptance scenarios

1. Given Community, the upgrade output has no license lines.
2. Given a service that answers "no", the upgrade output says the agreement is not accepted for this
   command's settings and that the servers and task workers do not start without
   `INFRAHUB_LICENSE_AGREEMENT`; exit code zero.
3. Given an evaluation, the upgrade output gives the last day of the evaluation.
4. Given a state other than `not_required`, the telemetry snapshot has a `license` block with whole numbers
   and text only; `payload_format` does not change.

### User Story 5 - Test stacks can start a replacing edition (P2)

The test-container package passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` as `INFRAHUB_LICENSE_AGREEMENT` to the
servers and task workers in both test Compose files, with no default. In Enterprise mode it stops before it
starts any container when the value is missing or empty.

### Edge cases

- The evaluation state one second before day 30 is `evaluation`; at day 30 it is `evaluation_ended`.
- `infrahub db reset-deployment-id` does not change the evaluation start.
- A whole-node save of the Root node (the upgrade saves it after each migration) never writes the
  evaluation start, so a Root node loaded before the start was recorded cannot clear it.
- `eval` is accepted but no start is recorded yet (the upgrade runs before the first server start): the
  state is an evaluation with the full 30 days from now, and nothing is written. The Community helper
  `evaluation_status(started_at=now, now=now)` gives it; the contract in `licensing.md` states it.
- The `all_users` banner audience includes visitors who are not signed in when anonymous access is on.
  The UI follows `banner`, not `state`.

The cases below describe a deployment of an edition that replaces the license service. Each process reads
its own settings, and the API server and the task worker stop at startup with the error that names
`INFRAHUB_LICENSE_AGREEMENT` when their value is not accepted. `infrahub upgrade` does not stop, so a
database can already be migrated when the processes of the new release stop.

#### The setting does not reach the API server or the task worker

- An operator-maintained Compose file has no `INFRAHUB_LICENSE_AGREEMENT` entry under `environment` for
  the API server and the task worker, and the value is only in the `.env` file.
  - Infrahub: Compose passes only the variables a service declares, so neither process receives the
    value. Both stop at startup, before they serve requests or run flows, every time they start.
  - The operator views: the containers stop or restart in a loop, their log shows the startup error, and the
    UI does not answer. `infrahub upgrade` and `infrahub upgrade --check`, run without the variable, print
    that the agreement is not accepted for the settings of the command, and exit with code zero.
  - Recovery: add the entry to both services and recreate their containers. The database needs no change.
  - Test: the stop is tested with a service that refuses the start (`test_license_startup.py`,
    `test_infrahubasync.py`). The Compose behavior is not tested.
- An upgrade changes only the image version, for example a `VERSION` value in the `.env` file, and keeps
  the Compose file of an earlier release, which has no entry for the variable.
  - Infrahub: the same as the case above, after `infrahub upgrade` may already have migrated the database.
  - The operator views: the same as the case above.
  - Recovery: add the entry, or use the Compose file of the release. Going back to the earlier release is
    not a recovery when the upgrade applied graph migrations: its `infrahub upgrade` refuses a database
    whose graph version is ahead of it ("This may indicate a downgrade which is not supported"), and its
    API server only logs a warning about the graph version. The supported way back is a restore of the
    backup taken before the upgrade.
  - Test: none beyond the stop.
- The variable is set on only one of the two processes.
  - Infrahub: with the value on the API server only, the UI and the API answer, and nothing that runs as a
    task runs, for example generators, artifacts, Git sync, proposed change checks and the branch
    mutations that run as tasks. With the value on the task workers only, the API server stops, so the UI
    and the API do not answer.
  - The operator views: the startup error in the log of the process that stops; with the API server up,
    actions that wait for a task do not finish.
  - Recovery: set the variable on every API server and task worker.
  - Test: each process's stop is tested on its own. The mixed deployment is not tested.
- Kubernetes manifests maintained without the Helm chart have no entry for the variable.
  - Infrahub: the pods of the API server and the task worker stop at startup, and Kubernetes restarts
    them in a loop.
  - The operator views: the pods in a crash loop, with the startup error in their log. Whether old pods keep
    serving depends on the rollout strategy: a rolling update keeps the old pods that it has not yet
    removed, because the new pods never become ready, and a recreate strategy leaves no pod. An upgrade job
    may already have migrated the database, so old pods that keep serving run the earlier release on it.
  - Recovery: add the entry to every API server and task worker container and apply the manifests again.
  - Test: none.
- The value is set in the settings file that `INFRAHUB_CONFIG` names, under the `license` section
  (`agreement = "eval"`), instead of in the environment.
  - Infrahub: accepts it; the API server and the task worker start. When the file and the variable both set
    the value, the file wins, as for every Infrahub setting, so a different variable is ignored. Checked
    with `config.load` on 2026-12-04.
  - The operator views: nothing different in Infrahub. An install file that checks the variable when the
    stack is installed still stops when the variable is missing.
  - Recovery: set the variable as well, to the same value as the file.
  - Test: `test_license_section_of_the_configuration_reaches_the_settings` passes the section as settings
    data. Reading it from a file, and the file winning over the variable, are not tested.

#### The value of the setting

- The value has another spelling or case, such as `Eval` or `EVAL`, or spaces around it.
  - Infrahub: the replacing service compares the value exactly, so the process stops with the startup error.
    An empty value, or one made only of spaces, counts as unset and stops the process too.
  - The operator views: the startup error, which names the variable and does not list the accepted values.
  - Recovery: set the value exactly, for example `eval`.
  - Test: `test_blank_license_agreement_counts_as_unset` covers the blank value. The exact comparison is
    tested with the replacing service.
- A Kubernetes manifest sets the value unquoted, and YAML reads it as a boolean. This applies to an accepted
  value that YAML 1.1 reads as a boolean; `eval` is read as text.
  - Infrahub: nothing runs. Kubernetes rejects the manifest when it is applied, because an environment value
    must be text, so no pod is replaced.
  - The operator views: the error of the apply command. How the Helm chart reports such a value is outside
    this repository and not known here.
  - Recovery: quote the value.
  - Test: none; the check belongs to Kubernetes.
- Processes have different accepted values, such as `eval` on a task worker and the value that gives the
  state `licensed` on the API server.
  - Infrahub: each process reports its own state. Any process that starts with `eval` records the evaluation
    start. `GET /api/info` and the banner follow the API server that answers the request, the telemetry
    snapshot follows the task worker that sends it, and the upgrade output follows the settings of the
    command.
  - The operator views: with API servers behind one address and different values, the banner can appear
    and disappear between page loads.
  - Recovery: set the same value on every process.
  - Test: none.

#### The evaluation clock and the UI

- The clock of the first process that starts with `eval` is wrong.
  - Infrahub: records that wrong time as the evaluation start. With the clock ahead, the start is in the
    future, so once the clock is fixed the evaluation lasts more than 30 days. With the clock behind, the
    evaluation ends early, or has already ended once the clock is fixed. The state at a given moment uses
    the clock of the API server that answers, so API servers with different clocks can disagree around
    day 30.
  - The operator views: the start and end dates in the License dialog, and the banner on the wrong day.
  - Recovery: Infrahub has no command that changes or clears the recorded start; a change needs a direct
    edit of the Root node in the database, which this specification does not define.
  - Test: none for a wrong clock. The boundary tests in `test_status.py` pass the times in.
- The database is lost, reset, or restored from a backup taken before the first start with `eval`.
  - Infrahub: the evaluation start lives on the Root node, so the new or restored database has none. The
    next start with `eval` records a new start, and the 30 days count again. A process that keeps running
    through the restore can keep reporting the start it read before, until it restarts.
  - The operator views: an evaluation with 30 days left.
  - Recovery: none needed. A backup taken after the first start keeps the start.
  - Test: `test_root_stored_without_the_property_reads_none` and the record tests in
    `test_evaluation_start.py`.
- A downgrade to a release before 1.13, then an upgrade again.
  - Infrahub: releases 1.10.12, 1.11.15 and 1.12.5 save the Root node with `SET n = $node_prop`, which
    removes the evaluation start, but only in two places: when they create the Root node of a new
    database, and in `infrahub upgrade` after each graph migration they apply. On a database that a 1.13
    release used, they apply no migration: at the same graph version none is left, and at a newer graph
    version their upgrade stops with the "ahead of the application version" error. Their API server reads
    the Root node and skips the property it does not declare. So the evaluation start is kept, and after the
    upgrade again the evaluation continues from the first start. The start is removed only when an earlier
    release applies a migration, which needs a database restored from before the 1.13 upgrade; the case
    above then applies anyway. Read from the code of those release tags on 2026-12-04.
  - The operator views: no change in the evaluation dates.
  - Recovery: none needed.
  - Test: none; no test runs an earlier release.
- The clock of the viewer's browser is wrong.
  - Infrahub: the UI counts the days left from `ends_at` with the viewer's clock, so the days in the License
    dialog are wrong. The banner is right, because it follows `banner.audience` from the API server.
  - The operator views: a days-left count that does not match the dates.
  - Recovery: fix the clock of the viewer's computer.
  - Test: none in this change.
- Several API servers or task workers start at the same moment with `eval`: one start is recorded, as
  User Story 3, scenario 3 describes. Test: `test_concurrent_records_store_one_value`.

## Requirements

### Functional requirements

- **FR-001**: `backend/infrahub/license/` defines the states `not_required`, `licensed`,
  `evaluation`, `evaluation_ended`, plus `unknown` for a license service that failed.
- **FR-002**: A license status holds the state, the accepted value (`eval` or `yes`), the start and end of
  the evaluation in UTC; it rejects a
  combination that its state does not carry.
- **FR-003**: The banner rule: `evaluation_ended` goes to all users and cannot be dismissed; every other
  state has no banner.
- **FR-004**: The license service answers "may this process start" without side effects, runs a startup
  step in the API server and task worker only, and answers "what is the state now". The Community default
  answers yes, does nothing at startup, and answers `not_required`.
- **FR-005**: A defect in a replaced service never stops a startup or a request: an error from "may start"
  counts as yes, an error from the startup step is logged, an error from the state query gives `unknown`.
  Only an explicit "no" stops a process.
- **FR-006**: A license settings section with prefix `INFRAHUB_LICENSE_` and the field `agreement`, outside
  `MainSettings`; the variable name is defined once. A bare `LICENSE` variable does not stop any process.
- **FR-007**: The API server and the task worker stop with an error naming the variable when the service
  says no, then log one line with the state. No `infrahub` command stops because of licensing.
- **FR-008**: The Root node declares the optional evaluation start; one query sets it only when empty; a
  helper exposes record and read to a replacing service; no whole-node save is used for it.
- **FR-009**: `GET /api/info` returns a `license` object: `state`, `accepted`, `starts_at`, `ends_at`,
  `banner` (`audience`); also for an anonymous caller
  when anonymous access is on. The OpenAPI schema and frontend REST types are regenerated.
- **FR-010**: `infrahub upgrade` and its check report the license; licensing never changes the exit code
  and never prompts.
- **FR-011**: The telemetry snapshot carries a `license` block (state, accepted value, evaluation start and
  end as ISO text) except for `not_required`; whole numbers and text only; `payload_format` unchanged. The
  FAQ, the telemetry docs page and `dev/knowledge/backend/telemetry.md` describe it.
- **FR-012**: `INFRAHUB_LICENSE_AGREEMENT` appears in the generated block of `docker-compose.yml` and in
  `development/docker-compose.yml`.
- **FR-013**: The test-container mapping and the Enterprise-mode stop of User Story 5.
- **FR-014**: The stage 2 code is removed: license content, failure reasons, release notice rule, response
  header middleware and `INFRAHUB_LICENSE_KEY`.
- **FR-015**: `dev/knowledge/backend/licensing.md`, the Root value in `database-schema.md`, a changelog
  fragment.

### Key entities

- **License status**: state, accepted value, evaluation start and end.
- **Banner**: audience (`none`, `all_users`); the UI never lets a visitor close it.
- **Evaluation start**: one optional time on the Root node.

## Success criteria

- **SC-001**: Each acceptance scenario above has a passing automated test, against a real database for
  User Story 3.
- **SC-002**: The frontend can read `evaluation_ended` from the generated REST types on this branch.
- **SC-003**: Infrahub Community behaves as before apart from the new `license` field on `/api/info`.

## Assumptions

- The texts of the startup error and the upgrade lines are working texts; their legal review is INFP-750.
- The variable name is a working name (design doc Q6), so it is defined in one place.
- The database change, the `/api/info` field and the setting are agreed; no GraphQL schema change, no new
  dependency, no CI workflow change.
