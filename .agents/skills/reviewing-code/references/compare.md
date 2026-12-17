# Compare with the pull request review

Run after people or bots have commented on the pull request, to find what the local review
missed.

1. Read the saved report `pr-<n>.md`, or the one named after the pull request's `headRefName`.
   If there is none, say so and stop.
2. Collect inline comments with `gh api repos/{owner}/{repo}/pulls/<n>/comments --paginate`, and
   review bodies and conversation comments with `gh pr view <n> --json reviews,comments`. Skip
   replies, bot status messages, the review this skill posted (its body starts with
   `## Review:`), and inline comments on a commit made after the report.
3. Classify each comment against the report by file, line and issue:
   - **Caught**: in any report section except Declined.
   - **Declined locally**: in Declined; check that the reason still holds.
   - **Missed**: not in the report. Read the code to decide whether the comment is right. A miss
     on a line a fix changed is "introduced by a fix".
4. For each real miss, name the check that should have caught it and why it did not: a missing
   rule, an article not loaded, a file out of scope, a reviewer that missed the rule, a claim not
   checked against its code, or a fix.
5. Report the counts (caught, declined, missed, introduced by a fix, wrong comments), then follow
   `references/improve.md`.
