# Contributing

We develop Infrahub for customers and with the community. We are open to pull requests. You can also discuss your intentions via [![Discord](https://img.shields.io/badge/Discord-7289DA?logo=discord&logoColor=white)](https://discord.gg/opsmill)

## Contribute to Infrahub

Please see our [Development Docs](https://docs.infrahub.app/development/) for a guide to getting started developing for Infrahub.

We maintain a [list of issues that are appropriate to newcomers](https://github.com/opsmill/infrahub/issues?q=is:open+is:issue+label:type/newcomers) to the Infrahub development community. This is a great place to get started!

## Code review

Cubic reviews pull requests automatically with the rules in [`REVIEW.md`](./REVIEW.md), through the custom review agent that [`cubic.yaml`](./cubic.yaml) declares. The `reviewing-pull-requests` skill applies the same file when an agent reviews a pull request. `REVIEW.md` is the only place for review rules.

## Bug pipeline slash commands

Infrahub uses OpsMill's AI-assisted bug-fixing pipeline, built on [GitHub Agentic Workflows](https://github.github.com/gh-aw/) and maintained in OpsMill's `opsmill-cicd-workflows` repository. The four agents under `.github/workflows/bug-agent-*.md` are installed copies of that catalog (`gh aw add`), refreshed by `gh aw update`; the relay `.github/workflows/bug-pipeline-relay.yml` reads the slash commands, and `.github/bug-pipeline/profile.yml` holds this repo's test commands and authoritative CI checks. Contributors and maintainers drive it from GitHub by posting slash commands on issues and pull requests. Each command triggers one agent; agents pass state to each other through markers (`AGENT_ANALYSIS_COMPLETE`, `AGENT_TEST_COMPLETE`, `AGENT_FIX_COMPLETE`, `AGENT_REVIEW_VERDICT: …`) embedded in issue comments and PR bodies. The reviewer has no slash command: the `bug-pipeline-review` job of `ci.yml` dispatches it.

Pipeline flow:

```text
issue: /bug-analyze ──► analyst posts root cause (AGENT_ANALYSIS_COMPLETE)
issue: /bug-tdd     ──► test-writer opens draft PR (AGENT_TEST_COMPLETE)
CI concludes        ──► reviewer runs → TEST_APPROVED | TEST_CHANGES_REQUESTED
PR:    /bug-fix     ──► fixer pushes fix (AGENT_FIX_COMPLETE)
CI concludes        ──► reviewer runs → FIX_APPROVED | FIX_CHANGES_REQUESTED
```

The pipeline uses a single PR throughout: `/bug-tdd` opens it, `/bug-fix` adds the fix to the same branch. To revise a rejected step, re-run the same command on that PR — `/bug-tdd` after `TEST_CHANGES_REQUESTED`, `/bug-fix` after `FIX_CHANGES_REQUESTED`.

### The approval label

Every bug issue and pipeline PR must carry the `state/ai-pipeline-ready` label before the relay dispatches a command. For issues from outside contributors, an OpsMill maintainer applies it after reviewing the report; once labeled, a maintainer can post `/bug-analyze`. The label must stay on for the duration of the pipeline; the pipeline PR is created with it. The relay accepts commands from owners, members and collaborators only.

### `/bug-analyze`

- **Where to invoke:** comment on the bug **issue**.
- **What it does:** reads the issue, explores the codebase, posts a root-cause analysis and fix strategy as a comment on the issue, ending with `AGENT_ANALYSIS_COMPLETE`. Does not write code or open a PR.
- **Preconditions:** none beyond a bug issue with enough detail to investigate. If the issue is unclear, the agent labels it `state/need-more-info` and stops without the completion marker.
- **Owning workflow:** [`.github/workflows/bug-agent-analyst.md`](./.github/workflows/bug-agent-analyst.md), installed from `workflows/bug-agent-analyst.md` of `opsmill-cicd-workflows`

### `/bug-tdd`

- **Where to invoke:**
  - On the bug **issue** (initial test mode) — opens a draft PR with a failing test.
  - On the resulting test **PR** (revision mode) — reworks the test based on reviewer feedback.
- **What it does:** writes a single failing test that reproduces the bug, verifies it fails for the right reason, opens (or updates) a draft PR against `stable` from a branch named `ai-bug-pipeline-<issue_number>-<slug>`, and stamps `AGENT_TEST_COMPLETE` in the PR body. The reviewer runs only on a PR that `opsmill-bug-pipeline[bot]` opened from a branch with this prefix — do not rename the branch. Production code is never modified.
- **Preconditions:**
  - Initial mode: a comment from the bug pipeline bot on the issue containing `AGENT_ANALYSIS_COMPLETE`.
  - The bug is reproducible with a backend pytest test or a frontend vitest test. The pipeline does not write Playwright E2E tests (the worker sandbox cannot build the Infrahub image they need).
  - Revision mode: PR body contains `AGENT_TEST_COMPLETE`, does **not** contain `AGENT_FIX_COMPLETE`, and a prior reviewer comment with `AGENT_REVIEW_VERDICT: TEST_CHANGES_REQUESTED` exists.
- **Owning workflow:** [`.github/workflows/bug-agent-test.md`](./.github/workflows/bug-agent-test.md), installed from `workflows/bug-agent-test.md` of `opsmill-cicd-workflows`

### `/bug-fix`

- **Where to invoke:** comment on the pipeline **PR** opened by `/bug-tdd`.
- **What it does:** implements the fix on the PR branch, verifies the replication test now passes, runs format, lint and unit tests, adds the towncrier fragment `changelog/<issue_number>.fixed.md`, updates the PR title/body from the project template, and stamps `AGENT_FIX_COMPLETE`. In revision mode it applies the reviewer's requested changes.
- **Preconditions:**
  - Initial mode: PR body contains `AGENT_TEST_COMPLETE` **and** a prior reviewer comment with `AGENT_REVIEW_VERDICT: TEST_APPROVED`. Must not already contain `AGENT_FIX_COMPLETE`.
  - Revision mode: PR body contains `AGENT_FIX_COMPLETE` **and** a prior reviewer comment with `AGENT_REVIEW_VERDICT: FIX_CHANGES_REQUESTED`.
- **Owning workflow:** [`.github/workflows/bug-agent-fix.md`](./.github/workflows/bug-agent-fix.md), installed from `workflows/bug-agent-fix.md` of `opsmill-cicd-workflows`

### Bug reviewer (automatic)

- **Where to invoke:** runs automatically — the `bug-pipeline-review` job of `ci.yml` dispatches it after `backend-tests-unit`, `backend-tests-component` and `frontend-tests` conclude, on `pull_request` activity (`opened`, `synchronize`, `reopened`) of a PR that `opsmill-bug-pipeline[bot]` opened from a branch starting with `ai-bug-pipeline-`. To run it again without a push: `gh workflow run bug-agent-review.lock.yml -f pr_number=<PR number>`. A PR that a person opened from such a branch, for example with the local bug skills, is not reviewed: the reviewer reads the markers in a PR body only when the bot opened the PR.
- **What it does:** picks test-review or fix-review mode based on the PR body markers, posts a verdict comment whose first line is one of `AGENT_REVIEW_VERDICT: TEST_APPROVED | TEST_CHANGES_REQUESTED | FIX_APPROVED | FIX_CHANGES_REQUESTED`. The verdict is the gate the downstream `/bug-tdd` or `/bug-fix` run reads.
- **Preconditions:** `opsmill-bug-pipeline[bot]` opened the PR, its head branch matches `ai-bug-pipeline-*` and the PR body contains either `AGENT_TEST_COMPLETE` or `AGENT_FIX_COMPLETE`. The verdict is backed by the authoritative checks listed in `.github/bug-pipeline/profile.yml` (`backend-tests-unit`, `backend-tests-component`, `frontend-tests`): red on the test-only PR is the expected signal, green after the fix. The reviewer self-skips if the current mode is already approved or after three iterations of the same mode (labels the PR `state/needs-human-fix`).
- **Owning workflow:** [`.github/workflows/bug-agent-review.md`](./.github/workflows/bug-agent-review.md), installed from `workflows/bug-agent-review.md` of `opsmill-cicd-workflows`

## Code of Conduct

[View our CODE_OF_CONDUCT](./CODE_OF_CONDUCT.md) policy to find the latest information.
