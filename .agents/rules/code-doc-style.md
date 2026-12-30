# Code documentation style

Applies to docstrings, comments, and any inline documentation in source files — Python and TypeScript alike.

- Never leave a comment that narrates the change or the code's history, or restates the code below it. Check each comment you add with a fix: if you would not write it had the code always looked this way (why the old call broke, which upstream release changed a signature), it belongs in the commit message.
- Do not name other classes, functions, methods, callers, call sites, or what a consumer such as the UI does with a value in a docstring, a comment or an API field description (unless the field exists to control the UI, such as `order_weight`); only a stable protocol, an upstream library symbol a workaround depends on (named with its version constraint), and the exceptions a function raises are exempt.
- Do not reference Jira tickets, GitHub issues, spec-kit IDs, or spec vocabulary in docstrings, comments, or test names.
- Comment the *why* (a constraint, an invariant, a workaround), never the *what*, and keep a why-comment to one sentence.
- A spec, plan, or task asking for an explanatory comment does not override the one-sentence why rule; put the fuller rationale in the PR description.

Full reference: `dev/guidelines/code-doc-style.md`
