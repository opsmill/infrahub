# Git Workflow

> Part of: `dev/guidelines/` | Related: `docs/docs/development/git-best-practices.mdx`

Git workflow and commit conventions for the project.

## Branch Strategy

- **Main branches:** `stable` (production), `develop` (development), `release-*` (releases)
- **Feature branches:** Create from `develop`, merge back via PR
- **Bug fixes, performance and test-reliability improvements:** target the oldest maintained branch
  that should ship the change — `stable` when the affected code is released and the change can ship
  in a patch release, `develop` when the code only exists there or the change can wait for the next
  minor. A fix that changes observable behavior (which branch an event fires on, a value that is no
  longer accepted) defaults to `develop` with a changelog fragment — shipping it in a patch release
  is a deliberate call for an urgent fix, not the default
- **Neo4j and Prefect upgrades:** target `develop`, also for a patch version of either. The
  `upgrading-infrastructure-dependencies` skill covers the whole upgrade
- **Repo-tooling/lint/CI-config changes:** target `develop` if the diff also edits runtime source —
  converting call sites, changing behavior a new lint rule now gates — since what the code emits at
  runtime changed regardless of how enabling it was triggered. Target `stable` when the diff has no
  runtime source changes (pure config, docs, CI, test-only).
- **Internal docs and specs follow what they describe.** The docs half of the rule above holds only
  when the content is true on both branches; it then reaches `develop` through the stable→develop
  merge. A doc describing behavior that exists only on `develop`, an edit to files only `develop`
  carries, or a spec set for work building on `develop` targets `develop` — on `stable` it would
  describe a system that branch does not have.
- **Wide mechanical churn** (a reformat, a rename sweep): the category rules above yield to conflict
  cost — land it on the branch where the touched files diverge least from the other main branch, and
  say so in the PR description, or every forward merge pays for the churn again
- **Verify the base before cutting:** check that the code the ticket references actually exists on
  the chosen base (`git ls-tree <base> -- <path>`); follow-up tickets often reference modules that
  are only on `develop`
- **Branch naming:** `<initials>-<short-description>` (e.g., `jd-add-breadcrumbs`)

### Stacked PRs

A PR that targets another feature branch rather than `develop` does not see what `develop` has
fixed since the two diverged. GitHub runs CI on the **merge ref** — the head merged into its own
target — so the lower PR silently picks up `develop`'s fixes while the stacked one does not. Two
PRs holding identical code can therefore disagree about whether CI passes, which reads like a
flake and is not one.

Before recording a failure on a stacked PR as inherited or pre-existing, check whether the
ultimate base already fixes it:

```bash
git log HEAD..origin/develop --oneline -- <failing file>   # fixes the stack's head never saw
git diff HEAD origin/develop -- <failing file>
```

A fix that exists on `develop` is cherry-picked onto the stack, not documented as a known
failure.

### CI Failures the Pull Request May Not Have Caused

When CI fails in a file or configuration the pull request does not touch, the failure can come from
the base branch. Before you report it as inherited, or push a fix for it:

- **Fetch and count again.** The base can receive the fix while you wait, so a count from earlier in
  the session proves nothing: `git fetch origin && git rev-list --count HEAD..origin/<base-branch>`.
  The same applies when a reviewer says the branch needs a rebase: count again before you disagree
- **Reproduce the failure on the current tip of the base**, not on the commit the branch started from.
  When the tip does not fail, update the branch from its base
- **Name the run that proves it.** Find a `CI` run on the base branch in which the same job failed the
  same way, and give its ID. List the failed runs with
  `gh run list --branch <base-branch> --workflow ci.yml --status failure --json databaseId,headSha,createdAt`,
  and the failed jobs of one run with
  `gh run view <run-id> --json jobs --jq '.jobs[] | select(.conclusion=="failure") | .name'`
- **Run the failed job again on the same commit before you push a fix**, to find out whether it fails
  every time: `gh run rerun <run-id> --failed`. A push cancels the run in progress

## Versioning

`infrahub-server` and `infrahub-testcontainers` derive their version from the `infrahub-v*` git tags
at build time (hatch-vcs). There is no `version` field in `pyproject.toml`, and releases do not bump
one. Implications for local work:

- **Fetch tags on a fresh clone** (`git fetch --tags`), or a build resolves a development fallback
  version instead of the real one (the build still succeeds — it never fails on a missing tag).
- **Editable installs pin the version at `uv sync` time.** After moving to a different commit or
  fetching new tags, re-run `uv sync` to refresh the version reported at runtime.
- **Maintenance-branch hygiene:** never merge a newer main-line `infrahub-v*` tag into an older
  `release-x.y` branch — the resolver would then pick up the wrong version line. Cherry-pick patches
  onto the release branch instead of merging `stable`/`develop` into it.

## Submodules

Infrahub includes `python_sdk` as a Git submodule. Always handle submodules correctly.

### Essential Commands

```bash
# Clone with submodules (required for new clones)
git clone --recursive git@github.com:opsmill/infrahub.git

# Pull with submodules (always use this)
git pull --recurse-submodules

# Sync submodules to recorded commits (after pull or checkout)
git submodule update --init --recursive

# Reset submodule to match main repo (if showing modified)
git submodule update --recursive
```

### Update Submodule to New Version

```bash
cd python_sdk
git fetch --tags origin
git checkout v1.10.0      # or desired version/commit
cd ..
git add python_sdk
git commit -m "chore: update python_sdk to v1.10.0"
```

### Resolve Submodule Conflicts

When `git status` shows `both modified: python_sdk`:

```bash
cd python_sdk
git checkout <desired-commit-hash>  # choose which version to keep
cd ..
git add python_sdk
git commit -m "resolve submodule conflict in python_sdk"
```

## Commit Messages

Follow conventional commits format:

```text
<type>: <short description> [<issue reference>]
```

**Types:**

- `feat` - new feature or enhancement
- `fix` - bug fix
- `docs` - documentation changes
- `refactor` - code refactoring without behavior changes
- `test` - adding or updating tests
- `chore` - maintenance tasks, dependencies, tooling

**Issue references:**

- GitHub issue: `#1234`
- Jira ticket: `IFC-1234`

**Examples:**

```text
feat: add breadcrumb navigation for hierarchical schemas [#7549]
fix: resolve sidebar collapse issue [IFC-2847]
```

## Changelog

Add changelog fragments to `changelog/` with the `opsmill-product-creating-changelog-entries` skill, following
[Changelog Fragments](changelog.md).

## Pull Requests

Write the title and description as [Pull Request Descriptions](pull-requests.md) describes.

**Scope to match the change.** A trivial, code-only fix with no behavior change ships as just the
code diff — no spec-kit design record (`dev/specs/<feature>/`, see
[Repository Organization](repository-organization.md)), no changelog fragment (see
[Changelog Fragments](changelog.md)). Trim both before opening the PR if the workflow that produced
the change generated them by default.

**A lint- or rule-suppression PR ships the suppression only.** If resolving a lint violation
(e.g. adding a justified `# noqa`) surfaces a pre-existing behavioral bug in the code you're
annotating, don't fix the bug in the same PR — keep the diff limited to the annotation and file
the bug separately. The justification comment may record what you found (see
[Exception Handling](backend/exceptions.md)), but the fix belongs in its own PR.

## Skipping CI on Draft Pull Requests

CI runs on draft pull requests by default. Contributors with write access who prefer to iterate on
drafts without triggering CI can add their GitHub login to the `DRAFT_CI_SKIP_USERS` repository
Actions variable (comma-separated logins, no spaces):

```bash
gh variable set DRAFT_CI_SKIP_USERS --repo opsmill/infrahub --body "DharmaBytesX,saltas888"
```

- **Effect:** on draft pull requests authored by a listed user, the `CI` workflow skips all its
  jobs (no runner starts and trace export skips). Matching is case-insensitive. Users not listed,
  or when the variable is unset, keep CI enabled on drafts.
- **A skipped `CI` run is not a pass:** no test ran on that commit. Report it as not run.
- **Getting CI back:** mark the pull request as ready for review. The `CI` workflow triggers on
  `ready_for_review` and runs directly with its normal check names, replacing the skipped draft
  checks without needing a new commit.
- **Ready pull requests and forks:** `DRAFT_CI_SKIP_USERS` has no effect on ready pull requests,
  and repository variables are not exposed to pull requests from public forks (so CI runs there).
- **Scope:** lightweight GitHub-hosted workflows (Trivy, Chromatic, keyword scan, labeler) still
  run on drafts.

## Stacked Pull Requests

When a change ships as a
[stack of pull requests](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/optimizing-ci-for-stacked-pull-requests),
CI runs the GitHub-hosted checks (lint, unit tests, generated-file validation) on every pull
request of the stack, but the huge-runner jobs (component, integration, functional, docker and
e2e tests, version upgrade, benchmarks) only on the top pull request. The top contains every
commit of the stack, so one run there covers all levels.

- **Mechanism:** the `huge-runner-gate` job in `.github/workflows/ci.yml`, which every
  huge-runner job depends on, is skipped when the pull request is in a stack and not its top.
  Skipped jobs count as passing for required status checks.
- **Adding a level:** pushing a new pull request on top of a stack turns the previous top into an
  intermediate pull request; its next CI run skips the huge-runner jobs.
- **Override:** to run the huge-runner jobs on an intermediate pull request, add the
  `ci/run-huge-runners` label, then push a commit: adding the label does not start a run, and
  re-running an existing run does not see it.
- **Scope:** only pull requests GitHub created as a stack carry stack metadata; a pull request
  that merely targets another feature branch runs the huge-runner jobs.

## Critical Rules

- Never force push to `stable` or `develop`
- Never merge a newer main-line `infrahub-v*` tag into an older `release-x.y` branch (cherry-pick patches instead)
- Always run formatters before committing (`uv run invoke format`, `pnpm biome:fix`)
- Include issue references in commit messages when applicable

## See Also

- [Changelog Fragments](changelog.md) - When a change gets a fragment, and what it says
- `docs/docs/development/git-best-practices.mdx` - Comprehensive Git guide (submodules, troubleshooting, advanced workflows)
