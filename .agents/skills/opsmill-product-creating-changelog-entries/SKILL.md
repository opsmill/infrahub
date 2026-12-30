---
name: opsmill-product-creating-changelog-entries
description: >-
  Records a change as a towncrier news fragment, in projects that use towncrier.
  TRIGGER when: a fix or feature in a towncrier project is about to be committed or opened as a
  PR and needs a changelog entry, or the user asks to "add a changelog entry", "create a
  news/towncrier fragment", or a PR checklist or CI flags a missing entry.
  DO NOT TRIGGER when: the project has no towncrier config — this skill does nothing there;
  assembling or releasing the changelog itself (`towncrier build`) and cutting the release tag →
  opsmill-product-cutting-releases; turning a changelog into
  release notes → opsmill-product-writing-release-notes; porting a fix that already carries a
  fragment on the source branch → opsmill-product-backporting-fixes; the change is purely internal
  with no user or maintenance impact.
compatibility: Requires the project to configure towncrier (`[tool.towncrier]`). The CLI itself need not be installed — `uvx towncrier` covers that case.
metadata:
  version: 0.1.1
  author: OpsMill
---

# Creating Changelog Entries

## Overview

One change, one fragment, written for the user: say **what changed, not how it was
implemented**.

## Step 1 — Confirm towncrier is configured

Look for a `[tool.towncrier]` section (usually `pyproject.toml`, sometimes `towncrier.toml`).

**No config → this skill does nothing.** Say the project doesn't use towncrier and stop. Do not
hand-write a fragment, do not start a `CHANGELOG.md`, do not set towncrier up.

With a config, check for the project's own changelog guide — `dev/guidelines/changelog.md`, a
changelog section in `CONTRIBUTING.md`/`AGENTS.md`, or a docs page the repo points to. It wins
wherever it differs from the defaults below.

## Step 2 — Create the fragment

Always use `towncrier create`; never hand-write the file. The command reads the config, so it
names and places the fragment correctly from anywhere in the repo.

```bash
uv run towncrier create -c "Fixed sidebar collapse on nested schema nodes" 1234.fixed.md
```

Runner order: try `uv run towncrier` first — it uses the version the project pinned. If towncrier
is configured but not installed in the project's environment, `uvx towncrier create …` is fine;
it still reads `[tool.towncrier]` from the repo. Fall back to `poetry run towncrier` or a bare
`towncrier` only where uv isn't available.

- **`1234`** — the issue ID. With no issue, use the `+` orphan form and a slug:
  `+pnpm-workspaces.housekeeping.md`.
- **type** — whatever `[tool.towncrier]` configures. That config is authoritative: towncrier's
  own stock types are `feature` / `bugfix` / `doc` / `removal` / `misc`, while projects that
  follow Keep a Changelog configure the set below instead. Read the config before picking.

| Type | Use for |
|------|---------|
| `added` | New features |
| `changed` | Changes in existing functionality |
| `deprecated` | Soon-to-be-removed features |
| `removed` | Now-removed features |
| `fixed` | Bug fixes |
| `security` | Security vulnerabilities |
| `housekeeping` | Internal maintenance and tooling (build, CI, dev scripts) |

Classification is project-specific where the sets overlap — dependency bumps land under
`changed` in some projects and `housekeeping` in others. Read the project's guide.

**Location.** Fragments belong in the directory towncrier is configured to use, which
`towncrier create` resolves for you. In a monorepo they do **not** go in a sub-package
directory (`backend/changelog/`); a fragment sitting there was hand-written in the wrong place
and must move to the configured directory.
The one exception is a nested package with its *own* towncrier config (e.g. a bundled SDK) —
its fragments stay in its own configured directory.

## Step 3 — Write the message

One sentence, past tense, from the user's perspective, no jargon and no implementation detail.

> "Refactored the auth-token cache layer" → **"Fixed users being unexpectedly logged out after changing their password."**

Then stage the new file by name and let the calling workflow commit it.

## Common mistakes

- **Hand-writing a fragment** instead of running `towncrier create` — wrong name or wrong
  directory follows.
- **Placing a fragment in a sub-package directory** because a stray one is already there.
- **Describing the implementation** rather than what the user observes.
- **Guessing how long the old behavior existed.** Before describing the old behavior, find the
  release where it started. When an earlier release behaved correctly, the change repairs a
  regression: use the bug-fix type (`fixed` in the set above, `bugfix` in towncrier's stock set),
  not `changed` (`feature` or `misc` in the stock set), and name the release that introduced it.
- **Multiple sentences, or imperative tense** ("Invalidate the cached token") — one past-tense
  sentence.
- **Acting in a repo with no towncrier config** — writing a fragment by hand, or standing up a
  changelog mechanism the project never chose.

## See also

- [Towncrier documentation](https://towncrier.readthedocs.io/) — fragment types, config, CLI.
- [Keep a Changelog](https://keepachangelog.com/) — the change-type vocabulary above.
