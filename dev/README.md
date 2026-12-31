# Developer Documentation

Internal documentation for contributors. For user-facing docs, see `/docs/`.

## Quick Navigation

| I want to... | Go to |
|--------------|-------|
| Understand the architecture | `knowledge/` |
| Follow coding standards | `guidelines/` |
| Learn why we made a decision | `adr/` |
| Complete a specific task | `guides/` |
| See what's being built | `specs/` |
| Explore rough ideas | `explorations/` |
| Use agent commands | `../.agents/commands/` |

## Directory Guide

- **explorations/**: Rough ideas, spikes, "what if" thinking. Not approved.
- **specs/**: Approved designs. Living during development, then archived.
- **guidelines/**: Prescriptive rules. How code should be written.
  - `backend/` - Python backend standards
  - `frontend/` - TypeScript/React frontend standards
- **knowledge/**: Descriptive reference. How the system works.
  - `backend/` - Backend architecture and patterns
  - `frontend/` - Frontend architecture and patterns
- **guides/**: Step-by-step procedures for specific tasks.
  - `backend/` - Backend-specific guides (events, tasks, messages)
  - `docs/` - Documentation-specific guides
  - `frontend/` - Frontend-specific guides
- **adr/**: Architecture Decision Records. Why we chose what we chose.
- **prompts/**: Prompt templates for common thinking tasks.

Agent commands and skills now live under [`../.agents/`](../.agents/) (the canonical
source of truth): `../.agents/commands/` and `../.agents/skills/`.

## Document Lifecycle

```text
explorations/ → specs/ → knowledge/ or guidelines/
   (rough)     (approved)      (stable)
```

Mark deprecated docs clearly. Don't delete—update with pointers to replacements.

## Current Guidelines

- **Checks Pipeline**: [guidelines/checks-pipeline.md](guidelines/checks-pipeline.md) - Assess other validator/check types and shared layers before choosing scope
- **Repository Organization**: [guidelines/repository-organization.md](guidelines/repository-organization.md) - How to organize content in dev/
- **Constants and Literals**: [guidelines/constants.md](guidelines/constants.md) - When to create and reuse named values
- **Python Backend**: [guidelines/backend/python.md](guidelines/backend/python.md)
- **Supported Python Versions**: [guidelines/backend/supported-python-versions.md](guidelines/backend/supported-python-versions.md) - Where each package defines its Python versions, and what changes with them
- **Python Typing**: [guidelines/backend/typing.md](guidelines/backend/typing.md)
- **Python Exception Handling**: [guidelines/backend/exceptions.md](guidelines/backend/exceptions.md)
- **ASGI Middleware**: [guidelines/backend/asgi-middleware.md](guidelines/backend/asgi-middleware.md)
- **Prefect Flow and Task Payloads**: [guidelines/backend/prefect-payloads.md](guidelines/backend/prefect-payloads.md) - What flows return, what tasks receive
- **TypeScript Frontend**: [guidelines/frontend/typescript.md](guidelines/frontend/typescript.md)
- **Git Workflow**: [guidelines/git-workflow.md](guidelines/git-workflow.md)
- **Pull Request Descriptions**: [guidelines/pull-requests.md](guidelines/pull-requests.md) - What a PR title and description hold
- **Markdown Formatting**: [guidelines/markdown.md](guidelines/markdown.md)
- **Writing Documentation**: [guidelines/documentation.md](guidelines/documentation.md) - How to write user-facing documentation

## Current Knowledge

Backend architecture documentation in [knowledge/backend/](knowledge/backend/):

- [architecture.md](knowledge/backend/architecture.md) - Backend architecture overview
- [testing.md](knowledge/backend/testing.md) - Testing infrastructure and patterns
- [events.md](knowledge/backend/events.md) - Events system
- [async-tasks.md](knowledge/backend/async-tasks.md) - Asynchronous tasks (Prefect)
- [task-workers.md](knowledge/backend/task-workers.md) - How task workers claim and start flow runs
- [task-manager-retention.md](knowledge/backend/task-manager-retention.md) - Task history and event retention, task history cleanup, stuck runs
- [task-manager-settings.md](knowledge/backend/task-manager-settings.md) - How Infrahub's configuration sets Prefect's settings in every process, precedence of explicit Prefect settings
- [message-bus.md](knowledge/backend/message-bus.md) - Message bus system
- [api-backpressure.md](knowledge/backend/api-backpressure.md) - Priority-aware load shedding and the database-stress signal
- [observability.md](knowledge/backend/observability.md) - Traces, logs and metrics: trace propagation, sampling, span masking and the multiprocess metric rules
- [telemetry.md](knowledge/backend/telemetry.md) - Anonymous usage telemetry (categories, windowing, retention, degradation)
- [licensing.md](knowledge/backend/licensing.md) - The license service an edition replaces, the license status it reports, the license agreement setting, and the surfaces that show the status
- [database-sessions.md](knowledge/backend/database-sessions.md) - Why application code runs queries only on a session it opened, never on the database object a process shares
- [graphql-execution.md](knowledge/backend/graphql-execution.md) - Sync vs async field completion and why middleware must stay synchronous
- [ownership.md](knowledge/backend/ownership.md) - How owners and sources of nodes and fields are stored, written and inherited
- [ownership-graphql.md](knowledge/backend/ownership-graphql.md) - The owner and source inputs, reads and list filters of the GraphQL API
- [ownership-given-sources.md](knowledge/backend/ownership-given-sources.md) - The sources that profiles and object templates give, and when a node takes them
- [tls.md](knowledge/backend/tls.md) - How the CA bundle of every outbound TLS connection is resolved and where each component applies it
- [repository-git-state.md](knowledge/backend/repository-git-state.md) - How the API server reads a repository's commit log from a worker's clone

Frontend architecture documentation in [knowledge/frontend/](knowledge/frontend/):

- [architecture.md](knowledge/frontend/architecture.md) - Frontend architecture overview
- [entities-structure.md](knowledge/frontend/entities-structure.md) - Entity layers (`ui → domain → api`)
- [request-priority.md](knowledge/frontend/request-priority.md) - The `X-Priority` header the frontend emits
- [repository-commits.md](knowledge/frontend/repository-commits.md) - The repository Commits tab: retry while unavailable, stale rows, freshness values

## Current ADRs

Architecture Decision Records in [adr/](adr/):

- [0001-context-nuggets-pattern.md](adr/0001-context-nuggets-pattern.md) - Context nuggets pattern
- [0002-events-system.md](adr/0002-events-system.md) - Events system
- [0003-asynchronous-tasks.md](adr/0003-asynchronous-tasks.md) - Asynchronous tasks
- [0004-message-bus.md](adr/0004-message-bus.md) - Message bus
- [0005-account-group-origin-attribute.md](adr/0005-account-group-origin-attribute.md) - `origin` attribute for `CoreAccountGroup` provenance
- [0006-frontend-entity-layers.md](adr/0006-frontend-entity-layers.md) - Frontend entity layers: `ui → domain → api` with api-owned mappers
- [0007-adaptive-retry-after-under-load.md](adr/0007-adaptive-retry-after-under-load.md) - Adaptive `Retry-After` under sustained load
- [0008-client-declared-request-priority.md](adr/0008-client-declared-request-priority.md) - Client-declared request priority, cooperatively trusted
- [0009-per-worker-coordination-free-admission.md](adr/0009-per-worker-coordination-free-admission.md) - Per-worker, coordination-free admission capacity
- [0010-generated-user-facing-schema-contract.md](adr/0010-generated-user-facing-schema-contract.md) - Generated user-facing schema contract, hosted in the SDK
- [0011-inline-local-computed-attributes.md](adr/0011-inline-local-computed-attributes.md) - Inline evaluation of local Jinja2 computed attributes during update mutations
- [0012-selective-post-merge-regeneration.md](adr/0012-selective-post-merge-regeneration.md) - Selective post-merge regeneration driven by the captured merge diff
- [0013-webhook-delivery-on-prefect-run-primitives.md](adr/0013-webhook-delivery-on-prefect-run-primitives.md) - Webhook deliveries as retention-bounded Prefect-run objects
- [0014-generic-per-task-recovery-actions.md](adr/0014-generic-per-task-recovery-actions.md) - Generic per-task recovery actions with polymorphic task typing
- [0015-uniform-bounded-webhook-retry.md](adr/0015-uniform-bounded-webhook-retry.md) - Uniform bounded fixed-delay auto-retry for webhook deliveries
- [0016-node-mutation-origin-label-suppression.md](adr/0016-node-mutation-origin-label-suppression.md) - Suppress coalesced-family triggers with a node-mutation origin label
- [0017-coalesced-merge-rebase-recompute.md](adr/0017-coalesced-merge-rebase-recompute.md) - Coalesced deduplicated recompute pass on merge and rebase
- [0018-static-transform-lifecycle-triggers.md](adr/0018-static-transform-lifecycle-triggers.md) - Static kind-scoped lifecycle triggers for Python-transform recompute
- [0019-transform-lifecycle-owns-node-input-reconciliation.md](adr/0019-transform-lifecycle-owns-node-input-reconciliation.md) - Transform lifecycle flow owns node-input automation reconciliation
- [0021-resource-allocation-telemetry.md](adr/0021-resource-allocation-telemetry.md) - Resource-allocation telemetry: container limits, stored by each process, in new blocks
- [0022-experimental-flag-gates-pre-release-ui.md](adr/0022-experimental-flag-gates-pre-release-ui.md) - A pre-release UI feature is gated by an experimental settings flag, not by the running version
- [0023-application-owned-theme-resolution.md](adr/0023-application-owned-theme-resolution.md) - The application resolves the theme once and hands the answer down

Start a new ADR from [template.md](adr/template.md).

## Current Guides

Backend guides in [guides/backend/](guides/backend/):

- [choosing-tests.md](guides/backend/choosing-tests.md) - Choose unit or component coverage, keep component tests cheap and remove redundant tests
- [investigating-test-timeouts.md](guides/backend/investigating-test-timeouts.md) - Find out why a test is slow or times out, and measure a speed-up
- [creating-events.md](guides/backend/creating-events.md) - How to create new events
- [creating-async-tasks.md](guides/backend/creating-async-tasks.md) - How to create async tasks
- [creating-messages.md](guides/backend/creating-messages.md) - How to create message bus messages

Local environment guides in [guides/](guides/):

- [running-a-released-version.md](guides/running-a-released-version.md) - Start a released version next to other stacks and remove only that stack

## Current Commands

Agent commands live in [../.agents/commands/](../.agents/commands/); run one by its name:

- `/new-component` - React component creation flow
- `/bug-analyze <issue>` - Root cause analysis
- `/bug-tdd <issue>` - Failing test from analysis
- `/bug-fix <issue>` - Fix implementation
- `/fix-ty-override` - ty type fixes
- `/fix-ruff-rule` - Ruff linting fixes

The flows read their shared testing options and execution checklist from `_shared.md` in the same
folder, which is not a command.

The `/reviewing-pull-requests <PR>` skill in [../.agents/skills/](../.agents/skills/) reviews a pull
request in a subagent that has not seen the conversation, with the rules in
[REVIEW.md](../REVIEW.md). `AGENTS.md` asks agents to run it after opening a pull request.
Cubic applies the same file on GitHub, through the custom review agent that
[cubic.yaml](../cubic.yaml) declares. `REVIEW.md` is the only place for review rules; keep it under
10,000 characters, the limit Cubic applies to a custom agent's description and linked files
together.

A hook makes it run after every `gh pr create`, and again when pushes add 300 or more changed lines
to an open pull request since its last automatic review. The hook is off by default and runs only
when `PR_REVIEW` is `on`. To turn it on, add this `env` block to `.claude/settings.local.json` in
your main checkout, which Git ignores. Sessions in its worktrees read that file too.

```json
{
  "env": {
    "PR_REVIEW": "on"
  }
}
```

Set `PR_REVIEW_MIN_LINES` in the same block to change the 300. The hook needs `jq`. The Codex hook
checks `PR_REVIEW` in the environment Codex starts with and runs `codex review` instead, only after
`gh pr create`.

Cloud sessions have no `.claude/settings.local.json` and open pull requests with the GitHub MCP
tool, which the hook also covers, so to turn the review on there, add `PR_REVIEW=on` to your cloud
environment's variables.
