# Cleanup

A branch built over several sessions keeps comments, helpers and tests of steps that later
commits replaced. Give one reviewer per area the "Reviewer context" block,
`.agents/rules/code-design.md`, `.agents/rules/code-doc-style.md`, the area's changed files, the
diff, and `git log --reverse --format='%h %s' origin/<base>..HEAD`. It reports only lines the
change adds or changes, and code the change leaves unused or untrue.

## Comments

Apply "The Test" and "What to Keep" of `opsmill-product-pruning-residues`; a comment that matches
neither is P3. Where that skill keeps a `TODO`, `code-doc-style.md` bans it. Also flag a comment
or docstring on or beside a changed line that:

- restates the code, or narrates the change or its history
- is no longer true for the code beside it
- holds a ticket or spec ID (`[A-Z]{2,}-[0-9]+`, `\bT[0-9]{3}\b`, `issues/[0-9]+`), a plan step
  (`Phase 2`, `for now`), commented-out code, a banner or a `TODO`
- a clearer name would replace; propose the name

## Leftovers from earlier commits

Flag each function, class, component, constant, type, parameter, fallback, export, test, fixture
or file an earlier commit added when:

- nothing calls it, or only its own test does (`git grep -n '<name>'`)
- it served an approach a later commit replaced: a case that can no longer happen, a parameter
  every caller passes with the same value, a fallback for data nothing produces, a test of the
  old behaviour
- it is debug output, a scratch file or a sample value

A leftover is a Fix, unless a caller outside the manifest uses it.

## Names and placement

For each file and symbol the change adds or renames:

- Does the name say what it holds or does?
- Does it follow its siblings in the folder (`use-*.ts`, `*-query.ts`, `test_*.py`, word
  order)? Name the sibling.
- Does each concept have one name across code, comments, tests and user-visible text?
- Is the file in the folder where files of its kind live?
- After a rename, does a caller, test name, doc or spec keep the old name?

## Simpler code and consistency

- a condition that is always true or false, a check the caller already makes, a variable used
  once, nesting an early return removes, a block repeated within the change
- code that the language, the framework or an existing helper already provides (`file:line`)
- a job done two ways within the change: error handling, loading and empty states, logging,
  queries, test setup
- a job done differently from another feature in the same parent folder (`file:line`), with no
  reason in the spec, the pull request description or a commit message

## New files and tests

For each added file (`git diff --name-only --diff-filter=A origin/<base>...HEAD`, plus untracked
files in scope):

- Does an existing helper, constant, type or component already do the job?
- For each test, name the code change that would make it fail. Flag a test with none, or one that
  repeats another test's case.
- For each negative assertion (`toBeNull()`, `not.toBeInTheDocument()`, `assert X not in ...`),
  check that the fixture can produce X; otherwise name the fixture change that would let it fail.

In Phase 3, show the cleanup findings as one group the user can approve together.
