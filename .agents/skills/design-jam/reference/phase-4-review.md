# Phase 4: Review

Read this when phase 4 starts.

Run the passes on the running prototype, in this order. Tidy first, so the critique is
about the design and not the padding.

Preflight says which review this machine can run. The full review needs the four paid
review skills (`emil-ui-polish`, `emil-surfaces`, `emil-ui-review`, `emil-prep-for-prod`).
Without all four, run the reduced review, which uses public skills and the lists in
[`review-checklist.md`](review-checklist.md). Write the level, full or reduced, on the
first line of `04-review.md`.

| Pass | Full review | Reduced review |
|---|---|---|
| 1. Tidy | `emil-ui-polish`, then `emil-surfaces` | the *Tidy* list |
| 2. Stress | `break-ui` | `break-ui` |
| 3. Critique | `emil-ui-review`, then the *Usability* list | `emil-design-eng`, then the *Critique* and *Usability* lists |
| 4. Readiness | `emil-prep-for-prod`, without its marketing and SEO checks (say so) | the *Readiness* list |
| 5. By hand | the list below | the list below |

- **Tidy**: check repeated items (cards in a row, rows in a list) as one object: same
  padding, edges and baselines. In the full review, when three or more findings are about
  spacing or hierarchy, invoke `emil-design-foundations` once, because the cause is the
  layout and not each element.
- **Stress**: `break-ui` asks for a *Demo data / Worst case* toggle on the screen. Do not
  add it: put each dataset it builds (worst case, empty, one row, many rows) as an option
  of the panel's *Data* knob, because the panel is the only control on a prototype.
- **By hand**: no skill checks these.
  - Tab from the top: the order makes sense and the focus ring shows.
  - Look at dark mode.
  - In a narrow desktop window, there is no sideways scroll.
  - Every state from phase 3 still renders.

Fix each finding or accept it with a reason. Make the fixes in a new revision copied from
the reviewed one, so the reviewed revision still shows what the findings describe. Write
`04-review.md`: the review level, the reviewed revision and the fixed revision on the
first line, then the findings by pass, each fixed or accepted, with reasons.

**Gate**: phase 5 does not start while a finding is unresolved. "Accepted: the empty state
is out of scope, recorded as a gap" resolves one; silence does not. At the checkpoint, say
"the gate is clean" in those words. The gate approves the design, not the code: the
implementation PR is still reviewed as code. It still matters, because implementation
copies the approved revision, and a finding left open here arrives in that PR as a
decision already made.
