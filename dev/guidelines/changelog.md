# Changelog fragments

> Part of: `dev/guidelines/` | Related: [Git Workflow](git-workflow.md),
> [Pull Request Descriptions](pull-requests.md)

Infrahub's own rules for changelog fragments. The `opsmill-product-creating-changelog-entries` skill
covers what every towncrier project shares: how to run `towncrier create`, where the fragment goes
and how to write the message. The [changelog guide](../../docs/docs/development/changelog.mdx) lists the
fragment types. Where either differs from this file, this file wins.

## When a change gets a fragment

Add a fragment for any change a user can see, unless the team has decided that the change does not
need one. Three cases need more care:

- **An input that Infrahub now refuses**: when a change makes Infrahub refuse an input that released
  versions accept, also as a side effect of a feature, add a `changed` fragment that names the
  refused input and what the user does instead
- **An unreleased feature**: a fix or follow-up to a feature that has not shipped in any release gets
  no fragment. The feature's own `added` fragment already covers everything a user will ever see
- **A stacked PR series**: only the top PR has the fragment. A fragment on each PR renders as a
  separate entry for the same issue and describes a surface the later PRs change again. State the
  deliberate skip in the intermediate PR's checklist instead of leaving the box silently unticked

Use `housekeeping` only for internal work a user could still notice, such as a new base Python
version in the container image. A change with no user-facing effect at all (a CI configuration
change, an internal type annotation, a behavior-preserving refactor, a lint or type-checker config
cleanup that touches no source code, cleanup of internal docs or spec scaffolding) gets no fragment.
When it is unclear whether a change is user-facing, ask instead of adding one by default.

A dependency-version bump is `changed`, or `security` when it fixes a published vulnerability. It is
never `housekeeping`.

A change in `python_sdk/` gets its fragment in `python_sdk/changelog/`: the SDK is a separate
repository with its own towncrier configuration.

On a feature branch spanning multiple PRs, list `changelog/` before you create a fragment: numbered
and `+`-prefixed fragments all render into the changelog. If a fragment already describes the same
user-visible change, extend or reconcile it instead of adding an overlapping one.

## File name

The name is `<issue number>.<type>.md`, or `+<slug>.<type>.md` when the release note should not link
an issue. Towncrier does not pick up a file without the type segment.

Everything before the type becomes a GitHub issue link unless it starts with `+`:

```text
✅ 1234.fixed.md                      links to issue 1234
✅ +csv-preview-line-breaks.fixed.md  no link
❌ 1234-short-slug.fixed.md           links to issue "1234-short-slug", which does not exist
❌ IFC-2747.fixed.md                  links to issue "IFC-2747", which does not exist
```

- Use an issue number only when the release note should link that GitHub issue. A change merely related
  to an issue — a follow-up, a separate fix found along the way — takes a `+` slug
- Describe the change in the slug. The slug never appears in the output, so a ticket ID in it is valid
  but has no effect, and a `+` name without one needs no fix
- Run `uv run towncrier build --draft` to check the rendered link when unsure

## Message

- **Claim only what the code does**: read the code path, not the PR title. "Fixed a slow update of a
  Profile with many objects" promises a speedup for every such update; if the fix engages only when
  the update omits the relationship fields, say so. The same goes for guarantees ("never serves",
  "also deletes"): qualify or drop any claim the code does not enforce
- **Use Infrahub's terms**: a populated instance is an "object", not a "node". Follow *Infrahub
  Terminology* in `docs/AGENTS.md`
- **Keep it to one sentence**, plus the credit sentence below when it applies

## Crediting external contributors

End the fragment with a credit sentence for every external contributor who wrote part of the
change, including when a maintainer took over their pull request and finished it in a new one.
The release notes are where contributors get public credit for their work.

Before writing the fragment, list the people who wrote part of the change:

- The author of the current PR.
- The author of any PR whose work the current one keeps, as its description states it ("Supersedes
  #N", "takes over #N", "keeps the commit from #N"). Follow the same links from that PR in turn. A
  PR that the description only mentions, or that merged on its own, is not one of them.
- The authors of the commits of these PRs, and the people in their `Co-authored-by` trailers.
  `gh api repos/<owner>/<repo>/pulls/<PR>/commits --paginate` returns each commit with its author
  login (`null` when the email has no GitHub account), its message and its parents. It stops at 250
  commits: when `gh api repos/<owner>/<repo>/pulls/<PR> --jq .commits` reports more, fetch the PR
  with `git fetch origin pull/<PR>/head`, list its commits with `git log <base>..FETCH_HEAD`, and
  read each author's login with `gh api repos/<owner>/<repo>/commits/<sha> --jq .author.login`.

Leave out:

- Bots: a login ending in `[bot]`, or shown as `app/<name>` by `gh pr view`.
- AI assistants: a `Co-authored-by` trailer with a `noreply@anthropic.com` address.
- Authors of merge commits, which bring in the base branch rather than part of the change.
- A commit author with no GitHub account, unless the PR description names that person.

Then check each remaining login against the organization that owns the repository:

```bash
gh api -i orgs/<org>/members/<login> 2>/dev/null | head -1
```

`204` means a member and `404` means external. Any other status, or no output, is an API error
such as expired credentials or a rate limit: stop and ask instead of counting the login as external.

Run the check on your own login first. When it does not report `204`, your token cannot see the
private members of the organization and every login reports `404`: ask who is external instead.
Do not use the `author_association` of a pull request: GitHub reports `CONTRIBUTOR` for an
organization member whose membership is private, depending on who asks.

Credit the contributor's own PR, not the takeover PR, so the link points to their work:

```text
✅ Fixed CSV previews splitting a quoted cell that contains a line break into several rows. Contributed by @<login> in [#<N>](https://github.com/<owner>/<repo>/pull/<N>).
✅ Added ... Contributed by @<login-1> in [#<N1>](https://github.com/<owner>/<repo>/pull/<N1>) and @<login-2> in [#<N2>](https://github.com/<owner>/<repo>/pull/<N2>).
❌ Fixed CSV previews splitting a quoted cell that contains a line break into several rows.   (PR that supersedes an external PR, no credit)
```

When the PR description or the commits leave it unclear whether an external contributor wrote part
of the change, ask instead of leaving the credit out.
