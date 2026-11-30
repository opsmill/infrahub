---
name: speckit-git-feature
description: Validate Jira/JPD ticket reference and create a feature branch
compatibility: Requires spec-kit project structure with .specify/ directory
metadata:
  author: github-spec-kit
  source: jira-branch:commands/speckit.git.feature.md
  version: 1.5.1
user-invocable: true
disable-model-invocation: false
---

# Create Feature Branch

Create and switch to a new git feature branch for the given specification, enforcing a Jira or JPD ticket reference as the branch name suffix.

## User Input

```text
$ARGUMENTS
```

## Prerequisites

- Verify Git is available by running `git rev-parse --is-inside-work-tree 2>/dev/null`
- If Git is not available, warn the user with `[specify] Warning: Git repository not detected; skipped branch creation`, and do not run the git command of Step 3. Still resolve the ticket ID, generate the short name and construct the branch name, then report the Output, so that callers can reference `BRANCH_NAME` and `FEATURE_NUM`

## Step 1: Resolve Ticket Reference

Parse `$ARGUMENTS` for a ticket ID matching either of these formats:

- JPD format: `infp-[0-9]+` (e.g., `infp-460`)
- Jira epic format: `ifc-[0-9]+` (e.g., `ifc-2140`)

If no ticket ID is found in the arguments, prompt the user:

> "Please provide a Jira or JPD reference for this feature (e.g., `infp-460` for a JPD item or `ifc-2140` for a Jira epic):"

Do not proceed until a valid ticket ID is provided. Never invent or skip it.

## Step 2: Generate Short Name

Generate a concise short name (2-4 words) from the feature description:

- Use action-noun format when possible (e.g., `user-auth`, `fix-payment-timeout`)
- Preserve technical terms and acronyms (OAuth2, API, JWT, etc.)
- Examples:
  - "Add user authentication" → `user-auth`
  - "Implement OAuth2 integration for the API" → `oauth2-api-integration`
  - "Fix payment processing timeout bug" → `fix-payment-timeout`

## Step 3: Create Branch

Construct the branch name as `<short-name>-<ticket-id>` (e.g., `user-auth-infp-460`): the ticket ID is the suffix, and the name must be 244 bytes or fewer.

Create the branch and switch to it with one plain git command, written out, without an environment variable before it, so that permission rules can match it:

```bash
git checkout -b "<short-name>-<ticket-id>"
```

If the branch already exists, do not switch to it and do not create another one: stop and tell the user.

The git extension's branch script is not used. With `--short-name` and `--timestamp`, it builds names that start with a number or a timestamp (`<number>-<short-name>`), not `<short-name>-<ticket-id>`. It takes an exact branch name only through the `GIT_BRANCH_NAME` environment variable, and a variable set before the command keeps permission rules from matching it.

## Output

Report, as JSON:

- `BRANCH_NAME`: the branch name (e.g., `user-auth-infp-460`)
- `FEATURE_NUM`: the ticket ID resolved in Step 1 (e.g., `infp-460`)