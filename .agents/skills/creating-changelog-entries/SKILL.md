---
name: creating-changelog-entries
description: Use when you've fixed a bug, added a feature, or made any user-facing change in a project that uses Towncrier and need to record it for the changelog — before committing or opening a PR, or whenever asked to add a changelog entry, towncrier fragment, or news fragment.
compatibility: Requires the project to use Towncrier for changelog management — a configured Towncrier setup (e.g. `[tool.towncrier]` in pyproject.toml) and the `towncrier` CLI available, typically via a Python runner such as uv or poetry.
---

# Creating Changelog Entries

## Overview

[Towncrier](https://towncrier.readthedocs.io/) assembles the changelog from per-change "fragment" files — one small file per change, collected and rendered at release time. This skill applies to any project that uses Towncrier. Every issue fix or new feature should ship with a fragment, written short and user-facing: describe *what* changed, not how it was implemented.

**Core rule:** always create fragments with `towncrier create`, never hand-write them. The command derives the location and naming from the Towncrier config and places the fragment correctly from anywhere in the repo.

## When to Use

- You fixed a bug or added a feature and are about to commit or open a PR.
- You're asked to "add a changelog entry", "create a news fragment", or "run towncrier".
- A PR checklist or CI flags a missing changelog entry.
- A change makes the product refuse an input that released versions accept, also when the refusal is a side effect of a feature: add a `changed` fragment that names the refused input and what the user does instead.

When NOT to use: the project doesn't use Towncrier; pure internal refactors with no user-facing or maintenance impact; and changes the team has explicitly decided don't warrant an entry. (The boundary for internal maintenance is below — don't add a `housekeeping` fragment by default.)

**Exception — unreleased features need no fragment.** A fix or follow-up to a feature that has not
shipped in any release is not user-observable: the feature's own `added` fragment already covers
everything a user will ever see, and a `fixed` entry for something never released is noise.

**Exception — a stacked PR series carries one fragment, on the top PR.** Intermediate PRs in a stack
skip the fragment: per-PR fragments collide on the same issue-number stem and describe a surface the
later PRs change again. State the deliberate skip in the intermediate PR's checklist instead of
leaving the box silently unticked.

**`housekeeping` is not a catch-all.** It covers internal work a user could still notice — a
build, tooling, or CI change. A change with no user-facing effect at all (an internal
type annotation, a behavior-preserving refactor, a lint or type-checker config cleanup that touches
no source code, cleanup of internal docs or spec scaffolding) gets no fragment. When it's unclear
whether a change is user-facing, ask instead of adding one by default.

## Quick Reference

```bash
uv run towncrier create -c "content of changelog entry" ${ISSUE}.${TYPE}.md
```

These commands use `uv run`, which runs the project's pinned Towncrier and is the convention across these Python projects. If your project doesn't use uv, drop the prefix (`towncrier create ...`) or use its runner (e.g. `poetry run towncrier ...`).

- **ISSUE** — issue ID, or `+` when no issue exists (e.g. `+pnpm-workspaces`). With an issue, the stem is the bare number and nothing else: Towncrier renders the whole stem through `issue_format`, so `1234-short-slug.fixed.md` links to issue `1234-short-slug` — a 404. Only orphan (`+`) fragments take a descriptive slug. Verify with `towncrier build --draft` when unsure.
- **TYPE** — one of the change types below.

| Type | Use For |
|------|---------|
| `added` | New features |
| `changed` | Changes in existing functionality |
| `deprecated` | Soon-to-be removed features |
| `removed` | Now removed features |
| `fixed` | Bug fixes |
| `security` | Security vulnerabilities |
| `housekeeping` | Internal maintenance and tooling (build, CI, dev scripts) |

The available types come from the project's Towncrier config (`[tool.towncrier]`); the set above is the common default. How a project classifies some changes is project-specific — dependency-version bumps in particular land under `changed` in some projects and `housekeeping` in others, so follow the project's changelog guide rather than assuming.

## Fragment Location

Fragments live in the directory Towncrier is configured to use (its `directory` setting — commonly the repo-root `changelog/` or `newsfragments/`). `towncrier create` puts them there automatically — don't move them or hand-place them.

In a monorepo, they do **not** belong in a sub-package directory such as `backend/changelog/` or `frontend/changelog/`. A fragment found there was hand-written in the wrong place and must move to the configured directory.

Exception: a nested package with its *own* Towncrier config (e.g. a submodule like Infrahub's `python_sdk`) keeps its own fragments in that package's configured directory — those stay put and must not be moved to the root.

## Writing Good Messages

- Write from the user's perspective.
- Focus on what changed, not how.
- Use past tense ("Fixed", "Added", "Removed").
- Keep it concise — one sentence, plus the credit sentence below when it applies.
- Avoid technical jargon.

## Crediting External Contributors

End the fragment with a credit sentence for every external contributor who wrote part of the
change, including when a maintainer took over their pull request and finished it in a new one.
The release notes are where contributors get public credit for their work.

Before writing the fragment, list the people who wrote part of the change:

- The author of the current PR.
- The author of any PR whose work the current one keeps, as its description states it ("Supersedes
  #N", "takes over #N", "keeps the commit from #N"). Follow the same links from that PR in turn. A
  PR that the description only mentions, or that merged on its own, is not one of them.
- The authors of the commits of these PRs, and the people in their `Co-authored-by` trailers.
  `gh api repos/<owner>/<repo>/pulls/<PR>/commits --paginate` returns each commit with its author
  login (`null` when the email has no GitHub account), its message and its parents. It stops at 250
  commits: when `gh api repos/<owner>/<repo>/pulls/<PR> --jq .commits` reports more, fetch the PR
  with `git fetch origin pull/<PR>/head`, list its commits with `git log <base>..FETCH_HEAD`, and
  read each author's login with `gh api repos/<owner>/<repo>/commits/<sha> --jq .author.login`.

Leave out:

- Bots: a login ending in `[bot]`, or shown as `app/<name>` by `gh pr view`.
- AI assistants: a `Co-authored-by` trailer with a `noreply@anthropic.com` address.
- Authors of merge commits, which bring in the base branch rather than part of the change.
- A commit author with no GitHub account, unless the PR description names that person.

Then check each remaining login against the organization that owns the repository:

```bash
gh api -i orgs/<org>/members/<login> 2>/dev/null | head -1
```

`204` means a member and `404` means external. Any other status, or no output, is an API error
such as expired credentials or a rate limit: stop and ask instead of counting the login as external.

Run the check on your own login first. When it does not report `204`, your token cannot see the
private members of the organization and every login reports `404`: ask who is external instead.
Do not use the `author_association` of a pull request: GitHub reports `CONTRIBUTOR` for an
organization member whose membership is private, depending on who asks.

Credit the contributor's own PR, not the takeover PR, so the link points to their work:

```text
✅ Fixed CSV previews splitting a quoted cell that contains a line break into several rows. Contributed by @<login> in [#<N>](https://github.com/<owner>/<repo>/pull/<N>).
✅ Added ... Contributed by @<login-1> in [#<N1>](https://github.com/<owner>/<repo>/pull/<N1>) and @<login-2> in [#<N2>](https://github.com/<owner>/<repo>/pull/<N2>).
❌ Fixed CSV previews splitting a quoted cell that contains a line break into several rows.   (PR that supersedes an external PR, no credit)
```

When the PR description or the commits leave it unclear whether an external contributor wrote part
of the change, ask instead of leaving the credit out.

## Examples

```bash
# Bug fix for issue #1234
uv run towncrier create -c "Fixed sidebar collapse issue" 1234.fixed.md

# New feature for issue #7549
uv run towncrier create -c "Added breadcrumb navigation for hierarchical schemas" 7549.added.md

# Housekeeping without an issue
uv run towncrier create -c "Migrated the frontend build to pnpm workspaces" +pnpm-workspaces.housekeeping.md
```

## Common Mistakes

- **Getting the filename shape wrong.** It is `<issue-or-+slug>.<type>.md`; the type segment is
  required, and a file without one is not picked up. Everything before it is either a GitHub issue
  number or a `+`-prefixed slug, because `issue_format` turns a bare name straight into a GitHub
  issue URL: `IFC-2747.fixed.md` ships a link to an issue that does not exist. The `+` marks the
  entry as an orphan and suppresses the link, so `+ifc-2546-lorem-ipsum.changed.md` is valid — but
  the ticket ID never appears in the output, so spend the slug on a description instead. Use a bare
  issue number only when the release note should link that GitHub issue; a change merely related to
  an issue — a follow-up, a separate fix found along the way — takes an orphan `+slug`, and the slug
  carries no metadata, so there is nothing to "fix" in an orphan name that lacks an issue ID.
- **Hand-writing the fragment file.** Use `towncrier create` so the name and location are correct.
- **Placing it in a sub-package directory** (e.g. `backend/changelog/`) instead of the configured fragments directory.
- **Describing the implementation.** "Refactored the auth-token cache layer" → instead say what the user sees: "Fixed users being unexpectedly logged out".
- **Overstating the scope of the change.** Claim only the condition under which the code actually
  applies the new behavior — read the code path, not the PR title. "Fixed a slow update of a Profile with many
  objects" promises a speedup for every such update; if the fix engages only when the update omits the
  relationship fields, say so. The same goes for guarantees ("never serves", "also deletes"): qualify
  or drop any claim the code does not enforce.
- **Guessing how long the old behavior existed.** Before describing the old behavior, find the
  release where it started. When an earlier release behaved correctly, the change repairs a
  regression: use `fixed` and name the release that introduced it, not `changed`.
- **Calling a populated instance a "node".** A fragment follows *Infrahub Terminology* in `docs/AGENTS.md`.
- **Wrong tense or multiple sentences.** One past-tense sentence, plus the contributor credit when
  one applies. For a changed default, name the setting, the old value and the new value. The reason,
  the deployments that keep the old value and the steps to take go in the documentation or
  the pull request description:

  ```text
  ✅ Changed the default of `<SETTING>` from `<old path>` to `<new path>`.
  ❌ Changed the default of `<SETTING>` from `<old path>` to `<new path>`, the file in which the image
     already sets ..., so a task worker no longer fails .... Deployments that set the variable keep ....
  ```
- **Dropping the credit of a taken-over contribution.** A PR that finishes an external
  contributor's PR still credits that contributor; see
  [Crediting External Contributors](#crediting-external-contributors).
- **Duplicating an existing fragment.** On a feature branch spanning multiple PRs, list the fragments directory first — numbered (`NNNN.type.md`) and `+`-prefixed fragments all render into the changelog. If a fragment already describes the same user-visible change, extend or reconcile it instead of adding an overlapping one.

## See Also

- [Towncrier documentation](https://towncrier.readthedocs.io/) — fragment types, configuration, and CLI options.
- [Keep a Changelog](https://keepachangelog.com/) — changelog best practices.
- Your project's contributing or changelog guide for project-specific conventions (in Infrahub: `docs/docs/development/changelog.mdx`).
