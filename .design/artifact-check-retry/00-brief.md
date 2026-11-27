# Retry artifact checks from the Checks view: brief

Sources:

- Idea: [INFP-778](https://opsmill.atlassian.net/browse/INFP-778)
- Frontend ticket: [IFC-3667](https://opsmill.atlassian.net/browse/IFC-3667)
- Backend pull request: [opsmill/infrahub#11724](https://github.com/opsmill/infrahub/pull/11724) (draft, branch `feat/retry-failed-artifacts-backend`)
- The user's request in the design session, 2026-11-27

Product framing (`emil-product-thinking`) was skipped at the user's request, because INFP-778 marks the solution as validated.

`grilling-ideas` was skipped because a written ticket exists (INFP-778, IFC-3667). The four answers below were drafted from those sources and approved by the user without change.

## Done looks like

From Proposed Changes → Checks, the engineer retries any of these, and the results update until the retry completes:

- all failed artifact checks of the proposed change
- the failed checks of one artifact definition
- one failed artifact
- every artifact check of one artifact definition

## Who

A network engineer reviews a proposed change where about 10 artifacts out of 1,000 failed to generate. Just before, they fixed the cause, for example a template change imported from Git. They retry one artifact to confirm the fix, then retry the remaining failures.

## Riskiest assumption

The record of past failures is still available when the engineer retries.

- The backend keeps this record in the cache, so it can expire.
- When the record is missing or expired, the backend accepts the request, then rejects the retry in a background task. The Checks view shows nothing, so the engineer cannot tell that the retry did not run.
- INFP-778 does not name a riskiest assumption. This one comes from reading #11724, and the user approved it.

A second risk: the engineer cannot find the few failures among 1,000 results. [opsmill/infrahub#11735](https://github.com/opsmill/infrahub/pull/11735) (failed checks listed first) addresses part of this.

## Out of scope

- Retrying or forcing a successful artifact. INFP-778 marks this "Not Needed", and #11724 does not support it.
- Retrying failed checks of the other check types (data, generator, repository, schema, user). #11724 supports failed-only retries for artifact checks only.
- Listing failed checks first. #11735 covers it.
- A redesign of the whole Checks view, which is a later topic. General improvements are allowed when they do not change the rest of the view much.

## Backend limits that shape the design

Read from the #11724 diff, not from documentation:

- The mutation `CoreProposedChangeRunCheck` returns `ok` only. It does not return a task ID or the number of checks queued.
- New inputs, all limited to `check_type: ARTIFACT`:
  - `retry_failed_only`
  - `validator_id`: one artifact definition's validator
  - `check_ids`: requires `validator_id`
- The mutation checks the input shape and ownership before it returns. It checks retry history later, in a background task.
- The Checks list does not refresh by itself while checks run.

## Scope change requested by the user (2026-11-27)

"Retrying or forcing a successful artifact" is no longer out of scope: the user asked for a way to re-run what already ran, even when it succeeded. The design offers it per artifact and per definition. It needs a change to #11724, described in `03-decisions.md`. The out-of-scope list above stays as written, so the change can be read later.

## Change found in phase 1 (2026-11-27), approved by the user the same day

Decisions:

- The replacement riskiest assumption below is approved.
- "Every artifact check of one artifact definition" stays, with a label that says it re-renders the changed artifacts, for example "Run changed artifacts again". The user chose this over dropping the action or asking #11724 to force every artifact to run.

The note as written before approval:

#11724 changed after this brief was written: commit `fc72ca231e` finds failed artifact checks in the database instead of the cache. The riskiest assumption above no longer holds, because the record of failures cannot expire. The sections above stay as written, so the reason for the change can be read later.

Proposed replacement for the riskiest assumption: the engineer can tell that a retry is running and when it ends. The mutation returns only `ok`, the Checks list does not refresh, and the backend still rejects some retries in a background task that appears in the Tasks tab only. Details in `01-system.md`.

A second change to "Done looks like": "every artifact check of one artifact definition" re-renders only the targets the branch changes, not every target. The action needs a label that says so, or a backend change.
