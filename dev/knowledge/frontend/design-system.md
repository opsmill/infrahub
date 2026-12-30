# Design System (`@infrahub/ui`)

> Part of: `dev/knowledge/frontend/`

Location: `frontend/packages/ui/`

`@infrahub/ui` is the in-repo design-system package. Components live there once they are stable, accessible, themeable, and shared across the app, Storybook, and any future surfaces (admin UI, embedded views, docs site).

The package is published locally via the workspace and consumed in `frontend/app` as `@infrahub/ui`.

## What's in the package today

Most components wrap `react-aria-components` primitives with Tailwind styling. Compact inventory — one row per component family, `*Props` type exports elided:

| Component family | Purpose |
|---|---|
| `Button` / `LinkButton` | Any clickable styled button (+ `buttonVariants`). |
| `Card` (`CardHeader`, `CardContent`) | Bordered + rounded + shadowed content surface. |
| `Modal` (`ModalOverlay`) | Dialog/overlay with focus trap and escape handling. |
| `Sheet` | Side-panel overlay; integrates the dismiss guard (see hooks below). |
| `Popover` (`PopoverDialog`, `PopoverTrigger`) | React-aria popover. See the app-popover duality note below. |
| `Tooltip` | Hover/focus tooltip with arrow; supports non-interactive triggers. |
| `Menu` (`MenuItem`, `MenuSection`, `MenuTrigger`) | Dropdown menu. A `MenuItem` shows its `tooltip` only while disabled. Pass `showTooltipWhenEnabled` when an enabled item needs the message too, for example to say that a run covers this node only: the tooltip then opens on hover after its delay and on keyboard focus, and its text becomes the item's accessible description. |
| `Breadcrumbs` (`Breadcrumb`, `BreadcrumbItem`, loading/error variants) | Trail of links/buttons with `/` separator. |
| `Select` (`SelectTrigger`, `SelectList`, `SelectItem`) | Styled select built on `ListBox` + `Popover`. |
| `ListBox` (`ListBoxItem`, `ListBoxLoadMoreItem`) | Virtualized option list with load-more support. |
| `Table` (`TableHeader`, `TableColumn`, `TableBody`, `TableRow`, `TableCell`, `TableLink`, `TableLoadMoreItem`, `TableSkeleton`, `TableEmptyMessage`) | Virtualized react-aria table with a sticky header and load-more support. `TableBody` requires `renderEmptyState`; the caller returns `TableSkeleton` while loading and `TableEmptyMessage` once the data is empty. A cell truncates its content; when the user selects it (click, arrow keys or focus), it grows over its neighbours to show the full value, wrapping past `max-w-md`. See the table note below for its layout requirements. |
| `Autocomplete` | Search field filtering a wrapped collection (react-aria `useFilter`). |
| `Checkbox`, `CheckboxCard`, `RadioCard` (`RadioCardGroup`), `Label` | Form field primitives; `CheckboxCard` and `RadioCard` are card-style selectable choices with the same look, with checkbox and radio semantics. |
| `Tree` (`TreeItem`, `TreeItemContent`, `TreeItemLoader`) | Expandable tree with lazy loading. |
| `SortableList` / `SortableItem` | Drag-and-drop reorderable list (react-aria `useDragAndDrop`). |
| `ResizablePanelGroup` / `ResizablePanel` / `ResizableHandle` | Split panes built on `react-resizable-panels`. |
| `ScrollArea` | Styled scroll container. Without `scrollX`, its content is never wider than the area, so long text has to truncate or wrap. |
| `Meter` | Progress/utilization bar. |
| `Spinner` | Loading indicator. |
| `DismissGuardContext` / `useDismissGuard` | Hook + context to block overlay dismissal (used by `Sheet`; consumers such as dirty forms mark themselves undismissable). |

This table is a snapshot. Source of truth: `frontend/packages/ui/src/index.ts` — regenerate the inventory from it rather than trusting the table.

## How the package is consumed (resolution + styling)

- **Consumed from source, not built output.** `frontend/app` resolves `@infrahub/ui` to its TypeScript source — `package.json` `main` is `./src/index.ts`, and the `exports` map has only two entries: `.` → `./src/index.ts` and `./styles.css` → `./src/index.css`. The app's own Vite/Tailwind build compiles the source. Consequence: the package has no build script at all (its `scripts` cover Storybook, Chromatic, dev, format, and lint only) — building `frontend/app` is the verification path for package changes.
- **Cross-package Tailwind scanning.** Because components ship as source, each consumer's Tailwind build must *scan* the package source to emit its utility classes. The app does this via an `@source` directive in `frontend/app/src/app/styles/index.css`. The `schema-visualizer` submodule does **not** by default — it's a separate repo that builds a self-contained IIFE (`vite.config.webview.ts`, `external: []`). To consume `@infrahub/ui` there you must add both the dependency (`"@infrahub/ui": "file:../ui"`) **and** `@source "../../ui/src/**/*.{ts,tsx}";` to `frontend/packages/schema-visualizer/src/webview.css` — without the `@source` line the imported components bundle but render **unstyled**.

## Sibling package: `@infrahub/graph`

`frontend/packages/graph` (`@infrahub/graph`) is a second workspace package for **graph-view primitives** that compose `@infrahub/ui`. It is consumed the same way (from source, `workspace:*`) and is itself a `@infrahub/ui` consumer, so the app's `@source` directive must also scan `packages/graph/src`.

| Component | Exports | Notes |
|---|---|---|
| `Toolbar` | `Toolbar`, `Toolbar.Divider`, `ToolbarProps`, `ToolbarDividerProps` | Floating toolbar container built on react-aria's `Toolbar` (`aria-label` required): one tab stop, arrow keys move between controls. + vertical divider. |
| `FloatingPanel` | `FloatingPanel`, `FloatingPanelProps` | Floating overlay built on `Card` + a ghost square `Button`: header (title/description/close) + scroll body; optional `dismissable` (outside-click + Escape). |
| `ExportMenu` | `ExportMenu`, `ExportFormat`, `ExportMenuProps` | PNG/SVG export popover. |
| `GraphControls` | `GraphControls`, `GraphControlsProps`, `EdgeStyle`, `LayoutDirection` | Zoom / fit / edge-style / layout controls; uses `useReactFlow` from `@xyflow/react`. |
| `useDismiss` | `useDismiss` | Hook — outside-pointerdown + Escape dismissal. |

Source of truth: `frontend/packages/graph/src/index.ts`. Adopted by `path-traversal`.

A third directory exists under `frontend/packages/`: `plugins/` holds a single standalone Vite + module-federation plugin template (`plugins/template`) that is **not** a pnpm workspace member (the workspace lists `app`, `packages/schema-visualizer`, `packages/ui`, and `packages/graph`) and is unrelated to the design system.

## When to consume from `@infrahub/ui`

Always, for the components above. Do not reimplement them inline in feature code, even if it "feels lighter":

- Card visual: bordered + rounded + shadow + padded surface.
- CheckboxCard visual: selectable card choice with checkbox semantics.
- RadioCard visual: selectable card choice with radio semantics, one choice per `RadioCardGroup`.
- Button visual: any clickable styled button.
- Modal: any dialog/overlay.
- Spinner: any loading indicator.

If a component needs a slot the package doesn't expose yet, **extend the package** rather than forking the markup in feature code. Open a PR against `frontend/packages/ui/`.

## When to consume from `shared/components/ui/`

`frontend/app/src/shared/components/ui/` contains primitives that have not yet been migrated. They are still the canonical implementation for now. Examples: `combobox`, `popover`, `badge`, `alert`, `accordion`, `pagination`, `command` (`tooltip` and `resizable` have already moved to `@infrahub/ui`).

**Popover exists in both places.** `shared/components/ui/popover.tsx` is Radix-based (`@radix-ui/react-popover`), adds `PopoverAnchor` and `PopoverTabs*` subcomponents, and marks its content with `data-react-aria-top-layer` so clicking inside it does not count as an outside interaction for an enclosing react-aria overlay such as the package `Sheet`. `@infrahub/ui` exports a separate react-aria `Popover` / `PopoverDialog` / `PopoverTrigger`. Both are actively used in the app (roughly 23 vs 26 importing files); the dismiss guard itself lives in `@infrahub/ui` (`Sheet` + `useDismissGuard`), not in either popover.

**Table exists in both places.** `shared/components/table/` holds the app's TanStack `DataTable` (with `PagedTableCard` and `TablePagination`) and an older `Table` and `TableCell` that share names with the package exports, so check the import path when an editor adds one. Use the package `Table` for a read-only list with single-line rows, especially one that loads more rows as the user scrolls. Use `DataTable` when the table needs row selection, column visibility, pinned columns or horizontal scrolling of schema-driven columns. The package `Table`:

- is always virtualized with 36px rows, so a cell holds one line of text;
- needs a parent with a bounded height; inside a flex column it fills the parent;
- reserves the height of three rows when it has no rows; `TableSkeleton` and `TableEmptyMessage` fill exactly that height, so the table keeps its height when loading ends, and custom empty content should do the same;
- accepts react-aria's selection and sorting props, but no style shows a selected row or a sort direction yet;
- takes a cell's `textValue` from string or number content, which type-to-select uses; pass `textValue` on a row header cell whose content is a link or another element.

**`PopoverDialog` gotcha: don't wrap content that auto-opens a nested combobox/dropdown.** `PopoverDialog` wraps react-aria's `Dialog`, which invokes `useDialog` and focuses itself on mount. If the popover's content renders a `defaultOpen` combobox or dropdown (e.g. an enum/relationship filter field), `useDialog`'s focus-on-mount can steal focus from that nested control and close it immediately. For content shaped like that, skip `PopoverDialog` and render the plain `Popover` instead — accepting the reduced dialog semantics for that one case.

When you touch one of these and notice it could be a generic primitive, consider migrating it to `@infrahub/ui` as part of the change.

## Migration policy

- Net-new generic primitives (no Infrahub-specific data dependencies) should land in `@infrahub/ui` from day one.
- Existing primitives in `shared/components/ui/` are migrated incrementally — Card, Button, and Modal are migrated precedents.
- Migration PRs include: the component, its Storybook story, focus-visible styles, and call-site updates across the app.

## Storybook

Each migrated component ships with a `*.stories.tsx`. Run Storybook from `frontend/packages/ui/` to preview variants before consuming. Stories double as the contract documentation: if a variant isn't in the story, treat it as not-yet-supported.

The toolbar's Theme switch (`@storybook/addon-themes`) toggles the `dark` class on the root element, the same switch the app uses, so preview each story in both themes.

## Anti-patterns

| Anti-pattern | Why it's wrong |
|---|---|
| Re-implementing the card shell inline (`<section className="rounded-md border …">`) | Drift between callers, no shared theming, no a11y review. Use `Card` from `@infrahub/ui`. |
| Wrapping `Button` from `@infrahub/ui` to add a single class | Use `className` prop or extend variants in the package. |
| Importing `Button` / `Card` / `Modal` / `Spinner` from anywhere except `@infrahub/ui` | The shared packages are deduplicated for a reason — bundle size and styling consistency. |
| Adding a one-off `<dialog>` because Modal feels heavy | Use `Modal` — it handles focus trap, escape, and overlay. |

## Formatting and linting

One toolchain covers the whole `frontend/` pnpm workspace: **Biome**, configured once at
`frontend/biome.jsonc` (the root config) with thin per-member configs that inherit it via
`"extends": "//"`:

| Config | Role |
|---|---|
| `frontend/biome.jsonc` | Shared formatter, import sorting, lint rules, and the helpers that carry Tailwind classes; extends the `ultracite` presets |
| `frontend/app/biome.jsonc` | App-relative ignores (generated GraphQL/REST types, Playwright output), the app-only `noTailwindArbitraryValue` rule, the app's Tailwind stylesheet, and the props that carry Tailwind classes |
| `frontend/packages/{ui,graph}/biome.jsonc` | `noBarrelFile` off — `src/index.ts` is each package's public API — and the package's Tailwind stylesheet |

Run it from the workspace root, never from a single member:

```bash
cd frontend && pnpm biome:fix   # or: pnpm exec biome ci .  (what CI runs)
```

Two things to know:

- **Run Biome from `frontend/`, not `frontend/app`.** Biome discovers its config by walking up from
  the current directory, so invoking it inside `frontend/app` silently leaves `packages/*`
  unchecked, and invoking it in a worktree with no config in the tree walks up past the repo
  entirely and applies a *different* checkout's config.
- The per-package configs are what make each package its own Biome project. Without them,
  `noUndeclaredDependencies` cannot find the package's own `package.json` and reports every import
  as undeclared.

`packages/ui` and `packages/graph` previously used `oxlint` + `oxfmt`, which nothing in CI ever ran.
That split has since been removed; `packages/plugins/template` is a standalone published scaffold and
still ships its own ESLint setup, and `packages/schema-visualizer` is a git submodule with its own
Biome config. Both are excluded from the root config.

## Discovery commands

```bash
# What's exported from @infrahub/ui?
cat frontend/packages/ui/src/index.ts

# What components have Storybook stories?
ls frontend/packages/ui/src/components/*/

# Where in the app is a primitive consumed?
rg "from \"@infrahub/ui\"" frontend/app/src
```

## See also

- `dev/knowledge/frontend/shared-components.md` — full primitive inventory
- `dev/guidelines/frontend/styling.md` — Tailwind, CVA, layout primitives
- `dev/guidelines/frontend/component-patterns.md` — early-return + extraction patterns
