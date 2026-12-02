# Directions

No new directions were built. The frontend lead picked option 3 of the 2 November proposal
(https://claude.ai/artifact/5ym6ifSMPLumJvTC6YYrcW) in the PR review, without the
"Go to" and "Documentation" cards on the right of its search page.

- Option 1 (infinite scroll in the dialog only) rejected: users cannot keep the results
  open while they open several of them.
- Option 2 (search page, dialog limited to 4 nodes) rejected: the dialog already loads
  more nodes as the user scrolls on `develop`, and option 2 would remove that.
- Option 3 kept, without the right-hand cards: "Go to" and "Documentation" matches stay
  in the dialog, where the user started the search.
