# reconcile-opsmill

A spec-kit preset that **overrides** `speckit.reconcile.run` — the drift-fixing command provided by the [stn1slv/spec-kit-reconcile](https://github.com/stn1slv/spec-kit-reconcile) extension — with the OpsMill-maintained command body. The command is a post-implementation gap closer: it takes a natural-language gap report, surgically updates the feature's `spec.md` and `plan.md`, and appends remediation tasks (`T###`) to `tasks.md`.

The preset exists so OpsMill can adapt the command body to its repo structure without forking the upstream extension. The command body started as a copy of the upstream body, with the OpsMill adaptations layered on top:

- **Phase-block task placement** — remediation tasks land under existing `## Phase <N>:` blocks or a new `## Phase <max+1>: Remediation — Gap Report` block, never under non-phase headings (which the [`taskstoissues-jira`](https://github.com/opsmill/opsmill-speckit/tree/main/presets/taskstoissues-jira) fan-out would silently skip).
- **Core `[P]` semantics** — `[P]` means "can run in parallel" (spec-kit core), not upstream's priority/urgency flag.
- **OpsMill compliance gate** — the CRITICAL-conflict check loads MUSTs from `dev/guidelines/` and decisions from `dev/adr/` in addition to `.specify/memory/constitution.md`.
- **Jira-aware Next Step** — when `dev/jira.yml` exists, the Sync Impact Report notes the remediation tasks have no Jira issue yet and warns against wholesale re-runs of `/speckit.taskstoissues`.

## Differences from the extension's current command

The body does not follow later releases of the extension. It shares their argument order (feature directory, scope flags, gap report), the approval question asked before any edit, and the `[Sync: <slug>]` tags that let a re-run update its own tasks. It does not carry these later extension rules:

- the list of allowed sources and the template resolver used to place a missing spec section
- the flow-forward check that writes nothing when the constitution makes completed artifacts immutable
- the handling of entries that other commands marked `CANCELLED`, `RETIRED`, `SUPERSEDED` or `**Bugfix**:`
- the routing to `/speckit.converge` and `/speckit.archive.run` in the Next Step
- the `handoffs` buttons (Implement Remediation, Review Plan, Check Convergence), which agents that show handoffs offer after the run; the Next Step section names the follow-up commands instead
- scope flags at the end of the gap report, and remediation tasks that are never marked `[P]` and go under `## Remediation: Gaps` when no phase fits

## Install

Installed by the `opsmill-sdd` bundle, which also installs the `reconcile` extension: see [Install](https://github.com/opsmill/opsmill-speckit#install) in the repo README.

After install, `/speckit.reconcile.run` resolves to this preset's command body instead of the extension's.

## Usage

Name the feature directory, then describe the implementation drift in plain text:

```bash
/speckit.reconcile.run specs/007-invoice-settings Backend exists, but React screen is unreachable; need sidebar link and route
```

The feature directory is required and must resolve to exactly one directory; the command does not fall back to the active feature. This is the same argument order as the `reconcile` extension's own command and its `after_implement` hook prompt.

Optional scope flags go right after the feature directory: `--spec-only`, `--plan-only`, `--tasks-only`. Several flags combine. A flag written later in the gap report is report text.

## Provenance

The command body is derived from `commands/reconcile.md` in
[stn1slv/spec-kit-reconcile](https://github.com/stn1slv/spec-kit-reconcile)
at commit `886f1dd`, then adapted. The commit message of the pull request that
added the preset ([#4](https://github.com/opsmill/opsmill-speckit/pull/4))
lists each adaptation. Upstream is MIT-licensed by
Stanislav Deviatov; the license ships alongside in
[`LICENSE`](LICENSE).
