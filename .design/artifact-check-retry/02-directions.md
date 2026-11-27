# Retry artifact checks: three directions

Prototype route: `/_proto/artifact-check-retry` (`frontend/app/src/pages/_proto/artifact-check-retry/`). Every direction is rev 1. The history panel switches directions and sets three screen states on its knobs:

- **Data**:
  - Worst case: 4 artifact definitions, with 10 failed out of 1,000, 47 failed out of 250, one passing, and one still running with 2 failures; plus 5 other validators, 2 of them failed.
  - Nothing failed
  - One small definition
  - No checks
  - Signed out
- **After a retry**: the retried artifacts pass, some fail again, or the backend rejects the retry in a background task.
- **Checks tab badge**: today's validator count, or the number of failed artifacts.

The worst-case data includes a 96-character target name, a Japanese target name, a target with no display label (a UUID), a one-letter target name, an 82-character definition name and multi-line Jinja errors.

## What every direction shares

These come from the brief and from `01-system.md`, so the directions do not differ on them:

- **Actions**:
  - retry the failed artifacts of the whole proposed change
  - retry the failures of one definition
  - retry one failed artifact
  - run changed artifacts again for one definition
  - run all checks again, which is today's "Retry all"
- **"Retry N failed artifacts" sends one request per definition**, with `validator_id` and `retry_failed_only`, and only for the definitions whose checks have finished. One request with `retry_failed_only` and no `validator_id` would include a definition that is still running, and the backend would reject that part in a background task (`refresh_artifacts` and `_ensure_failed_retry_is_possible` in `backend/infrahub/proposed_change/tasks.py`). The page says how many failures wait for a running definition.
- **An action that cannot run is not offered.** There is no failed-only retry on a successful check or definition. While a definition's checks run, its actions are disabled, and a tooltip says why. Signed out, every action is disabled with "Sign in to retry checks".
- **"Run changed artifacts again"** carries the sentence "Renders again the artifacts this branch changes. Failures it does not change stay failed." The user chose this label on 2026-11-27.
- **The retry state is visible**:
  - the definition shows a spinner and the number of artifacts rendering
  - each retried check shows "Rendering…", then "Passed on retry" or "Failed again"
  - in the real view this needs the validator list to poll while a validator is queued or in progress (`01-system.md`, Missing)
- **A rejected retry is shown next to what was retried**: "The retry did not run", the backend message, and a link to the failed task in Tasks. In the real view this needs a query of the proposed change's failed tasks after a retry, or a backend change in #11724.
- **Retrying one artifact puts its whole definition back into the queued state.** A scoped retry starts the definition's validator again (`start_validator` in `backend/infrahub/validators/tasks.py` sets `queued`), and a lock runs one validation per definition at a time. So "retry one to confirm the fix, then retry the rest" means waiting for the first retry to finish. Until then the other failures of that definition cannot be retried. Every direction shows this wait with the running state and the disabled reason.
- **Failed checks are listed first**, as #11735 does.
- **Built from** `Button` (`outline` for scope actions, `primary` for the page action, `ghost` for the rest), `Tooltip`, `Menu` and `Spinner` from `@infrahub/ui`, and `Badge` and `CodeViewer` from the app. Nothing new is built for the product.

The "Today" variant is the Checks view as it ships, fed with the same data, so the three directions can be compared with it.

## At every level (`inline`)

**Bet:** the engineer looks for a retry on the thing that failed. Each action sits on what it retries:

- the page: a summary bar with "Retry 57 failed artifacts" and "Run all checks again"
- each definition row: "Retry 10 failed" and a menu with "Run changed artifacts again"
- each failed check card: "Retry"

The structure of today's view stays: pie charts, one accordion row per validator, check cards. The accordion header becomes a disclosure button with the actions beside it, not inside it, so a click on an action does not open or close the row. *Law of Proximity, Fitts's Law, Jakob's Law.*

**Cost:**

- Failures of a definition are only visible after opening its row, so 10 failures in 1,000 still take a click per definition to find (*Selective Attention*).
- The page holds many buttons with the same label pattern, one per row and one per failed card.
- The pie charts still count validators and still say "1 failure" for 10 failed artifacts.

**Suits:** an engineer who knows which definition broke and wants the smallest change to the view they already use.

## Failures first (`failures-first`)

**Bet:** after a failed proposed change, the engineer's task is to fix failures, not to read every check. A "Failed artifacts" panel at the top collects every failed artifact, grouped by definition, and every retry happens there:

- per artifact: the first line of its error, "Message" and "Retry"
- per definition: "Retry 10" and its menu
- for all: "Retry all 57"

The panel shows a set number of failures per definition (knob: 3 to 20, 5 by default) and "Show all 47". A group stays after its last failure passes, so the engineer views the result. The full validator list stays below under "All checks", read-only. *Von Restorff Effect, Law of Common Region, Zeigarnik Effect, Chunking.*

**Cost:**

- Failures appear twice: in the panel and in the full list.
- The view gets longer, and the panel is a new section to build and test.
- Other check types (data, repository) are not in the panel, because the backend cannot retry them alone, so the panel does not answer "what failed?" for them.

**Suits:** an engineer fixing a template that broke many artifacts across definitions, retrying one artifact to confirm the fix and then the rest.

## List and detail (`split`)

**Bet:** engineers know the layout of CI tools (GitHub Actions, GitLab pipelines): a list of jobs on the left and the selected job on the right, with "Re-run failed jobs" at the top.

- **Left**: the page summary with "Retry 57 failed artifacts" and "Run all checks again", then the artifact definitions and the other checks. Each entry shows its state and "10 of 1,000 artifacts failed".
- **Right**: the selected validator at full height. Its header holds "Run changed artifacts again" and "Retry 10 failed". Below it, a "Failed / All" filter (Failed when there are failures) and 25 rows per page, each with its error line and "Retry".

Knob: list width, 240 to 440 px, 320 by default. *Jakob's Law, Miller's Law, Law of Common Region.*

**Cost:**

- It is the biggest change to the Checks view. The brief keeps a full redesign of the view out of scope.
- One validator is visible at a time, so comparing definitions means clicking between them.
- At narrow widths the list takes a third of the content area.
- It needs a selected-validator state, probably in the URL.

**Suits:** proposed changes with many large definitions, where an engineer works through one definition at a time.

## Not tried

- **A selection model** (checkboxes on failed checks, then "Retry selected"). The backend takes `check_ids` for one validator per request, and the brief names no need to pick a few failures among many. One "Retry" per check covers "retry one to confirm the fix".
- **A single "Retry" menu holding every scope on the page.** Each scope then needs the engineer to name the definition from a list, which the row already knows (*Hick's Law*).
