# Feature Specification: License agreement and evaluation, Community side (licensing stage 1)

**Feature directory**: `dev/specs/infp-472-license-agreement`
**Created**: 2026-12-03
**Status**: Ready for planning
**Source**: [Licensing in Infrahub Enterprise](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357) (design doc, INFP-472), stage 1 only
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

The info endpoint returns a license object with the state and, for an evaluation, its start, its end and
the days left or the days since it ended, plus who views a banner. A caller who is not signed in receives
the same object when anonymous access is on.

#### Acceptance scenarios

1. Given the state `evaluation_ended`, when anyone calls `GET /api/info`, then the object names the state,
   the accepted value, the start and end of the evaluation, the days since the end, and a banner for all
   users that cannot be dismissed.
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
3. Given an evaluation, the upgrade output gives the end date and the days left or since the end.
4. Given a state other than `not_required`, the telemetry snapshot has a `license` block with whole numbers
   and text only; `payload_format` does not change.

### User Story 5 - Test stacks can start a replacing edition (P2)

The test-container package passes `INFRAHUB_TESTING_LICENSE_AGREEMENT` as `INFRAHUB_LICENSE_AGREEMENT` to the
servers and task workers in both test Compose files, with no default. In Enterprise mode it stops before it
starts any container when the value is missing or empty.

### Edge cases

- The evaluation state one second before day 30 is `evaluation` with 1 day left; at day 30 it is
  `evaluation_ended` with 0 days since the end.
- `infrahub db reset-deployment-id` does not change the evaluation start.
- A whole-node save of the Root node (the upgrade saves it after each migration) never writes the
  evaluation start, so a Root node loaded before the start was recorded cannot clear it.
- `eval` is accepted but no start is recorded yet (the upgrade runs before the first server start): the
  state is an evaluation with the full 30 days from now, and nothing is written. The Community helper
  `evaluation_status(started_at=now, now=now)` gives it; the contract in `licensing.md` states it.
- The `all_users` banner audience includes visitors who are not signed in when anonymous access is on.
  The UI follows `banner`, not `state`.

## Requirements

### Functional requirements

- **FR-001**: `backend/infrahub/license/` defines the states `not_required`, `agreement_accepted`,
  `evaluation`, `evaluation_ended`, plus `unknown` for a license service that failed.
- **FR-002**: A license status holds the state, the accepted value (`eval` or `yes`), the start and end of
  the evaluation, and the days left (rounded up) or the days since the end (rounded down); it rejects a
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
  `days_remaining`, `days_since_end`, `banner` (`audience`, `dismissible`); also for an anonymous caller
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

- **License status**: state, accepted value, evaluation start and end, days left or since the end.
- **Banner**: audience (`none`, `all_users`) and whether it can be dismissed.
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
