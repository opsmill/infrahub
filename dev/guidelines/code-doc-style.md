# Code documentation style

> Part of: `dev/guidelines/` | Related: [Python Standards](backend/python.md)

Applies to docstrings, comments, and any inline documentation in source files — Python and TypeScript alike.

Never leave comments that narrate what the change is doing or restate the code below them ("// fetch the user", "# loop over the results"). Reviewers repeatedly have to ask for these to be removed.

A spec, plan, or task instruction asking for an explanatory comment does not override this rule: satisfy it with the one-sentence why, and put the fuller rationale in the PR description.

## No references to other code

Do not name other classes, functions, methods, callers, or call sites in docstrings or comments, and do not say what a consumer such as the UI does with a value, in those or in an API field description. A field that exists to control the UI, such as `order_weight`, is the exception. Examples of what to avoid:

- "Used by `FooService` to ..."
- "Called from `handle_request` after authentication"
- "See also `BarMapper.transform`"
- "Mirrors the behavior of `LegacyClient`"
- "may contain `{ends_at}`, which the UI shows as a date" in a backend model or an API field description: describe the data ("may contain the `{ends_at}` placeholder"), not what the frontend does with it

Why: code is renamed, moved, and deleted. These references rot silently and mislead readers. Well-named identifiers and grep make the relationships discoverable without the comment.

Acceptable exceptions:

- Stable public API contracts (e.g. a protocol/interface that other implementations must satisfy) — name the protocol, not its callers.
- A workaround that depends on a specific upstream library symbol — name the library function and version constraint. The exemption covers naming the symbol in a comment the code needs for another reason, such as one that explains a constant sized to a limit a library version fixes; it does not make a comment needed. A call that behaves the same on every version, such as one that passes its arguments by keyword, is not a workaround.
- The exception types a function raises — they are its contract, the same thing a `Raises:` section states, not a reference to other code.

## No work-item or spec IDs

Do not reference Jira tickets, GitHub issues, or spec-kit identifiers in docstrings, comments, or test names. Examples of what to avoid:

- `# Fixes INFP-556`
- `"""Implements FR-003: ..."""`
- `# T042: validate payload`
- `# See https://github.com/opsmill/infrahub/issues/9257`

Why: these belong in the commit message and PR description. In source, they become noise once the ticket is closed and the codebase has moved on.

Spec **vocabulary** goes the same way as spec IDs. A phrase coined in a spec ("the unsound package-directory floor") means nothing to a reader who never read that spec, and test names and docstrings are read by people who never will. Say what the code does in plain terms instead.

Where IDs *do* belong:

- Commit messages, PR titles/descriptions
- Changelog fragments under `changelog/`
- Spec/plan/tasks files under `dev/specs/`

## What good documentation looks like

- Comment the *why*, never the *what*: a constraint, an invariant, a workaround, a deliberate deviation from the obvious approach. Never paraphrase the line below it or restate the type signature.
- A docstring on a function other modules call states the contract in one line. An `Args`, `Returns` or `Raises` entry covers only what the signature does not already say.
- Stays silent by default. If code needs a comment to explain *what* it does, rename or extract until it doesn't. A comment that restates the code is worse than none — noise that rots the moment the code changes.
- When a why-comment is warranted, one sentence. If the why needs a paragraph, it belongs in the function's docstring or a `dev/knowledge/` page, not inline. Reviewers repeatedly ask for multi-line inline comments to be condensed.
- Don't narrate the approach *not* taken, and don't narrate the code's history. A paragraph on the alternative rejected, or the call deliberately avoided, belongs in the PR description; keep the line stating what the code does. A comment describes what the code does from now on, never what it used to do or why the old shape was wrong — sweep your additions for "used to", "no longer", "previously", "was rejected", "would have". A negative statement that is part of the contract stays — "this never raises", "does not commit the transaction", "not thread-safe".
- A fix gets no comment that explains why it was needed. Ask of every comment you add with a fix whether you would write it had the code always looked this way: keyword arguments, an added guard or a reordered call read the same either way, so their cause — the upstream release that changed a signature, the bug the fix closes — goes in the commit message, and a regression test, not a comment, keeps the fix from being undone. The sweep words above miss this case when the cause is told through a dependency's history, as in this example:

```python
# ❌ Bad: explains why the call changed, which only a reader of the diff needs
# Pass every argument by name: the library inserted a parameter before `middleware`
# in 3.2.10, which shifts any positional argument after it.
result = execute(schema=schema, document=document, middleware=middleware)

# ✅ Good: the keyword arguments need no comment; the commit message records the upstream change
result = execute(schema=schema, document=document, middleware=middleware)
```
