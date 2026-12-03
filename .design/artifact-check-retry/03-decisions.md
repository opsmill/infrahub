# Retry artifact checks: decisions

Round 1 of phase 3, 2026-11-27. Sources: the user's messages in the design session, the prototype in `frontend/app/src/pages/_proto/artifact-check-retry/`, and the code of [opsmill/infrahub#11724](https://github.com/opsmill/infrahub/pull/11724) at `017662de5a`.

## API: telling the categories apart, and many validators or checks (2026-12-02)

The user asked how the view can tell the categories apart from the API, and whether it still works with many items. Sources: the production view (`frontend/app/src/entities/diff/`), the schema (`backend/infrahub/core/schema/definitions/core/propose_change_validator.py`), the GraphQL layer (`backend/infrahub/graphql/`) and `schema/schema.graphql`, on the base branch with #11724. Nothing was built or tested.

### Categories

- **The view already receives the type of each validator.** `GET_CORE_VALIDATORS` queries `CoreValidator(proposed_change__ids: [$id])` and reads `__typename` (`frontend/app/src/entities/diff/api/get-validators-from-api.ts:5,43`). Today's pie charts already group by it (`frontend/app/src/entities/diff/ui/checks/checks-summary.tsx:36-44`). Grouping the list into the four categories needs no backend change:
  - `CoreArtifactValidator` → Artifacts
  - `CoreGeneratorValidator` → Generators
  - `CoreUserValidator` → User-defined checks
  - `CoreDataValidator`, `CoreSchemaValidator`, `CoreRepositoryValidator` → System checks
- **The query fetches a name only for artifact validators** (`definition`, lines 34-42). The detail query adds `repository` for repository validators (`get-validator-details-from-api.ts:22-41`). The new rows need the generator `definition` and the user validator's `check_definition` too; both relationships exist in the schema.
- **The API cannot filter the `CoreValidator` list, or `CoreProposedChange.validations`, by kind.** The `kinds` filter exists only for IPAM generics (`backend/infrahub/graphql/manager.py:1153-1156`). Each concrete kind has its own query (`CoreArtifactValidator(proposed_change__ids: …)`), so one category can be loaded on its own, but System checks would take three queries.
- **Not decided: where the repository tests of the Infrahub pytest plugin go.** The plugin creates a `CoreRepositoryValidator` labelled "Repository Tests Validator" (`backend/infrahub/pytest_plugin.py:33-47`). By type it lands in System checks, although users write those tests. Only its label and its checks' `kind` value "TestReport" tell it apart.

### Many validators or checks

What the API does:

- **No default or maximum page size.** A list or relationship query without `limit` returns every row (`backend/infrahub/graphql/resolvers/resolver.py:207-211`; `backend/infrahub/core/query/__init__.py:619-627`).
- **The `checks` relationship accepts `limit`, `offset`, `count` and filters on `conclusion` and `severity`**, and `count` applies the same filters (`backend/infrahub/graphql/resolvers/many_relationship.py:154-209`; `schema/schema.graphql:1539`).
- **With `limit` or `offset`, the `checks` field runs one database query per validator** instead of one batched read (`many_relationship.py:182-209`).

What today's view does:

- **The list query loads every check of every validator** (`conclusion` and `severity`, no limit; `get-validators-from-api.ts:22-33`), and no component reads them. With the worst-case data that is about 2,000 checks on every load.
- **The detail pages checks with `limit`, `offset` and `count`**: 10 per page by default, 10, 20 or 50 allowed (`frontend/app/src/shared/hooks/usePagination.ts:6-8`). The page is one URL parameter, shared by every open validator (`usePagination.ts:33-36`).
- **Each check card sends its own query** (`frontend/app/src/entities/diff/ui/checks/check.tsx:81`), so a page of 50 checks sends 50 more requests.
- **No polling of validators or checks** (`frontend/app/src/entities/diff/ui/queries/get-validators.query.ts:9-15`). The retry and running states of the design need the view to refresh while a validator runs.

What the new view needs:

- Frontend:
  - Remove the unused `checks` selection from the list query. Load the failure count of each row with `checks(conclusion__values: [failure, unknown]) { count }`. That count is one query per validator, which suits tens of validators.
  - In the detail panel, keep server pages of checks. Load failed checks first, with the `conclusion` filter, then the others. Reset the page when another validator is selected.
  - Fetch the fields of a check card in the page query, not one query per card.
  - Refresh the list while a validator runs.
  - Not decided: whether a category with many validators shows its first rows and a "Show all" link. The list loads every validator, so that link needs no backend change.
- Backend, only if a proposed change can have hundreds of validators: a `kinds` filter on `CoreValidator`, so each category can be paged and counted on its own.
- Backend for phase 2: as listed in "What the backend supports for each action".

## Implementation of split rev 8: where it differs from the prototype (2026-12-02)

The implementation is on the branch `ple-artifact-check-retry`, in `frontend/app/src/entities/diff/ui/checks/`. It differs from rev 8 where the API gives less than the prototype's simulated data:

- **No "Passed on retry", "Failed again" or "Retried checks: N passed, N failed again".** The API keeps only the latest result of a check, so the card shows that result.
- **A running row says "Running" without a count.** The list query counts failed checks per validator, not running ones.
- **No inline "The retry did not run" notice.** The "Retrying …" toast links to the Tasks tab instead, as `05-implement.md` planned.
- **The pager is the app's `Pagination`**, with its page size selector, instead of the prototype's Previous and Next buttons.
- **The pie charts are always shown, one per check type**, as today's view shows them, so a proposed change whose checks have not run yet still shows the six types.
- **The detail header keeps today's link to the artifact definition and today's information popover** (ID, name, start and end times, duration, conclusion, state), and **each card keeps its date and information popover** (type, kind, origin). The user asked to restore them after the code review of 2026-12-02.
- **A data or schema check card still shows its conflicts**, as today's card does.
- **#11735 is merged into the branch** for `failed_first: true`, so the implementation depends on #11724 and #11735.
- **The branch waits for #11724 and #11735 to merge**, then is rebased onto `develop` before its pull request opens (the user's answer of 2026-12-02).
- **After a code review on 2026-12-02**, the implementation also:
  - keeps a page of checks in place only after a Retry or Run again on one of its cards, instead of after every load;
  - polls the list for a minute after any accepted request, because the mutation returns before the backend queues the validators, and polls only from the CI Pipeline tab, not for the tab badge;
  - sends one request for user-defined and repository checks when both failed, because each check type also runs the other;
  - disables the actions on a proposed change that is not open, because the backend refuses them.

## Split rev 8: review fixes, and only the actions #11724 supports (2026-12-02)

Rev 8 (`frontend/app/src/pages/_proto/artifact-check-retry/split/rev-08.tsx`) fixes the findings of the phase 4 review, listed in `04-review.md`. It is the revision to implement.

The user kept the other open questions as they were, so phase 1 follows "If only #11724 ships" below:

| Place | Artifacts | Generators, user-defined and system checks |
| --- | --- | --- |
| Summary, "Retry N failed" | One request per finished definition: `validator_id`, `retry_failed_only` | One request per check type with a failure: `check_type` |
| Category, "Run all" | `check_type: ARTIFACT` | `check_type` of each type of the category |
| Category, "Retry N failed" | As the summary, for the category | As the summary, for the category |
| Row and detail header, "Run all" | `validator_id`, after a confirmation: renders the artifacts the branch changes | `check_type` of the row: runs every check of that type |
| Row and detail header, "Retry N failed" | `validator_id`, `retry_failed_only` | `check_type` of the row, with the description "Runs all generator checks again" or the like |
| Card, "Retry" | `validator_id`, `check_ids`, `retry_failed_only` | No action |
| Card, "Run again" | `validator_id`, `check_ids`: renders the artifact again when the branch still changes it | No action |

## Split rev 7: "Show all" under a long category (2026-12-02)

The user's answer on rev 6: a category with many rows gets a "Show all" link to show the rest. The other open questions keep their current answer: the pie charts stay one per check type, the pytest repository tests stay in System checks, and IFC-3667 is not changed. Rev 7 is in `frontend/app/src/pages/_proto/artifact-check-retry/split/rev-07.tsx`. The *Data* knob has a new dataset, "Many definitions", with 24 artifact definitions and 9 user-defined checks.

- A category shows its first 5 rows. Under them, "Show all 24" shows every row, and "Show fewer" hides them again.
- Rows that failed or still run come first in a category, then the rows that passed, so failures stay in view.
- When more than 5 rows failed, the link names the failures it hides: "Show all 24 · 1 more failed".
- The selected row stays in the list when the category is collapsed.

Decisions someone could disagree with:

- **5 rows before "Show all"**: with 5 rows per category, all four categories fit on a 1024 px-high screen. More rows push System checks below the fold.
- **Failed rows first in each category**, instead of the order the API returns. The detail panel already lists failed checks first.

## Split rev 6: a "Retry" button on each failed check again (2026-12-02)

**Chosen direction.** On 2026-12-02 the user chose split rev 6 ("we'll go with that"). The Claude Design canvas https://claude.ai/artifact/Mnbfp3jXS6rvGMKHRoDv3M shows it in its top row.

The user's note on rev 5: put individual retry actions back on the items of the main list. Rev 6 reads "the main list" as the list of checks in the detail panel, because the user calls the list on the left "the left menu". Rev 6 is in `frontend/app/src/pages/_proto/artifact-check-retry/split/rev-06.tsx`.

| Check | Rev 5 | Rev 6 |
| --- | --- | --- |
| Failed | ⋮ menu with one item, "Retry", on hover | "Retry" button, always visible, as in split rev 3 |
| Passed | ⋮ menu with one item, "Run again", on hover | Icon button "Run again", on hover, with a tooltip |
| Running | Nothing | Nothing |

- When the user is signed out, or the check is still running, "Retry" stays visible but is disabled. Its tooltip gives the reason.
- Data, schema, repository and user-defined checks without targets still have no button per check, because the backend runs them as a whole.
- Everything else is the same as rev 5: the ⋮ menus on categories, rows and the detail header, and the summary buttons.

Decisions someone could disagree with:

- **"Run again" on a passed check stays on hover.** With an always-visible button on every passed check, a page of passed checks would show ten buttons that are rarely used.
- **"Retry" on a failed check is always visible**, so the action the engineer needs most on that page takes one click, not a hover and a menu.

## Split rev 5: one menu for "Run all" and "Retry failed" (2026-12-02)

The user's note on rev 4: put "Run all" and "Retry failed" in one menu, next to the section titles of the list, on hover on each row of the list, and next to the title of the detail panel, as before. Rev 5 is in `frontend/app/src/pages/_proto/artifact-check-retry/split/rev-05.tsx`.

| Place | Rev 4 | Rev 5 |
| --- | --- | --- |
| Summary | "Retry N failed" and "Run all" buttons | Unchanged |
| Category title | Two buttons, always visible | ⋮ menu, always visible |
| Row of the list | Two buttons over the end of the row, on hover | ⋮ menu at the end of the row, on hover. Its space is reserved, so the badge does not move |
| Detail header | Two buttons, on hover | ⋮ menu, always visible, at the end of the header as in rev 3 |
| Check card | One button, on hover | ⋮ menu with one item, "Retry" or "Run again", on hover |

What the menu holds:

- "Run all" first, then "Retry N failed", the same order of emphasis as in the summary.
- Under each item, a line that says what it runs, or why it is unavailable: "Nothing failed", "Wait for this check to finish" or "Sign in to run checks".
- "Retry failed" stays in the menu, disabled, when nothing failed, so the two items keep their place.

Decisions someone could disagree with:

- **The note says "modal"; rev 5 reads it as a menu**, a popover anchored to the ⋮ button. The note asks for the actions next to titles and rows, and a dialog would add a step to every action.
- **The ⋮ of a category sits at the right end of its title row**, in the same column as the ⋮ of the rows, rather than right after the title text.
- **Check cards use the same menu, on hover**, so every place works the same way. The note does not mention cards.
- **The ⋮ of a row stays visible while its menu is open**, and after it closes, because focus returns to it. On touch screens it stays visible on the selected row.

Changes from rev 4 that follow from the menu:

- Each row has two tab stops instead of three (the row and its ⋮), about 24 in the worst case.
- The knob "Actions of a row (rev 4)" applies only to rev 4.

## Lead direction from 2026-12-02: "List and detail" (split rev 4)

On 2026-12-02 the user chose "List and detail" and asked for the changes below. They are in split rev 4 (`frontend/app/src/pages/_proto/artifact-check-retry/split/rev-04.tsx`). The section "Direction" further down records the earlier choice of "At every level"; that direction and its revisions stay in the prototype.

The user's requests:

- Rename the Checks tab to "CI Pipeline".
- Group the list by category: Artifacts, Generators, User-defined checks, System checks. A category appears only when the proposed change has checks of that category; System checks always appears.
- The summary counts the failures of every check type, not only artifacts. Its buttons are "Run all", highlighted, and "Retry N failed".
- The pie charts have no actions.
- Each category has "Run all" and "Retry failed" buttons, and each row shows the same two buttons on hover.
- The header of the detail panel does not show "Retry failed" at once, and uses the same actions as the other places.

### What each category holds

From `CheckType` in `backend/infrahub/core/constants/__init__.py` and the repository validator in `backend/infrahub/git/tasks.py`:

| Category | Validators | Source of the checks |
| --- | --- | --- |
| Artifacts | `CoreArtifactValidator` | One per artifact definition, one check per target |
| Generators | `CoreGeneratorValidator` | One per generator definition, one check per target |
| User-defined checks | `CoreUserValidator` | One per check definition of a repository |
| System checks | `CoreDataValidator`, `CoreSchemaValidator`, `CoreRepositoryValidator` | Data conflicts, schema integrity, and for each repository its import status and merge conflicts. Infrahub runs them for every proposed change, so no user writes them |

### What each action does

| Scope | Where | "Retry failed" | "Run all" |
| --- | --- | --- | --- |
| All checks | Summary | "Retry 65 failed", outline button: retries the failed checks of every validator that has finished | Primary button: runs every check, as today's "Retry all" (`check_type: ALL`) |
| One category | Category header, always visible | Retries the failed checks of the finished validators of the category | Runs each check type of the category (`check_type` per type) |
| One validator | Its row and the detail header, on hover | Retries its failed checks | Runs all its checks again. For an artifact definition: renders all its artifacts, after a confirmation |
| One check | Its card, on hover | "Retry", on a failed check | "Run again", on a passed check |

### Decisions someone could disagree with

- **"Run all" on one artifact definition renders every artifact** of the definition, after a confirmation, because the label says "all" and the user asked on 2026-11-27 to run artifacts that passed again. "Run all" in a category or in the summary runs the checks as the pipeline does, which renders only the artifacts the branch changes. It needs the targets selection described in "Re-running artifacts that succeeded".
- **Data, schema and repository rows keep both buttons**, although both run the check as a whole, so every row has the same pattern (as decided for rev 3).
- **"Retry failed" appears only where something failed. "Run all" is always the right-most button**, so it stays in place when "Retry failed" is absent.
- **"Run all" is the primary button only in the summary.** In categories, rows and the detail header it is an outline button and "Retry failed" a ghost button, so the page has one primary action and keeps the same order of emphasis at every scope.
- **Hover actions cover the end of the row**, over the name and the badge, behind a fade. The row does not change width or wrap. The buttons appear in 100 ms on hover and at once on keyboard focus, and with reduced motion they appear without a fade. On screens without hover, they stay visible on the selected row and in the detail header.
- **The pie charts stay one per check type**, as today, although the list now groups by category. Not decided.

### Comparison knob

"Actions of a row (rev 4)" applies to the rows, the detail header and the check cards:

- "On hover", the default, as the user asked
- "Always shown": the names of the rows get much shorter
- "In a menu": a ⋮ menu on each row, header and card

The knob exists because the request about the detail header can be read as "on hover" or as "in a menu".

### Known limits of rev 4

- **Keyboard:** each row has three tab stops (the row, "Retry failed", "Run all"). With the 12 validators of the worst case, about 36 stops come before the detail panel.
- **At the default list width of 320 px**, the buttons of "User-defined checks" wrap below the category name, aligned to the right.
- **Scope:** rev 4 has the phase 2 scope. Not decided: what phase 1 (#11724 only) looks like in this direction. The fallbacks listed in "What the backend supports for each action" apply: generator, user and repository rows run their whole check type, and generator and user cards have no actions.
- **Checks tab badge knob:** "Failed artifacts" shows the failed checks of every type in rev 4.

### Prototype data

`fixtures-v3.ts`:

- Data Conflict and Schema Integrity are in every dataset that has checks, because they run for every proposed change.
- New dataset "Only system checks".
- The worst case has a second generator, a second user check and a second repository, so each category has several rows. The failure of the repository validator is now a merge conflict, which is what the validator checks.
- "No checks" shows "System checks" with "Not run yet."

## Direction

- **Chosen direction from 2026-12-02: "List and detail" (`split`) rev 6**, chosen by the user. The notes below record the earlier choice of "At every level".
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

## Review of all directions (rev 4 → rev 5)

On 2026-12-01 the user asked for a review of every direction with the full design-jam review: `emil-ui-polish`, `emil-surfaces`, `break-ui`, `emil-ui-review` with the *Usability* list, and `emil-prep-for-prod` without its marketing and SEO checks. The checks ran on the running prototype with every dataset, both retry outcomes, 1024 px and 720 px widths, dark mode and the keyboard. The user kept all four directions and asked for every fix to be applied. The new revisions are:

- rev 5 of "At every level" (phase 1, from rev 4)
- rev 6 of "At every level" (phase 2, from rev 3)
- rev 3 of "Failures first" and of "List and detail" (from their rev 2)

| Before | After | Why |
| --- | --- | --- |
| The page retry button disappeared on click, and "Run all checks again" moved under the pointer | The button stays in place as a disabled "Retrying…" until the retried checks finish | A second click started the whole pipeline; focus was also lost |
| While a retry ran, the summary dropped the retried failures; in phase 2 it said that checks being retried "can be retried when their check finishes" | A line "Retrying 37 artifacts in 2 definitions…"; only failures in a check that was already running are listed as waiting | The engineer can tell that the retry runs (the riskiest assumption in the brief) |
| A data, schema or repository check that runs again kept its old failure badge | No badge while it runs, because its result is computed again | The old count is out of date |
| At 720 px (1440 px at 200% zoom) the summary text shrank to one word per line | The text keeps at least 18 rem, so the buttons wrap below it | Unreadable at high zoom |
| Phase 1: "The retry did not run" said "Run the check again", with no such action on the row | The prototype uses #11724's messages ("Run the artifact checks again"), and the notice holds a "Run artifact checks again" button | The message names an action that exists, next to it |
| Each pie chart added two unnamed keyboard stops | Charts are out of the keyboard order and read as one image with a text equivalent ("Artifact validators: 1 passed, 2 failed, 1 running") | Twelve empty stops came before the summary actions |
| Counts and badges did not line up across rows | Every row reserves the space of "Retry failed" | Rows scan as a list (*Law of Similarity*) |
| Row names mixed "Generator Validator: x", "Check: x" and bare names; the meta text mixed "1,000 artifacts", "Data check" and "48 targets" | Bare names; the type and count beside them ("Generator check · 48 targets") | Rows that work the same way look the same |
| Nothing said what a retry achieved once it ended | "Retried artifacts: 38 passed, 19 failed again." in the summary | A flow ends with its result (*Peak-End Rule*) |
| No loading state, no state for a list that failed to load | "Loading" and "Failed to load" on the Data knob; the error says what happened and offers "Try again" | Required states |
| A screen reader read a running row as "Loading... name" | The spinner is hidden from screen readers and the row adds "(running)" | The spinner's built-in text is wrong here |
| When signed out, the reason was only in tooltips | "Sign in to run checks." in the summary | Feedback is visible without hovering |
| Card borders used `red-400`, `green-400`, `yellow-400` | Theme colours: `danger`, `success`, `warning` | Theme tokens in both themes |

Found while checking the fixes:

- **Row names collapsed at 720 px** once the type text was added. Row names now keep at least 10 rem (7 rem in the list and detail header), and the type text shortens first.

Accepted without change:

- **Icon buttons of about 24 px** (row menus). This matches the other icon buttons in Infrahub, on a desktop view.
- **"List and detail" at 1024 px with the sidebar open**: the detail column stays narrow and shortens names and error lines. This is a cost of the direction, recorded in `02-directions.md`.
- **Screen-reader reading order** was not checked with VoiceOver.

For the implementation, not the prototype:

- The real view needs a client-side record of what the engineer retried, because the mutation returns only `ok` (`useRetryTracker` in `review-parts-v1.tsx`). "Passed on retry" and "Failed again" need the same record.
- The production `PieChart` needs `accessibilityLayer={false}` on the chart, `rootTabIndex={-1}` on the pie and a text equivalent.
- The `Spinner` of `@infrahub/ui` always says "Loading..."; it needs a label property.

Not applied, because only the fixes were approved; each is still open:

- **A.** The artifact chart counts definitions, so it shows about three quarters red for 59 failures out of 1,970 artifacts. Counting artifacts would match the summary.
- **B.** "Retry failed" on rows can read as a status ("the retry failed"). "Retry failures" avoids that.
- **C.** Phase 2: "Retry failed" on Data Conflict suggests that a retry resolves conflicts; "View conflicts" would match the fix.
- **D.** Phase 1 explains a hidden control in the summary ("Run them again from the menu under their chart"). A row menu with "Run generator checks again" on failing rows would remove the sentence.
- **E.** "Run again" on one definition in phase 1: the review recommends leaving it out, as rev 4 and rev 5 do.

## Values

- **Checks tab badge**: the number of validators, as today (decided 2026-12-01 with the review fixes, to keep phase 1 small). The knob keeps "Failed artifacts" for comparison.
- **List width in "List and detail"**: 320 px (decided 2026-12-01).
- **Failures shown per definition in "Failures first" rev 1**: fixed at 5. Rev 2 has no use for it.
- **Check cards per page**: 10, as today.
- **Actions in "List and detail"**: one ⋮ menu with "Run all" and "Retry failed" (rev 5, the user's note of 2026-12-02). Rev 4 showed buttons on hover; its knob keeps "Always shown" and "In a menu" for comparison.
- **Actions on a check card in "List and detail"**: a "Retry" button on each failed check, always visible, and "Run again" on hover on a passed check (rev 6, the user's note of 2026-12-02).
- **Rows of a category before "Show all"**: 5 (rev 7).
- **Actions**: only what #11724 supports (rev 8). The *Checks tab badge* knob is resolved to the number of validators; rev 8 has no "Failed artifacts" badge.
- **Name of the tab**: "CI Pipeline" (the user's request of 2026-12-02).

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
