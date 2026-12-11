# Feature Specification: License agreement hook, Community side (licensing stage 1)

**Feature directory**: `dev/specs/infp-472-license-agreement`
**Created**: 2026-12-03
**Status**: Implemented; design changed on 2026-12-07
**Source**: [design doc](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357) (design doc, INFP-472), stage 1 only
**Ticket**: [INFP-472](https://opsmill.atlassian.net/browse/INFP-472)

## Summary

A team that runs an edition of Infrahub that requires a license has to accept the Infrahub license
agreement by setting `INFRAHUB_LICENSE_AGREEMENT`. Licensing is a feature of that edition, so Infrahub
Community keeps only the hook the edition replaces, as for LDAP and log forwarding: the setting as text
that Community never reads, a replaceable license service whose Community default allows every start and
reports `not_required`, the stop at startup when the service refuses, and the surfaces that report the
status the service gives (`GET /api/info`, the upgrade output, the telemetry block). The accepted values,
the evaluation period, the record of the evaluation start and the banner rule live in the edition that
replaces the service and are out of scope here.

**Design change of 2026-12-07**: the first version of this change also held the accepted values, the
30-day evaluation arithmetic, the record of the evaluation start on the Root node, the banner rule and a
per-state startup log line. They moved to the replacing edition, so that no accepted value is public and
a license key can later use the same variable without a Community change. Community keeps the Root save
that merges properties, so the replacing edition can store its own properties on the Root node. The same
day the license object became generic: a `status` (`not_required`, `valid`, `invalid`, `unknown`) and a
`kind`, a `label` and a banner text that the replacing service sets, so a new licensing situation needs no
Community change.

## User Scenarios & Testing

### User Story 1 - An operator cannot start a server without accepting the agreement (P1)

When the license service answers that the process may not start, the API server and the task worker stop
at startup with an error that names `INFRAHUB_LICENSE_AGREEMENT`. Every `infrahub` command still runs.

**Independent test**: replace the license service with one that answers "no" and start the API server and
the task worker; both stop with the error. With the Community default both start.

#### Acceptance scenarios

1. Given a service that answers "no", when the API server or the task worker starts, then it stops with an
   error that names `INFRAHUB_LICENSE_AGREEMENT`, before it serves requests or runs flows.
2. Given a service that allows the start, when either process starts, then it runs the service's startup step
   once and starts. Community logs nothing about the license; a replacing service logs its own status.
3. Given a service whose answer raises an error, or is not a boolean, when either process starts, then the
   error is logged and the process starts.
4. Given Infrahub Community with or without `INFRAHUB_LICENSE_AGREEMENT`, when either process starts, then
   it starts.
5. Given a bare `LICENSE` variable in the environment, when any Infrahub process loads its settings, then
   loading succeeds.

### User Story 2 - Every visitor views the banner the license service sets (P1)

The info endpoint returns a license object with the status, the kind and label the service gives, the
start and end of the current evaluation or license in UTC, and the banner the service sets: who views it,
its message and an optional link. A caller who is not signed in receives the same object when anonymous
access is on.

#### Acceptance scenarios

1. Given a service status with a kind, a label, dates and a banner for `all_users` with a message and a
   link, when anyone calls `GET /api/info`, then the object returns each of them unchanged.
2. Given a status without a banner, then the banner audience is `none` and the message and link are null.
3. Given anonymous access on and no sign-in, then `GET /api/info` returns the same license object.
4. `GET /api/config` returns nothing about licensing.
5. Given a service whose status query raises an error, then `GET /api/info` still answers, with the status
   `unknown` and no banner.

### User Story 3 - A Root save keeps the properties of a replacing edition (P1)

A replacing edition can keep its own properties on the Root node, such as the start of an evaluation,
and write and read them with its own queries.

#### Acceptance scenarios

1. Given a Root node with a property the Root model does not declare, when the upgrade saves the Root node
   whole, then the property is kept.
2. Given such a property, when the Root node is loaded, then loading succeeds and skips it.

### User Story 4 - Operators and OpsMill learn the status (P2)

`infrahub upgrade` and `infrahub upgrade --check` report whether the start is refused for the settings of
the command, and otherwise the label (or the status when there is no label) and the dates, and always exit
zero because of licensing. The daily telemetry snapshot adds a license block (status, kind, start and end
as text) for a status other than `not_required`, and nothing for Community.

#### Acceptance scenarios

1. Given Community, the upgrade output has no license lines.
2. Given a service that answers "no", the upgrade output says the agreement is not accepted for this
   command's settings and that the servers and task workers do not start without
   `INFRAHUB_LICENSE_AGREEMENT`; exit code zero.
3. Given a status with a label and dates, the upgrade output gives the label, the start and the end.
4. Given a status other than `not_required`, the telemetry snapshot has a `license` block with text only
   and no label, message or link; `payload_format` does not change.

### User Story 5 - Test stacks can start a replacing edition (P2)

The test-container package passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` as `INFRAHUB_LICENSE_AGREEMENT` to the
servers and task workers in both test Compose files, with no default. In Enterprise mode it stops before it
starts any container when the value is missing or empty.

### Edge cases

- A whole-node save of the Root node (the upgrade saves it after each migration) never removes a property
  the Root model does not declare, so a Root node loaded before a replacing edition wrote its property
  cannot clear it.
- The `all_users` banner audience includes visitors who are not signed in when anonymous access is on.
  The UI builds the banner from `banner` alone.
- A status the API cannot show is rejected inside the service call, so the status reads `unknown`: an end
  that is not after its start, a date without a time zone, a banner for an audience without a message, a
  link without a label or an address, or a message with `{ends_at}` and no end.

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
- Processes have different accepted values, such as `eval` on a task worker and another accepted value
  on the API server.
  - Infrahub: each process reports its own status. Any process that starts with `eval` records the evaluation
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
    evaluation ends early, or has already ended once the clock is fixed. The status at a given moment uses
    the clock of the API server that answers, so API servers with different clocks can disagree around
    day 30.
  - The operator views: the start and end dates on the License page, and the banner on the wrong day.
  - Recovery: Infrahub has no command that changes or clears the recorded start; a change needs a direct
    edit of the Root node in the database, which this specification does not define.
  - Test: none for a wrong clock; the evaluation arithmetic is tested in the replacing edition.
- The database is lost, reset, or restored from a backup taken before the first start with `eval`.
  - Infrahub: the evaluation start lives on the Root node, so the new or restored database has none. The
    next start with `eval` records a new start, and the 30 days count again. A process that keeps running
    through the restore can keep reporting the start it read before, until it restarts.
  - The operator views: an evaluation with 30 days left.
  - Recovery: none needed. A backup taken after the first start keeps the start.
  - Test: in the replacing edition, which records the start.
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
  - Test: none; no test runs an earlier release. `backend/tests/component/core/test_root.py` covers the
    merge save of this release.
- The clock of the viewer's browser is wrong.
  - Infrahub: the UI counts the days left from `ends_at` with the viewer's clock, so the days on the License
    page and in the account menu entry are wrong. The banner is right, because it follows `banner.audience` from the API server.
  - The operator views: a days-left count that does not match the dates.
  - Recovery: fix the clock of the viewer's computer.
  - Test: none in this change.
- Several API servers or task workers start at the same moment with `eval`: the replacing edition records
  one start. Test: in the replacing edition.

## Requirements

### Functional requirements

- **FR-001**: `backend/infrahub/license/` defines the statuses `not_required`, `valid`, `invalid`, plus
  `unknown` for a license service that failed. Only a replacing service reports `valid` or `invalid`.
- **FR-002**: A license status holds the status, a `kind` and a `label` that the backend copies to its
  outputs without deciding anything from them, the start and end of the current evaluation or license in
  UTC, and a banner (audience `none` by default or `all_users`, a message, an optional link with a label
  and an address). It rejects an unknown status or audience, a date without a time zone, an end that is
  not after the start, a banner for an audience without a message, a link without a label or an address,
  and a message with `{ends_at}` and no end.
- **FR-003**: The license service sets the banner and its text; Community has no banner rule and no text.
- **FR-004**: The license service answers "may this process start" without side effects, runs a startup
  step in the API server and task worker only, and answers "what is the status now". The Community default
  allows every start, does nothing at startup, and answers `not_required`.
- **FR-005**: A defect in a replaced service never stops a startup or a request: an error from "may start",
  or an answer that is not a boolean, counts as allowed; an error from the startup step is logged; an error
  from the status query gives `unknown`. Only an explicit "no" stops a process.
- **FR-006**: A license settings section with prefix `INFRAHUB_LICENSE_` and the field `agreement`, outside
  `MainSettings`, kept as text that Community never reads; the variable name is defined once. A bare
  `LICENSE` variable does not stop any process.
- **FR-007**: The API server and the task worker stop with an error naming the variable when the service
  says no, and otherwise run the service's startup step. Community logs only a failing service. No
  `infrahub` command stops because of licensing.
- **FR-008**: A save of the Root node merges properties (`SET n += $node_prop`), so it keeps properties the
  Root model does not declare. The Root model declares no license property.
- **FR-009**: `GET /api/info` returns a `license` object: `status`, `kind`, `label`, `starts_at`, `ends_at`,
  `banner` (`audience`, `message`, `link` with `label` and `href`); also for an anonymous caller when
  anonymous access is on. The OpenAPI schema and frontend REST types are regenerated.
- **FR-010**: `infrahub upgrade` and its check report whether the start is refused, or the label (or the
  status) and the dates; licensing never changes the exit code and never prompts.
- **FR-011**: The telemetry snapshot carries a `license` block (status, kind, start and end as ISO text)
  except for `not_required`; no label, message or link; text only; `payload_format` unchanged. The FAQ,
  the telemetry docs page and `dev/knowledge/backend/telemetry.md` describe it.
- **FR-012**: `INFRAHUB_LICENSE_AGREEMENT` appears in the generated block of `docker-compose.yml` and in
  `development/docker-compose.yml`.
- **FR-013**: The test-container mapping and the Enterprise-mode stop of User Story 5.
- **FR-014**: The stage 2 code is removed: license content, failure reasons, release notice rule, response
  header middleware and `INFRAHUB_LICENSE_KEY`.
- **FR-015**: `dev/knowledge/backend/licensing.md`, the Root save in `database-schema.md`, a changelog
  fragment.
- **FR-016**: No public file names an accepted value other than `eval`.

### Key entities

- **License status**: status, kind, label, start and end of the current evaluation or license, banner.
- **Banner**: audience (`none` or `all_users`), message, optional link; the UI never lets a visitor close it.

## Success criteria

- **SC-001**: Each acceptance scenario above has a passing automated test, against a real database for
  User Story 3.
- **SC-002**: The frontend can read the status, the label and the banner from the generated REST types on
  this branch.
- **SC-003**: Infrahub Community behaves as before apart from the new `license` field on `/api/info`.

## Assumptions

- The texts of the startup error and the upgrade lines are working texts; their legal review is INFP-750.
- `INFRAHUB_LICENSE_AGREEMENT` is the final name of the variable (design doc Q6, closed); it is defined in
  one place.
- The License page keeps texts of its own for stage 1 (design doc D6, decided on 10 Dec 2026): the
  note for an expired evaluation and the name "Evaluation expired", which it shows for the kinds `evaluation` and
  `evaluation_ended`, and the OpsMill contact address. The frontend and the backend ship in the same image,
  so moving the contact address would not let it change without a release. Moving the evaluation texts to
  the license service is a follow-up; until then, a new or renamed evaluation kind needs a Community change.
  The page names an evaluation "Evaluation expired" whenever its status is `invalid`, also before its start
  date, which is accepted. The page does not repeat the banner's notice, because the banner shows above it.
- The `/api/info` field and the setting are agreed; no database migration, no GraphQL schema change, no
  new dependency, no CI workflow change.
