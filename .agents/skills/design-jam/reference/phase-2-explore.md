# Phase 2: Explore

Read this when phase 2 starts.

Run `emil-prototype`, or the public `prototype` when it is not installed. If preflight
marks the skill "you type", ask the user to type its command with the brief and wait for
the result; otherwise invoke it. Build 3 or 4 directions
that differ in structure: information architecture, order of steps, or where the work
happens. If they differ only in spacing and colour, they are one direction.

- Put the prototype on one route in the running app, with a URL you can paste into Slack.
  If the app has no good place for it, create one and record that in `01-system.md`.
- Decide where it mounts and record it in `01-system.md`. If every direction changes only
  the content area, mount inside the app layout and pass the panel `frame`. If any
  direction changes the shell (navigation, header, a global banner), mount at a top-level
  route without layout and have each revision render its own shell.
- Read [`revisions.md`](revisions.md), then add the history panel, driving `dj.variant`.
  Every direction is `dj.rev=1` in this phase. The panel's picker replaces the picker that
  `prototype` and `emil-prototype` build: draw no other switcher on the screen.
- Mark every prototype-only file, and every line added to shared config, with a
  `PROTOTYPE design-jam <slug>` comment when you create it. Teardown searches for it. A
  format without comments, such as JSON, gets no marker: list the line in `01-system.md`
  instead, and teardown removes it from there.
- Put any value you would otherwise be asked to change (a width, a threshold, a column
  count) on a knob. Add at most three value knobs per direction (dataset and screen-state
  knobs do not count), because each knob is a decision
  the user still has to make; a fourth means the direction is not ready to show.

Write `02-directions.md`: one section per direction, saying what it bets on, what it costs
and who it suits. When a bet rests on a law from the *Usability* list in
[`review-checklist.md`](review-checklist.md), name it ("groups by readiness: Law of Common
Region"). Do not recommend one yet.

Before the checkpoint, open the draft design PR (see
[`design-pr.md`](design-pr.md)), pass its URL to the panel as
`prUrl`, then commit and push. The PR's preview is the first link other reviewers can open.

At the checkpoint the user picks one direction, or parts of several. Phase 3 says how to
build a choice that combines directions.

## Conditional skills

Use these only when their condition holds:

- `emil-animations`, or the public `animate` when it is not installed, in this phase or in
  phase 3, when motion carries meaning: something enters, changes state or follows a drag.
  Hover colours do not count.
- `emil-get-creative` (paid; the user types `/emil-get-creative` when preflight marks it
  "you type"), when nothing in
  Infrahub or in common products is like the thing. Lists, detail views, diffs and forms
  never qualify. Skip it when it is not installed, and say so.
