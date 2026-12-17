# Review comments and prompts for AI agents

Write these whenever the review gives feedback on a change: always in PR mode, and in branch mode
when the user asks for comments or for a prompt that another agent will follow. Each comment
carries a prompt that an AI agent can follow without this conversation or the pull request page,
and one main comment gathers every prompt, so the author can hand all the fixes to an agent at
once.

## One comment per finding

Write one for each Fix, Ask and kept P3 finding. Skip Declined, Pre-existing and Out of scope
findings.

````markdown
**<P1 | P2 | P3>: <the finding, in one sentence>**

<Why it matters, in one or two sentences, with the rule as `path:line`.>

<The change to make. Use a ```suggestion block only when it replaces exactly the commented lines.>

<details>
<summary>Prompt for AI agents</summary>

```text
Check that this finding is still true for the current code; if it is, fix it.

File: <path>:<line>
Finding: <the finding>
Read first: <the rule and the article the finding cites, as path:line>
Fix: <what to change, and where>

Apply the same fix to every copy of this pattern in the change. Add a test for each state or
branch the fix adds. Update the docs, changelog fragments and dev/specs files the fix makes untrue.
```

</details>
````

For an Ask, the comment asks the author the question, and the prompt says to ask the author
before changing code.

## The main comment

````markdown
## Review: <n> findings (P1: <n>, P2: <n>, P3: <n>)

<Two or three sentences: what blocks the merge, if anything, and what the author should do first.>

| Grade | Finding | Where |
|---|---|---|
| P1 | <finding> | `<path>:<line>` |

### Questions
- <each Ask, as a question to the author>

### Not on a changed line
- <each finding whose line is not in the diff, with its prompt>

<details>
<summary>Prompt for AI agents (all <n> findings)</summary>

```text
Fix the review findings below on branch <headRefName>. Check that each one is still true for the
current code before you change it.

Read first: <every rule and article the findings cite, each path once>

1. <path>:<line>: <finding>. Fix: <what to change>
2. ...

For each fix, apply it to every copy of the pattern in the change, add a test for each state or
branch it adds, and update the docs, changelog fragments and dev/specs files it makes untrue.
Then run: <the lint and test commands that the touched areas' AGENTS.md files list>
```

</details>
````

Leave out empty sections. Order the table and the numbered list by grade, P1 first.

## Posting

Post only when the arguments say `comment` or the user asks; otherwise add the comments to the
report under "Comments", so the user can post them. Post one review whose body is the main comment
and whose inline comments are the finding comments:

```bash
gh api "repos/{owner}/{repo}/pulls/<n>/reviews" --method POST --input <file.json>
```

with `{"commit_id": "<headRefOid>", "event": "COMMENT", "body": "<main comment>", "comments":
[{"path": "<path>", "line": <line>, "side": "RIGHT", "body": "<comment>"}]}`. GitHub rejects an
inline comment on a line outside the diff, so such a finding goes under "Not on a changed line" in
the main comment instead. Never approve or request changes: the event is always `COMMENT`.
