# AGENTS.md - Frontend

## Overview

React TypeScript frontend built with Vite, using Tailwind CSS for styling.

## Component reuse

Before adding or modifying UI, read the [component patterns](../../dev/guidelines/frontend/component-patterns.md)
and [reuse inventory](../../dev/knowledge/frontend/shared-components.md). When the same UI responsibility
is repeated across callers, extract it in the same PR without waiting for a user or review request.
Follow the guidelines for extraction boundaries, component placement, and preserving caller behavior.

## Commands

```bash
cd frontend/app && pnpm setup      # Init submodules + install all dependencies (run first)
cd frontend/app && pnpm install    # Install app dependencies only (submodule must already be initialized)
cd frontend/app && pnpm dev        # Start dev server
cd frontend/app && pnpm build      # Production build
cd frontend/app && pnpm test       # Run unit tests
cd frontend/app && pnpm test src/entities/checks  # Run the tests of some folders; `pnpm test -- <folders>` ignores them and runs everything
cd frontend && pnpm biome:fix      # Format and lint the whole workspace (app + packages/*)
cd frontend/app && pnpm codegen && pnpm codegen:graphql  # Generate GraphQL types
cd frontend/app && pnpm codegen:openapi                  # Generate REST types
```

## Before pushing (run the full CI gate locally)

`pnpm biome:fix` alone is **not** the CI gate. The `frontend-lint` job runs three checks and
`frontend-tests` runs the browser test suite. Run all of them before pushing — they each fail CI
independently. Note that Biome runs from `frontend/`, the pnpm workspace root, so that one
config and one command cover `app` and `packages/*` together:

```bash
cd frontend && pnpm exec biome ci .       # format + lint, whole workspace (same as CI)
cd frontend/app && pnpm knip              # unused exports/files/deps
cd frontend/app && pnpm exec betterer ci  # TypeScript-regression gate (NOT plain tsc)
cd frontend/app && pnpm test              # vitest (browser mode)
```

## See Also

### Guidelines (How to write code)

- `dev/guidelines/frontend/component-patterns.md` - Reuse-first checklist, early returns, layout extraction, keyboard focus, test IDs — load before adding or changing a component
- `dev/guidelines/frontend/page-architecture.md` - State ownership, URL sync, size budgets, backend-authoritative rule — load before showing a value that the server computes or sets by default, such as a time window or a limit
- `dev/guidelines/frontend/route-architecture.md` - Detail-page nested routes, tab bars, outlet context, route param hooks — load before adding a route or a tab, or reading a route parameter
- `dev/guidelines/frontend/naming-conventions.md` - File naming patterns and query-key shape — load before adding a file, a hook, a query key or a mutation
- `dev/guidelines/frontend/typescript.md` - TypeScript and React patterns — load before declaring a component's props, adding a type assertion or narrowing a type
- `dev/guidelines/frontend/styling.md` - Tailwind CSS and CVA — load before adding or changing classes
- `dev/guidelines/frontend/object-forms.md` - react-hook-form patterns and focus management — load before changing a form field or its value
- `dev/guidelines/frontend/url-construction.md` - URL building utilities and matching a location against a path — load before building a link or reading the location
- `dev/guidelines/frontend/background-tasks.md` - Following a background task and reporting how it ends — load before adding or changing an action that starts one, such as deleting, merging or rebasing a branch

### Knowledge (How the system works)

- `dev/knowledge/frontend/react.md` - React 19, React Compiler, query retry and error states, effect-driven retries — load before writing a `useEffect` that drives a fetch or redirect, or the options or error handling of a query hook
- `dev/knowledge/frontend/architecture.md` - Project organization
- `dev/knowledge/frontend/entities-structure.md` - Entity layer pattern (api/domain/ui), GraphQL fetching, variables-not-inlined-values rule, backend authority — load before adding a file under an entity's `api/`, `domain/` or `ui/queries/`, or importing from another entity
- `dev/knowledge/frontend/shared-components.md` - **Reuse-first inventory** — look here before building anything generic, and load before building a card with a table
- `dev/knowledge/frontend/forms.md` - Building a form: which component to start from, the side panel and its unsaved-changes guard, submit and error reporting, and `FormActions` — load before building or changing a form
- `dev/knowledge/frontend/design-system.md` - `@infrahub/ui` package (Button, Card, Modal, Spinner)
- `dev/knowledge/frontend/theming.md` - **Read before touching colours** — theme tokens, the dark class, how to change a colour in one theme only
- `dev/knowledge/frontend/file-components.md` - DataViewer and file handling components
- `dev/knowledge/frontend/auth-methods.md` - Auth method registry, picker, token persistence boundaries
- `dev/knowledge/frontend/branches.md` - Read before writing code that depends on which branch is current, or on the default branch — the default branch name is deployment-configurable
- `dev/knowledge/frontend/column-visibility.md` - Show/hide columns on schema-driven tables: the `hide_columns`/`show_columns` URL contract, `ColumnSurface`, and which surfaces can reveal a hidden field
- `dev/knowledge/frontend/date-rendering.md` - Preference-aware dates (`DateDisplay`, `useFormatDate`) — load before rendering a user-facing date or time
- `dev/knowledge/frontend/object-file-entity.md` - The `object-file` entity as a worked example of the api/domain/ui layers — load before fetching or displaying a stored file, or when copying an entity's layer boundaries
- `dev/knowledge/frontend/repository-commits.md` - The repository Commits tab: its api/domain/ui chain, the capped retry while no worker holds a clone, why a failed refresh keeps the loaded rows, and where `fetched_at`/`checked_at` render; load before changing the tab or its query

### Guides (How to do X)

- `dev/guides/frontend/writing-unit-tests.md` - Unit tests for TypeScript functions — load before writing or changing a `*.test.ts`
- `dev/guides/frontend/writing-component-tests.md` - React component tests — load before writing or changing a `*.test.tsx`
- `dev/guides/frontend/writing-e2e-tests.md` - E2E tests (pytest-playwright)
- `dev/guides/frontend/adding-an-auth-method.md` - Step-by-step recipe for adding a new login method
