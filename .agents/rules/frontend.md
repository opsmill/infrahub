---
paths:
  - "frontend/app/src/**/*.ts"
  - "frontend/app/src/**/*.tsx"
---

# Frontend code

Applies to TypeScript and React code in `frontend/app/src/`. Each rule is the short form of the page it names.

- Look for a component to reuse or extend in `@infrahub/ui` and `shared/components/` before you build one. See `dev/knowledge/frontend/shared-components.md`.
- Keep GraphQL strings and `graphqlClient` calls out of `ui/` and pages: the flow is `api/` → `domain/use-cases/` → `ui/queries/`. Do not import another entity's `api/`. See `dev/knowledge/frontend/entities-structure.md`.
- Do not add `useMemo`, `useCallback` or `memo`: React Compiler memoizes. See `dev/knowledge/frontend/react.md`.
- Give each piece of state one owner. Do not copy props, query data, URL state or form values into `useState`. See `dev/guidelines/frontend/page-architecture.md`.
- Return a query's error state only when `error && data === undefined`, because a failed refetch keeps the data. The exception is a verdict the user acts on, such as whether a check passes: there, pending and error come before the kept data. See `dev/knowledge/frontend/react.md`.
- Keep the default stale time of a query unless every reader only displays its data, and put everything the request depends on in its key. See `dev/guidelines/frontend/naming-conventions.md`.
- Do not add `any`, postfix `!` or `as`; narrow the type. See `dev/guidelines/frontend/typescript.md`.
- Do not hard-code what the server defines, such as schema kinds, hidden namespaces, default sorts and access checks. See `dev/guidelines/frontend/page-architecture.md`.
- Detect the default branch with `is_default`, never by name. See `dev/knowledge/frontend/branches.md`.
- Build a link to a detail page with the URL helper of its entity, not with a template string. See `dev/guidelines/frontend/url-construction.md`.
- Lay out with `Row` and `Col`, and color with theme tokens. See `dev/guidelines/frontend/styling.md`.

Full reference: the list of guidelines and articles in `frontend/app/AGENTS.md`, which says when to load each one.
