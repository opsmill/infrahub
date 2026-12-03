Published copy: https://claude.ai/artifact/5rTpmTKsZuywg8UaCur8dJ (private until shared)

# Retry checks from the CI Pipeline tab of a proposed change

Sources: [INFP-778](https://opsmill.atlassian.net/browse/INFP-778), [IFC-3667](https://opsmill.atlassian.net/browse/IFC-3667), [opsmill/infrahub#11724](https://github.com/opsmill/infrahub/pull/11724) (retry inputs, open), [opsmill/infrahub#11735](https://github.com/opsmill/infrahub/pull/11735) (failed checks first, open), and the design session of 2026-11-27 to 2026-12-02.

## What and why

From `00-brief.md`, approved by the user:

- **Done looks like**: from the proposed change's checks, the engineer retries all failed artifact checks, the failed checks of one artifact definition, one failed artifact, or every artifact check of one definition, and the results update until the retry completes.
- **Who**: a network engineer reviews a proposed change where about 10 artifacts out of 1,000 failed to generate. They just fixed the cause, for example a template imported from Git. They retry one artifact to confirm the fix, then retry the remaining failures.
- **Riskiest assumption**: the record of past failures is still available when the engineer retries. When it is not, the backend accepts the request and refuses the retry in a background task.

## Proposal

"List and detail", split rev 8. Prototype: `/_proto/artifact-check-retry?dj.variant=split&dj.rev=8` on the branch `ple-design/artifact-check-retry`. Review level: full (`04-review.md`).

- The tab is renamed **CI Pipeline**.
- A summary counts the failed checks of every type, by category, with **Retry N failed** and **Run all** (the main action).
- The list on the left groups validators into **Artifacts, Generators, User-defined checks and System checks**. Only System checks is always shown. Failed and running rows come first. A category shows 5 rows, then **Show all N**.
- A ⋮ menu holds **Run all** and **Retry N failed**: always visible on each category title and in the header of the selected validator, on hover or focus on each row. Each item says what it runs, or why it is unavailable.
- The detail on the right lists the checks of the selected validator, failed first, 10 per page. A failed artifact has a **Retry** button; a passed artifact shows **Run again** on hover.
- The pie charts stay one per check type, without actions.
- Only the actions #11724 supports: generator and user check cards have no action, and "Retry failed" on a check type other than artifacts runs that type again (`03-decisions.md`, "Split rev 8").

Screenshots, in `shots/`:

| State | File |
| --- | --- |
| Overview | `shots/01-overview.png` |
| Menu of a row | `shots/02-row-menu.png` |
| Menu of a category | `shots/03-category-menu.png` |
| Retry of one artifact, running | `shots/04-retry-one.png` |
| Retry of one artifact, passed | `shots/05-retry-one-passed.png` |
| Run again on a passed artifact, on hover | `shots/06-run-again-on-hover.png` |
| Retry of every failed check, running | `shots/07-retry-all-running.png` |
| Confirmation before rendering a definition again | `shots/08-render-confirmation.png` |
| Retry refused by the backend | `shots/09-retry-rejected.png` |
| Many definitions, "Show all" | `shots/10-many-definitions.png` |
| Only system checks | `shots/11-only-system-checks.png` |
| No checks | `shots/12-no-checks.png` |
| Signed out | `shots/13-signed-out.png` |
| Failed to load | `shots/14-failed-to-load.png` |
| Window narrower than 1024 px | `shots/15-narrow-window.png` |

## Rejected directions

- **At every level (`inline`)** kept today's accordion of validators and put each action on what it retries. It was the lead direction until the user chose "List and detail" on 2026-12-02. Its costs, recorded in `02-directions.md`: the failures of a definition show only after opening its row, the page holds a button per row and per failed card, and the pie charts still count validators.
- **Failures first (`failures-first`)** collected every failed artifact in a panel above the list. The user did not choose it. Its costs, recorded in `02-directions.md`: failures appear twice, in the panel and in the list, and the panel cannot answer "what failed?" for data, schema and repository checks, which cannot be retried alone.

## Decisions

From `03-decisions.md`:

- Group the list by category; System checks is always shown, because Infrahub runs those checks for every proposed change.
- The summary counts the failures of every check type.
- One ⋮ menu for "Run all" and "Retry failed" in every place, instead of buttons. The user's word "modal" was read as a menu.
- A direct "Retry" button on each failed artifact, always visible; "Run again" on a passed artifact only on hover.
- "Show all" after 5 rows per category; failed rows first.
- Categories come from the type of each validator (`__typename`), which the view already receives: no backend change.
- Load the checks of the selected validator a page at a time, failed first; remove the list query's unused load of every check.
- The order of the cards is fixed while a validator stays open, so the result of a retry shows where the engineer pressed Retry.

## Open questions

- Whether to extend #11724 to generators and user checks (`validator_id`, `check_ids`), so their rows and cards can retry only what failed.
- How to show a retry the backend refuses in a background task, next to what was retried: a query of the proposed change's failed tasks, or a change to #11724 that refuses before returning `ok`. Phase 1 shows a toast with a link to the Tasks tab.
- Who proposes these input changes to the author of #11724.

## System gaps

From `01-system.md`, "Missing":

- A running state per scope: the mutation returns no task ID, so the view polls the validator list while a validator runs.
- A way to view a background refusal from the CI Pipeline tab.
- A count of failed checks per validator, in the list query.
- A per-check retry action on the check card.

## History

- Directions and revisions: `/_proto/artifact-check-retry?dj.variant=<variant>&dj.rev=<n>` on `ple-design/artifact-check-retry`, with `inline` rev 1 to 6, `failures-first` rev 1 to 3, `split` rev 1 to 8, and `today` rev 1. Old revisions change if design tokens change.
- Canvas: https://claude.ai/artifact/Mnbfp3jXS6rvGMKHRoDv3M
- Every decision: `git log -p .design/artifact-check-retry/`
- Implementation: https://github.com/opsmill/infrahub/pull/11868 (draft, opened 2026-12-03). The prototype route and files were removed on 2026-12-02 (commit 82111fe8af).
