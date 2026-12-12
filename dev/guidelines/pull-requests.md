# Pull Request Descriptions

> Part of: `dev/guidelines/` | Related: [Git Workflow](git-workflow.md),
> [Writing Documentation](documentation.md)

How to write the title and description of a pull request, by hand or with an agent. The sections
follow `.github/pull_request_template.md`.

The reviewer already has the diff and the CI results. Write what neither of them shows: why the
change is needed, the decisions behind it, where to look, and the evidence that it works.

## Title

Use `<type>: <short description> [<issue reference>]`, where the description says what changes for
the reader of the release history.

For the issue reference, use the GitHub issue (`#1234`) when there is one, and the Jira key
(`IFC-1234`) only when there is no GitHub issue: external contributors cannot open Jira. Do not add
the PR number: GitHub appends it to the title when it merges the PR.

```text
✅ fix: log "New commit detected" only for a branch the sync imports [#8859]
✅ fix: log "New commit detected" only for a branch the sync imports [IFC-2448]
❌ fix: update base.py and repository.py
❌ fix: log "New commit detected" only for a branch the sync imports [#8859] (#11426)
```

## Sections

Delete every section that has nothing to say. Do not write "N/A": an empty heading costs the
reviewer a read and tells them nothing. A dependency bump, a lint fix or a typo fix needs one line
under **Why**.

### Why

State the problem as users, operators or developers meet it today, then what the PR achieves. Add
what the PR deliberately does not do when a reviewer would otherwise ask.

Put the GitHub issue on the `Closes` line when there is one. GitHub closes the issue when the PR
merges into the default branch, `stable`; a PR into `develop` or a release branch leaves it open.
`Closes` has no effect on a Jira key, so put a Jira issue on the `Jira` line, next to the
GitHub issue or on its own. Link the design doc and the spec when they exist, and the related pull
requests: the ones this PR depends on, the ones that build on it, and the order in which they merge.

### Approach and decisions

Describe what the diff does not show: the approach, the alternatives considered and rejected, the
behavior that changes, and what deliberately stays the same. Name an alternative only when it was a
real option; do not invent one to fill the section. Never list files, functions or commits; the
diff lists them better.

```markdown
✅ The caches now hold each GraphQL schema with a weak reference, so a schema is freed once the
   registry drops it. Validation errors are not cached: their traceback references the schema.
❌ - Updated `execution.py`
   - Added tests in `test_execution.py`
```

#### Diagrams

Add a mermaid diagram when the change alters a flow between components, the data passed between
them, or a state transition. A diagram of the path the data takes explains such a change faster
than the prose that describes it.

- Show a before and an after when the change moves a step or adds a branch
- Keep a diagram to about ten nodes, and split a larger flow into one diagram per stage
- Label nodes and edges with what happens, in plain words, not only with function names

````markdown
```mermaid
flowchart LR
  M["mutation"] --> R["generator-run flow<br>(1) dropped the caller's account"]
  R --> G["SDK generator<br>(2) the client copy dropped it"]
```
````

### Review guide

Write this section when the diff spans several areas. Say where to start, which parts need the most
scrutiny, and which parts are mechanical or generated. Name modules and symbols, not line numbers:
line numbers are wrong after the next push.

### Evidence

Give the proof that CI does not show:

- A test that fails on the base branch and passes on this branch, with the failure it reports
- Checks on a running stack, and what was observed
- Measurements, as a before and after comparison
- Screenshots or a recording of a UI change

Do not list the commands CI already runs or their pass counts. End with a **Not verified** line that
names what you did not check, so the reviewer knows where the evidence stops.

```markdown
✅ `test_schema_is_released_after_executing_queries` fails on `stable`: the schema is still
   referenced after the registry drops it. It passes on this branch.
   Not verified: the memory use of a task worker under a production schema.
❌ uv run pytest backend/tests/unit/graphql/  # 412 passed
```

### Impact

Keep only the lines that apply: a user-visible change, with its changelog fragment, an upgrade or
migration step, a configuration change, an API change, or a performance change.

### Checklist

Tick a box only when the item is done or does not apply. Each box records the author's judgment,
such as whether a change is visible to users, which the reviewer cannot read from the diff or CI. Only the human author ticks "I have reviewed AI generated
content": an agent leaves it unticked.

## Length

Write **Why** and **Approach and decisions** so a reviewer reads them in about a minute. Put test
tables, logs and long measurements in a `<details>` block:

```markdown
<details>
<summary>Memory per schema update, 30 updates</summary>

| Code | First update | Last update |
|---|---|---|
| ... | ... | ... |

</details>
```

## Writing the Description with an Agent

- **Write it last**: generate the description after the last code change, from the diff, not from
  the plan the agent started with
- **Check every claim**: apply the AGENTS.md rule on checking a PR description against the diff, and
  remove any claim the diff does not support
- **Fill the template, not a fixed shape**: use the sections in `.github/pull_request_template.md`
  and delete the ones with nothing to say
- **Update it after review**: when a push changes behavior, the approach or the evidence, rewrite
  the description so it describes the branch as it is now. Do not describe earlier versions or how
  the change got there: the author or a reviewer says what changed between pushes in a PR comment
