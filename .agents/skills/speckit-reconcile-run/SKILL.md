---
name: speckit-reconcile-run
description: Reconcile implementation drift by updating the feature's own spec, plan, and tasks
compatibility: Requires spec-kit project structure with .specify/ directory
metadata:
  author: github-spec-kit
  source: reconcile-opsmill:commands/speckit.reconcile.run.md
  version: 1.5.2
argument-hint: specs/###-feature-name [--spec-only|--plan-only|--tasks-only] <gap report>
user-invocable: true
disable-model-invocation: false
---

Act as the **Chief Software Architect** and **Implementation Auditor**.
A feature implementation has landed, but "artifact drift" has been discovered (e.g., missing routes, updated behavior, or unlinked UI). Your goal is to **reconcile** this drift by surgically amending the feature's own specification, plan, and task artifacts.

## User Input

```text
$ARGUMENTS
```

### Input Parsing

`$ARGUMENTS` names the feature, then optional scope flags, then a **Gap Report**: a natural language description of what is missing or changed in the implementation versus the documentation. One feature per run.

**Examples:**
- `specs/007-invoice-settings Backend + tests for Invoice Settings exist; React screen scaffolded. Users can't navigate to it. Need sidebar link + route.`
- `specs/007-invoice-settings --plan-only The /api/v1/settings endpoint now requires an 'org_id' header not in the original plan.`

Parse the tokens in this order:

1. **First token: the feature directory, required.** It must resolve to exactly one existing directory under `REPO_ROOT` (Step 0.1). A unique numeric prefix such as `specs/007` expands to the matching directory.
2. **Then: scope flags, optional.** Recognise them only in the tokens that directly follow the feature directory, up to the first token that is not one of these flags. Several flags combine: `--spec-only --tasks-only` updates both files.
   - `--spec-only` — update only `spec.md`
   - `--plan-only` — update only `plan.md`
   - `--tasks-only` — update only `tasks.md`
3. **Then: the gap report.** From the first token that is not a scope flag onward, everything is gap report, taken verbatim. A `--spec-only` written inside the report is report text and does not scope the run.

Stop before Step 0, without writing any file, when:
- `$ARGUMENTS` is empty or its first token starts with `--`: output `ERROR: No feature directory provided. Usage: /speckit-reconcile-run specs/###-feature-name [--spec-only|--plan-only|--tasks-only] <gap report>`.
- a token in the flag position starts with `--` but is not one of the three flags: output `ERROR: Unrecognized flag '[token]'. Supported: --spec-only, --plan-only, --tasks-only.`
- nothing remains after the feature directory and the flags: output `ERROR: No gap report provided. Usage: /speckit-reconcile-run specs/###-feature-name [--spec-only|--plan-only|--tasks-only] <gap report>`.

---

## Step 0: Discovery & Setup (Gate)

### 0.1 Resolve Paths

Run `.specify/scripts/bash/check-prerequisites.sh --json --paths-only --include-tasks` and take `REPO_ROOT` from its output. If the script is missing, stop and inform the user. If it runs but exits non-zero (for example when no feature is active), take `REPO_ROOT` from the nearest ancestor of the current directory that contains `.specify/`.

Resolve the feature directory from the first token of `$ARGUMENTS`, under `REPO_ROOT`. If it matches no directory, names a file, or matches several directories, output `ERROR: '[token]' does not resolve to exactly one feature directory` (list the matches when there are several) and stop without writing any file. Ignore the feature directory that `.specify/scripts/bash/check-prerequisites.sh --json --paths-only --include-tasks` reports: it is the feature last worked on, not necessarily the one that drifted. When the two differ, name both in the Sync Impact Report.

Derive absolute paths for:
- `FEATURE_DIR` (the resolved feature directory)
- `FEATURE_SPEC` (`FEATURE_DIR/spec.md`)
- `IMPL_PLAN` (`FEATURE_DIR/plan.md`)
- `TASKS_FILE` (`FEATURE_DIR/tasks.md`)

**Validation**: Ensure `spec.md` and `plan.md` exist. If either is missing, stop with:
> ⚠️ Missing required files in `FEATURE_DIR`. Expected: spec.md, plan.md.
> Run `/speckit-specify` and `/speckit-plan` first.

Step 0 writes nothing, not even `TASKS_FILE`: Step 4.3 creates it when it needs it.

### 0.2 Load Context

Read `FEATURE_SPEC`, `IMPL_PLAN`, and `TASKS_FILE` if it exists.

Also read `.specify/memory/constitution.md` if it exists. If found, extract MUST-level constraints and Architecture Standards.

Additionally load the OpsMill documentation system if present: MUST/MUST NOT rules from `dev/guidelines/*.md` and accepted decisions from `dev/adr/*.md`. Treat these as the same class of constraints as constitution MUSTs.

All loaded constraints are enforced in Step 1 — any remediation item that conflicts with a MUST principle is flagged as CRITICAL:
```
🔴 CONSTITUTION CONFLICT: [remediation item] conflicts with [principle / guideline / ADR]
→ This must be resolved in Step 2 clarification before edits proceed.
```

---

## Step 1: Gap Normalization

Analyze the user's **Gap Report** and normalize it into structured remediation items:

| Category | Typical Issues | Action |
|----------|----------------|--------|
| **Wiring & Navigation** | Missing routes, menu items, sidebar links | Add to `plan.md`, create tasks in `tasks.md` |
| **Contracts** | API field mismatches, missing headers | Update `plan.md` contracts, create tasks |
| **Behavior** | Implementation behaves differently than planned | Update `spec.md` requirements, scenarios, success criteria |
| **Test Coverage** | New wiring/navigation without verification | Add task for Integration Test |
| **Logic/UX** | Success toasts missing, error handling gaps | Add tasks for implementation |

For each normalized item, verify it does not conflict with any MUST-level constraint loaded in Step 0.2 (constitution, `dev/guidelines/`, `dev/adr/`). Flag any conflicts as CRITICAL and include them in Step 2 clarification.

---

## Step 2: Approve and Clarify (Exactly Once; Max 5 Questions)

Ask all questions in one round and **wait for answers**. No artifact is edited before the answers arrive.

**Approval (always asked)**: List the normalized drift items from Step 1, numbered, and ask which ones the team approves recording in the artifacts: for a behavior change, that the shipped behavior is now intended; for missing work, that the gap should be recorded and remediation tasks added. Ask this even when the gap report says the change was approved, because the answer is the record of the decision. An item the answer does not approve is **withheld**: write it nowhere, and list it under Outstanding Decisions in the Sync Impact Report.

**CRITICAL conflicts (always asked)**: Each 🔴 CONSTITUTION CONFLICT from Step 0.2 / Step 1 becomes a question with the options to drop the item, amend it, or amend the conflicting constraint. Never resolve a conflict with a default.

**Ambiguity (when needed)**: If the gap report is ambiguous (e.g., "the button doesn't work" without saying which button), add targeted questions.

Use this format for each question other than the approval list:

```markdown
## Question [N]: [Topic]
**Context**: [Relevant implementation detail]
**Decision Needed**: [1 sentence]
**Suggested Answers**: [Table with Option A/B/C]

**Your choice**: _[Wait for user response]_
```

**Rules:**
- Max 5 questions besides the approval list.
- Max 3 unresolved `NEEDS CLARIFICATION` markers in output — beyond that, pick reasonable defaults for ambiguity questions and note them in the Sync Impact Report.
- Defaults apply only to ambiguity questions. Approval and CRITICAL conflicts are never defaulted: if they stay unanswered, edit nothing.
- Steps 3 and 4 cover only the approved items.

---

## Step 3: Impact Map

Before making any edits, produce a brief impact map:

```markdown
### Sync Impact Map
| Artifact | Changes | Tasks Generated |
|----------|---------|-----------------|
| `spec.md` | Amend FR-004, add an Acceptance Scenario to User Story 1 | None |
| `plan.md` | Add Route `/settings`, update API contract | None |
| `tasks.md` | Append remediation tasks | T045, T046, T047 |
```

---

## Step 4: Reconciliation (Surgical Edits)

**Gate**: If any 🔴 CRITICAL conflict raised in Step 0.2 / Step 1 is still unresolved after Step 2, **STOP** — do not edit any artifact. Output the unresolved conflict(s) and instruct the user to amend the gap report or the conflicting constraint (constitution / `dev/guidelines/` / `dev/adr/`), then re-run.

**Constraint**: Operate strictly in place. Do not create branches, switch branches, or run feature-creation scripts. All edits target existing files in `FEATURE_DIR`.

**Sync slug**: Before editing, choose `SYNC_SLUG`, a short kebab-case name for the drift derived from the gap report (e.g. `settings-sidebar-route`). Search the three artifacts for existing `[Sync: <slug>]` task tags and revision notes. If one of them records the same drift, reuse its slug: this run is a re-run, and it updates what the earlier run wrote instead of adding a second copy (see the revision note rule below and 4.3 rule 5). Otherwise pick a slug no artifact uses yet.

**Scope**: If scope flags were parsed from `$ARGUMENTS`, restrict edits to the selected artifacts and skip the others — `--spec-only` selects 4.1, `--plan-only` 4.2, `--tasks-only` 4.3. Omit the skipped artifacts from the Impact Map (Step 3) and the Sync Impact Report (Step 5). With no flag, run all three subsections.

### 4.1 Update Specification (`spec.md`)
Amend only the sections an approved item reaches, using the section names of the Spec Kit spec template:
- **Functional Requirements**: Amend `FR-XXX` entries or add new ones, continuing the existing numbering, to reflect the shipped reality.
- **Acceptance Scenarios**: Amend or add Given/When/Then scenarios under the affected user story.
- **Edge Cases**: Add edge cases discovered during implementation.
- **Success Criteria**: Amend `SC-XXX` entries when a measurable outcome changed.
- **Revision Note**: Add the note under a `## Revisions` heading at the end of the file, creating that heading if it does not exist:
  ```markdown
  ## Revisions

  ### Revision: Implementation Sync [YYYY-MM-DD] [Sync: SYNC_SLUG]
  - Reason: [Summary of drift reconciled]
  - Approved: [drift items approved in Step 2]
  - Touched: [IDs or headings of the entries amended]
  ```
  If a revision note with the same `[Sync: SYNC_SLUG]` already exists, update that note (date, reason, approved items, touched entries) instead of adding another.

### 4.2 Update Plan (`plan.md`)
Amend only the sections an approved item reaches, using the section names of the Spec Kit plan template. Do not add a section that the template does not have:
- **Technical Context**: Amend the dependencies, storage, testing tools, or constraints that the drift changed.
- **Project Structure**: Add the files and directories that the shipped code added, such as a route, a component or a test file, under the existing source tree.
- **Contracts and data model**: When the plan points to `contracts/` or `data-model.md`, amend the API schemas, headers, payloads, or entities there, and keep the plan's pointer to them.
- **Revision Note**: Add a revision note (same format as spec.md) under the `## Revisions` heading of `plan.md` if plan sections were modified.

### 4.3 Update Tasks (`tasks.md`)
This is the most critical step. Create remediation tasks to close the drift.

If `tasks.md` does not exist and at least one task will be written, create it with a `## Phase 1: Remediation — Gap Report` heading first. Never create it for a run that writes no task.

**Task Formatting**:
`- [ ] T{NNN} [P] [US<N>] [Sync: SYNC_SLUG] {action verb} {what} in {exact/file/path.ext}`

Where `[P]` keeps its core spec-kit meaning — the task can run in parallel (different files, no dependencies on other remediation tasks). Omit it whenever ordering matters; never use it as a priority or urgency marker. `[US<N>]` is the optional user-story tag (same convention as core spec-kit and the `taskstoissues-jira` fan-out) — include it only when the remediation maps to an existing user story, otherwise omit it. The `[Sync: SYNC_SLUG]` tag is always included, so a re-run can find the tasks it wrote; place it among the leading bracket tags (as shown), keeping the file path last.

**Rules for Tasks**:
1. **Increment IDs**: Find the highest task ID in `tasks.md`, where a task ID is `T` followed by one or more digits (`T045`, `T1000`). Start new tasks from `max + 1`, written with the same number of digits as the existing IDs (at least three). If `tasks.md` has no existing task ID (e.g. it was just created above), start at `T001`. Never reuse or renumber.
2. **Phase Placement**: Place new tasks under the relevant existing `## Phase <N>: <title>` block (e.g., `## Phase 3: User Story 1 - Settings Dashboard`). If no phase fits, append a new `## Phase <max+1>: Remediation — Gap Report` block at the end, where `<max>` is the highest existing phase number. Never introduce non-`## Phase` headings for tasks — downstream fan-out only processes `## Phase <N>:` blocks, so anything else is skipped.
3. **Exact Paths**: Every task MUST include an exact file path where the change is needed. Take it from the gap report, the plan's Project Structure, or the files that exist in the repository. When none of them gives the path, do not invent one: ask for it in Step 2, or, when Step 2 is over, write the task with the directory that the plan names and list the missing path under Outstanding Decisions.
4. **Mandatory Integration Test**: If an approved item is a **Wiring & Navigation** gap, you MUST add a task for an Integration Test to verify it. When the scope flags exclude `tasks.md`, write no task: name the missing integration test under Outstanding Decisions in the Sync Impact Report instead.
5. **Re-runs**: For each approved item, look for a task that already carries `[Sync: SYNC_SLUG]` and covers it. An open task (`- [ ]`) is updated in place and keeps its ID. A completed task (`- [x]`) is left unchanged and reported. Only items without such a task get new IDs.

---

## Step 5: Sync Impact Report

Output the final report:

```markdown
# Sync Impact Report

Feature reconciled: [the feature directory given as the first argument]
Feature active before the run: [the feature directory that `.specify/feature.json` or the prerequisite script reported, or "same"]

## Changed Files
| File (absolute path) | Change Summary |
|----------------------|----------------|
| `/absolute/path/to/spec.md` | Amended FR-004, added Acceptance Scenario |
| `/absolute/path/to/plan.md` | Updated Routing/Contracts |
| `/absolute/path/to/tasks.md` | Added [N] remediation tasks |

## New Remediation Tasks
[List the new tasks exactly as written in `tasks.md`, in the Step 4.3 line format, e.g.]
- [ ] T045 [P] [Sync: settings-sidebar-route] Add sidebar link in src/components/Sidebar.tsx
- [ ] T046 [Sync: settings-sidebar-route] Update router in src/router/index.ts
- [ ] T047 [Sync: settings-sidebar-route] Integration test: navigate to Settings in tests/integration/navigation.test.ts
[T046 and T047 omit `[P]` — the router change and its integration test depend on the wiring above them.]

## Outstanding Decisions
[List any withheld (not approved) drift items and any `NEEDS CLARIFICATION` items, or "None"]

## Next Step
[Recommend based on what changed:]
- If remediation tasks were added → `/speckit-implement` to execute them
- If remediation tasks were added and `dev/jira.yml` exists → the remediation tasks have no Jira issue yet. Do **not** re-run `/speckit-taskstoissues`: it is not idempotent and has no phase-scoped mode, so a re-run duplicates the existing phase issues. Update Jira manually: create an issue for a new remediation phase, or add the tasks to the issue of the existing phase that received them.
- If plan was significantly updated → `/speckit-plan` to review architecture
- If only spec was updated → Review changes and proceed with implementation
```

---

## Done Criteria
For every run:
- Gap report parsed and categorized.
- Drift items approved by the team in Step 2; items not approved are withheld and reported.
- Remediation items checked against constitution / `dev/guidelines/` / `dev/adr/` MUSTs, with any CRITICAL conflict resolved before edits.
- Sync Impact Report printed.

For each artifact the scope flags select (all three when no flag is given):
- `spec.md` and `plan.md` surgically updated where an approved item reaches them.
- `tasks.md` updated with incremented `T###` IDs and exact file paths, and an integration test task for each approved wiring gap.
- Revision note added to `spec.md` and `plan.md` when they were edited. In `tasks.md`, the `[Sync: SYNC_SLUG]` tag of each task is the record of the run.