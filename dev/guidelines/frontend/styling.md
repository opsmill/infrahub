# Styling Guidelines

> Part of: `dev/guidelines/frontend/` | Related: [Theming](../../knowledge/frontend/theming.md)

## Layout Components

Use `Col` and `Row` components from `@/shared/components/container` instead of raw divs with flexbox classes.

```tsx
import { Col, Row } from "@/shared/components/container";

// ✅ Good: Use Row for horizontal layout
<Row>
  <span>Label</span>
  <input />
</Row>

// ✅ Good: Use Col for vertical layout
<Col>
  <header>Title</header>
  <main>Content</main>
</Col>

// ❌ Bad: Don't use raw divs with flex classes
<div className="flex items-center gap-2">
  <span>Label</span>
  <input />
</div>

// ✅ Good: Override with className when needed
<Row className="justify-between gap-4">
  <span>Label</span>
  <input />
</Row>
```

**Why**: Consistent layout primitives, less repetition, easier to maintain.

Keep flex classes on a semantic element (`header`, `nav`, `ul`, `li`), because `Row` and `Col` render a
`div`.

## Long text in a row

Give the fixed parts of a row or list item, such as icons, badges and labels, `shrink-0`. Truncate long
user text with `min-w-0 truncate`, and put the full text in its `title`.

## classNames Utility

```tsx
import { classNames } from "@/shared/utils/common";

className={classNames("base", isActive && "active", className)}
```

Use for: conditionals, CVA merging, className prop override.
Skip for: static class strings.
Do not build a class string with concatenation or a template literal.

## CVA (Class Variance Authority)

Use when component has 2+ predefined visual variants.

```tsx
const buttonVariants = cva("inline-flex items-center rounded-md", {
  variants: {
    variant: {
      subtle: "bg-accent-surface text-accent",
      secondary: "bg-surface text-foreground",
    },
    size: { sm: "h-8 px-3", md: "h-10 px-4" },
  },
  defaultVariants: { variant: "primary", size: "md" },
});

interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = ({ variant, size, className, ref, ...props }: ButtonProps) => (
  <button ref={ref} className={classNames(buttonVariants({ variant, size }), className)} {...props} />
);
```

## Theme tokens

Style with the semantic theme tokens (`bg-surface`, `text-foreground-muted`, ...) instead of raw
palette classes, so surfaces follow the active light/dark theme. When migrating a hard-coded color
to a token:

- **A token swap is a visual change unless the rendered value is identical.** Check the token's
  computed value in both themes against the class it replaces before claiming "light theme
  unchanged" in a PR, and list any deliberate visual change in the description. A solid fill
  replaced by a translucent overlay, or `neutral-100` replaced by a `stone-600/10` wash, is a
  user-visible change even though the diff looks mechanical.
- **Stay in the theme's palette family.** Don't map a surface to a `gray-*`-backed token when the
  surrounding theme uses `neutral`/`stone` — pick the token whose family and shade match what the
  surface rendered before.
- **Keep readable text at WCAG AA (4.5:1).** Secondary text (labels, badges, nav items, hints) takes
  the muted-foreground tier; the faintest tier is only for decorative or placeholder content that
  may fall below AA. Demoting readable text to the faintest tier is the most-repeated review finding.
- **Fixed-scheme surfaces don't take theme tokens.** A component hardcoded to one scheme (an
  always-dark code viewer) needs values readable on that surface; a token that flips with the theme
  is unreadable in one mode.
- **Identical sibling controls take identical tokens**, and a token added to `theme.css` needs a
  consumer in the same PR. A **complete family** may be seeded ahead of the migration that will
  consume it — that is what turns the migration into mechanical work rather than a design exercise.
  Seed one only when all three hold: the family is complete, its values come from the call sites it
  will replace, and the consuming ticket exists. A lone unconsumed token is dead code.

## Class order

`lint/nursery/useTailwindSortedClasses` runs at **`error`** in the whole workspace. It puts classes in
the order in which Tailwind v4 writes its CSS, and `pnpm biome:fix` applies that order.

- **Declare a theme value, utility or variant in CSS, not in `tailwind.config.js`.** Biome reads the
  file named in `tailwind.stylesheet` of each package's `biome.jsonc`, and the files it imports. It
  does not read `tailwind.config.js`, so it treats the colors declared there (`text-custom-blue-700`)
  as unknown and puts them first.
- **Order changes the result when two classes of one string conflict inside `classNames` or `cn`,**
  because the last one wins. These helpers do not know `text-xxs` and take it for a color:
  `classNames("text-xxs text-white")` drops `text-xxs`. Put the two on separate elements, or in a plain
  `className`.

## Arbitrary values

`lint/nursery/noTailwindArbitraryValue` runs at **`error`** in `frontend/app`. It reports arbitrary
*values* (`w-[400px]`) and arbitrary *properties* (`[color:red]`). It does **not** report arbitrary
variants — `data-[state=open]:`, `has-[:checked]:`, `[&>svg]:`, `supports-[…]` are a different
grammar node and are structurally exempt, so there is no need to work around false positives.

Two things about the config are worth knowing before you change it:

- `tailwind.attributes` in `frontend/app/biome.jsonc` lists the props that carry classes, `class` and
  `className` included. The rule does not check a class string written directly in a prop missing from
  the list, so add each new one (`loadingClassName`, `textareaClassName`, …) when you introduce it.
- `tailwind.mergeFunctions` and `tailwind.variantFunctions` in `frontend/biome.jsonc` list the class
  helpers for the whole workspace, in addition to those of the `ultracite` preset. A call to a listed
  helper is checked wherever it sits, also when it is assigned to a variable first. Add a helper when
  you introduce it, rather than carrying names the tree does not use.

Prefer, in order: an on-scale utility (`min-w-33`) → an existing token (`text-xxs`, `bg-accent`) →
a new token in `theme.css` → a suppression. Reach for a suppression last, and only for one of these:

| Prefix | When it applies |
|---|---|
| `calc:` | The value is derived from the viewport or the parent, so no constant expresses it |
| `no-utility:` | Tailwind has no utility or theme namespace for the property (`mask-image`, `content-visibility`, a `transition-[…]` property list, the `inherit` keyword) |
| `third-party:` | A CSS variable someone else's library injects at runtime, which we cannot declare |
| `pixel-nudge:` | Sub-grid alignment with no design meaning (a half-pixel hairline, centring a dot on a corner) |
| `structure:` | An intrinsic grid track list (`min-content`, `auto`, `minmax`) — structure, not a design value |
| `one-off:` | Genuinely single-site in the product, where a token would imply reuse that does not exist |

Never suppress a **colour** — colour is exactly what breaks in the other theme. Never suppress a
value that is on a scale which already has tokens, and never suppress a value used more than once:
two occurrences make it a decision, and a decision deserves a token.

Write the reason as `<prefix>: <why>`, which keeps the exceptions auditable:

```bash
grep -rn "noTailwindArbitraryValue:" src | sed 's/.*noTailwindArbitraryValue: //' | cut -d: -f1 | sort | uniq -c
```

### Suppression syntax depends on where the class sits

Neither of these failure modes is loud, so follow them exactly:

- **The `biome-ignore` must be the comment immediately before the node.** Wrapping a long reason
  onto a second comment line silently voids the suppression — the diagnostic stays and nothing
  tells you why. Keep the reason on one line.
- **In JSX *children* position, use `{/* biome-ignore … */}`.** A `//` comment there is not a
  comment at all: it renders as literal text on the page. `lint/suspicious/noCommentText` catches
  it, but only if you are reading the full lint output. Everywhere else — above a `return (` root
  element, inside a `classNames(...)` argument list, in an object literal — use `//`, because a JSX
  comment in those positions is a parse error.

## Forbidden

| Don't | Do |
|-------|-----|
| Inline `style={{}}` | Tailwind classes |
| CSS modules | Tailwind utilities |
| `bg-[#1e40af]`, `bg-[var(--accent)]` | `bg-accent` — a token in `@theme` already generates the utility |
| `w-[132px]`, `max-w-[200px]` | `w-33`, `max-w-50` — the 0.25rem spacing scale is the token scale |
| `text-[10px]` | `text-xxs` |
| `bg-white`, `bg-gray-50`, `bg-gray-100` | `bg-content`, `bg-content-muted`, `bg-content-strong` |
| `bg-white dark:bg-stone-900` | `bg-content` — one token already carries both themes |
| `text-indigo-500`, `text-indigo-700` for an open or active state | `text-active`, `bg-active/10` |
| `<div className="flex items-center gap-2">` | `<Row>` from `@/shared/components/container` |
| `<div className="flex flex-col gap-2">` | `<Col>` from `@/shared/components/container` |

### Why a fixed palette is forbidden, not just discouraged

A class like `bg-white` is not theme-neutral — it paints light in *both* themes, so the surface stays bright when the rest of the page goes dark. This is easy to miss in review because the defect is the **absence** of a variant rather than the presence of a wrong one: searching for `dark:` finds the files that already work and none of the files that are broken.

Pairing a literal with a `dark:` override (`bg-white dark:bg-stone-900`) renders correctly but duplicates in every call site what a token defines once, so the next palette change has to be repeated by hand in each of them.

A `dark:` variant is legitimate only where no token can express the difference — swapping between two different assets, for example, or a dark-only effect such as a backdrop blur.

Contrast is the other reason. A mid-ramp shade that reads well on one background rarely clears WCAG AA on its opposite: `text-indigo-500` measured 3.7:1 on the light sidebar and 4.3:1 on the dark one, failing the 4.5:1 threshold in both. Each theme needs its own end of the ramp, which is exactly what a token holds and a literal cannot.
