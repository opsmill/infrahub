# Retry artifact checks: decisions

Round 1 of phase 3, 2026-11-27. Sources: the user's messages in the design session, the prototype in `frontend/app/src/pages/_proto/artifact-check-retry/`, and the code of [opsmill/infrahub#11724](https://github.com/opsmill/infrahub/pull/11724) at `017662de5a`.

## Direction

- **Lead direction: "At every level" (`inline`)**, chosen by the user. The other two stay in the prototype as alternatives. At the user's request they were simplified in rev 2 and moved closer to today's view.
- **"Failures first" rev 2** keeps today's list. The summary above it names each definition with failures, with a link that opens and scrolls to its row and a "Retry failed" button. The panel of failed artifact rows from rev 1 is gone, so failures no longer appear twice.
- **"List and detail" rev 2** uses the same summary, actions and check cards as the lead direction. The "Failed / All" filter from rev 1 is gone, because failed checks are listed first anyway.

## Re-running artifacts that succeeded

The user asked on 2026-11-27 for a way to re-run artifacts that already succeeded. The brief had this out of scope; it is now in scope.

What the engineer can do in rev 2:

- **One artifact**: "Retry" on a failed check card, a "Render again" icon button on a passed one. Both render that one target.
- **One definition**: "Render all 1,000 artifacts again" in the row's menu, after a confirmation. The confirmation states how many passed artifacts will be rendered again and that their check results are replaced.
- **The whole proposed change**: not offered. Rendering every artifact (1,970 in the worst-case data) is rare and costly, and "Run all checks again" already renders what the branch changes.

What the backend needs, because #11724 cannot do this today:

- In ordinary mode, `check_ids` renders only the requested targets that the branch changes (`ArtifactRunPlanner.plan_changes` in `backend/infrahub/proposed_change/artifact_retry.py`). So a passed, unchanged artifact is never rendered again.
- **Proposal**: #11724 is not merged, so its input can still change without a deprecation. Replace `retry_failed_only: Boolean` with one input that names which targets to render, for example `artifact_targets: CHANGED | FAILED | ALL`, defaulting to `CHANGED` (today's behavior). One input also prevents contradictory combinations.
- **Where it applies**, from reading the code (not built or tested):
  - The mutation (`backend/infrahub/graphql/mutations/proposed_change.py`): accept `ALL` only with `check_type: ARTIFACT`, as for `retry_failed_only`.
  - The request models `RequestProposedChangePipeline`, `RequestProposedChangeRefreshArtifacts` and `RequestArtifactDefinitionCheck` (`backend/infrahub/proposed_change/models.py`): carry the value instead of `retry_failed_only`.
  - `refresh_artifacts` (`backend/infrahub/proposed_change/tasks.py`): with `ALL`, skip the checks of whether the query, the definition, the transform or the queried kinds changed, and submit every definition, or only the definition of `validator_id`.
  - `_validate_artifacts_generation` (same file): with `ALL`, pass every target of the definition as changed to `planner.plan_changes`. The planner needs no new method, and an unscoped run resets the validator first, as ordinary runs do.
- **Rejected**: calling `POST /api/artifact/generate/{artifact_definition_id}` with `nodes` from the Checks view. It renders the artifact on the branch (`backend/infrahub/api/artifact.py`, `generate_request_artifact_definition` in `backend/infrahub/git/tasks.py`) but does not update the proposed change's validator or check. The check card would keep the old result.
- **Not decided**: who proposes this change to the author of #11724, and when. Nothing has been posted.

## Review of all directions (rev 1 → rev 2)

| Before | After | Why |
| --- | --- | --- |
| No way to re-run an artifact that passed | "Render again" icon button on each passed artifact card; "Render all N artifacts again" in each definition's menu | The user's request; the backend change is above |
| Rev 1 removed today's retry per check type (hover icon on the pie charts), leaving only "Run all checks again" for data, schema, generator, repository and user checks | "Run data checks again" (and the matching label per type) in the menu of each non-artifact row | Rev 1 lost a capability that ships today |
| "Run changed artifacts again" | "Render changed artifacts again" | One verb for what happens to an artifact: retry a failure, render again anything |
| "10 failed" badge next to a "Retry 10 failed" button | "10 failed" badge next to a "Retry failed" button | The count appeared twice on one row (*Law of Similarity*: one count, one place) |
| Ten "Render again" text buttons on a page of passed artifacts | A quiet icon button with "Render again" as its tooltip and accessible name | Only failures need action, so only "Retry" stands out (*Von Restorff Effect*) |
| "2 failures in firewall_policy_export_for_palo_alto_panorama_device_groups can be retried when its checks finish" | "2 failures can be retried when the checks of their definition finish." | The row already names the definition and shows it running; long names made the summary wrap |
| "Rendering 1" | "Rendering 1 artifact…" | Says what is rendering |
| Toasts only for retries | A toast for every action: retry, render one, render all, render changed, run a type, run all | Every action responds (*Doherty Threshold*) |

## Two phases (rev 4)

The user asked on 2026-11-27 to split the work in two: phase 1 retries failed artifacts only, and phase 2 is the rev 3 prototype, which can run anything again at every scope. Rev 4 of the lead direction is phase 1; rev 3 stays as phase 2.

**Phase 1** uses only the inputs that #11724 adds, all with `check_type: ARTIFACT`:

| Scope | Where the engineer finds it | Action | #11724 input |
| --- | --- | --- | --- |
| All failed artifacts | Summary bar, primary button; also the menu under the artifact chart | "Retry failed artifacts" | `retry_failed_only`, no `validator_id`: retries every definition whose validator did not succeed or did not complete (`refresh_artifacts` in `backend/infrahub/proposed_change/tasks.py`) |
| One definition | Its row, outline button | "Retry failed" | `validator_id` and `retry_failed_only` |
| One artifact | Its failed card | "Retry" | `validator_id`, `check_ids` and `retry_failed_only` |

Phase 1 also keeps two actions that ship today, without new backend work:

- "Run all checks again" is today's "Retry all" (`check_type: ALL`).
- "Run generator checks again" and the matching label for each check type is today's retry per check type (`check_type` of that type). It moves from an icon that appears only on hover to a menu on the label under each chart, so phase 2 only adds items to that menu.

Left for phase 2:

- Actions on the rows and steps of generator, user, repository, data and schema checks. Their rows show the result and the failure count without actions; the summary says which other check types failed and that they run again from the menu under their chart.
- "Render again" on an artifact that passed, and "Render all N artifacts again", which need the targets selection described above.
- "Run again" on one definition. #11724 supports it (`validator_id` without `retry_failed_only`), but it renders only the artifacts that the branch changes, so failures that the branch does not change stay failed. Phase 1 leaves it out so that every new action does what its label says.

**Not decided**: whether phase 1 keeps "Run again" on one definition, with the explanation that rev 3 shows in its menu.

## Values

- **Checks tab badge**: not decided, still a knob. Either the number of validators (today) or the number of failed artifacts.
- **List width in "List and detail"**: 320 px, still a knob.
- **Failures shown per definition in "Failures first" rev 1**: fixed at 5. Rev 2 has no use for it.
- **Check cards per page**: 10, as today.

## One action model for every scope (rev 3, lead direction)

The user noted on 2026-11-27 that rev 2 used different actions for artifacts and for the other check types, and asked for actions at four scopes: all checks, one check type, one check, and one failing step. Rev 3 uses the same two actions at every scope:

- **"Retry failed"** appears only where something failed and runs only what failed.
- **"Run again"** is always available and runs the whole scope.

| Scope | Where the engineer finds it | "Retry failed" | "Run again" |
| --- | --- | --- | --- |
| All checks | Summary bar above the list | "Retry failed checks", primary button | "Run all checks again", ghost button |
| One check type | Menu on the label under each chart ("Artifact ⌄", "Generator ⌄"), replacing today's retry icon that appears on hover only | "Retry failed generator checks" | "Run generator checks again" |
| One check (validator) | Its row | "Retry failed", outline button | Row menu: "Run again". Artifact definitions also offer "Render all N artifacts again", after a confirmation |
| One step (check of one target) | Its card | "Retry", outline button | Icon button with the tooltip "Run again" |

Rules behind the table:

- **Failing items get a visible button.** Every failing row has "Retry failed", whatever its check type, so failures look the same everywhere (*Law of Similarity*).
- **Data and schema checks are each one validator** with one computation. Their "Retry failed" and "Run again" do the same thing. Both stay so that every row has the same pattern.
- **Data conflicts, schema violations and repository checks have no step actions.** Their results come from one computation and cannot be run alone.
- **Steps have actions for artifacts, generators and user checks**, which run once per target. The prototype data now gives the generator 48 targets (3 failed) and the user check 8 targets (2 failed) (`fixtures-v2.ts`).
- **"Retry failed checks" retries the failing checks that have finished.** Failures in a check that is still running are counted and named in the summary, then wait.
- **The summary counts failed steps in every check type**: "67 checks failed in 7 validators".

## What the backend supports for each action

From the code on the base branch: `run_proposed_change_pipeline` in `backend/infrahub/proposed_change/tasks.py`, and the generator, repository and user validators in `proposed_change/tasks.py` and `git/tasks.py`. Nothing here was built or tested.

| Action | Artifact | Generator | User check | Repository | Data, schema |
| --- | --- | --- | --- | --- | --- |
| Run one check type again | `check_type: ARTIFACT` | `GENERATOR` | `USER` (runs repository checks too) | `REPOSITORY` (runs user checks too) | `DATA`, `SCHEMA` |
| Retry failed of one check | #11724: `validator_id` and `retry_failed_only` | Missing | Missing | Missing; can only run all repository and user checks | Same as running the type: one validator |
| Run one check again | #11724: `validator_id` (renders changed artifacts) | Missing | Missing | Missing | Same as running the type |
| Retry one failed step | #11724: `check_ids` and `retry_failed_only` | Missing | Missing | Not applicable | Not applicable |
| Run one passed step again | Missing: needs `ALL` (see above) | Missing | Missing | Not applicable | Not applicable |

To make every row of the table work, #11724's inputs would need to apply to more than artifacts:

- `validator_id` for `GENERATOR`, `USER` and `REPOSITORY`
- `check_ids` for `GENERATOR` and `USER`
- the targets selection proposed above (`CHANGED | FAILED | ALL`) for `GENERATOR` and `USER`

The API then has the same three inputs for every check type that runs once per target.

**If only #11724 ships**, the view can still keep the same pattern:

- For generator, user and repository rows, "Retry failed" and "Run again" run the whole check type, and their tooltip says so ("Runs every generator check again").
- Generator and user check cards have no step actions.
- Nothing else in the table changes.

**Not decided**: whether to extend #11724 or open a follow-up for the other check types.
