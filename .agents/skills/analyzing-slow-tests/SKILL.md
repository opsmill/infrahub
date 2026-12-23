---
name: analyzing-slow-tests
description: >-
  Finds the backend tests that take the most CI time, the new expensive tests and the tests that became
  slower, and puts the best fixes on one Engineering Inbox card. TRIGGER when: the user asks which
  backend tests are slow or expensive, why backend CI became slower or what to fix to make it cheaper,
  or starts the weekly slow-test analysis. DO NOT TRIGGER when: fixing one known slow test or a test
  timeout → dev/guides/backend/investigating-test-timeouts.md; finding tests that fail
  intermittently → analyzing-ci-flakiness; measuring a product query →
  dev/guides/backend/writing-benchmarks.md.
argument-hint: "[days] [file] (default: 7 days, show the card without filing it), e.g. `7 file`"
allowed-tools:
  - Bash(python3 .agents/skills/analyzing-slow-tests/scripts/collect.py:*)
  - Bash(git fetch origin develop)
  - Bash(git log origin/develop:*)
  - Bash(gh pr list:*)
compatibility: Requires the gh CLI authenticated against the repository, and Python 3.11 or later (stdlib only). Writes a cache under ~/ci-cache. Filing a card requires the create-jira-platform-health skill; confirming a cause locally requires Docker.
metadata:
  version: 0.1.0
  author: OpsMill
---

# Analyzing slow tests

Find the few changes that save the most backend CI time, and describe them on one card that an agent
or a person can work from. A week without a card is a normal result.

## Limits

- Change no code and open no pull request. The person or agent that takes the card does that.
- Never list the removal of a scenario or an assertion as a fix. Put it under *Needs a decision* in the
  report, with what the suite would no longer check. Joining two tests that build the same scenario is
  a fix when every assertion stays.
- Keep changes to product code off the card. When a test is slow because the product is slow, report
  it as a product finding.

## 1. Collect the test times

The report describes `develop`, so read the code of `origin/develop`, not of an older checkout. A number in
the arguments is the length of the window in days. Without one, use 7.

```bash
git fetch origin develop
python3 .agents/skills/analyzing-slow-tests/scripts/collect.py --days 7
```

The script reads the newest passed runs of each backend test job on `develop`, and of the same jobs before
the window. It prints a JSON report:

- `warnings`: data that is missing from the report, such as a job that did not pass. Repeat them in your
  report, and do not read a missing test or an empty list as an improvement.
- `suites`: machine minutes per CI run, now and before, and the minutes of the new and the removed tests
- `new_tests`: tests that did not run before the window, added up per file. A renamed or moved test
  counts as new and as removed.
- `slower_files`: files whose fastest run is now slower than their slowest run before, with the tests that
  became slower. Only tests that ran in both periods count.
- `slowest_files`: files that take the most time, with their three slowest tests

It also saves the time of every test, now and before, in
`~/ci-cache/opsmill-infrahub/test-times/<date>-tests.json`.

How to read the numbers:

- They are **machine** seconds: worker time divided by the `workers` of the job. Do not divide again.
- `first_test_seconds` adds up the first test of each class, or of the file for tests outside a class. It
  contains most of the setup. The first test of each worker is left out, because its time also contains
  the start of the containers. `null` means that no other first test is left.
- Prefect and Redis start later, with the first test that needs them, and that test can change from run to
  run. When only one test of a file became slower, look in the saved times for a test of the same suite
  that became faster by about the same amount. When there is one, the start moved, and no test became slower.
- When a class gets a new first test, the setup of the class counts as time of a new test.
- The script does not read cancelled runs. GitHub also marks a run as cancelled when one of its jobs reaches
  its time limit, so `warnings` does not name such a job.
- The unit tests and the E2E tests are not in the report.

When the script finds no passed job, stop and report that. When `new_tests` and `slower_files` are
`null`, it found no earlier runs, so report only the slowest files.

## 2. Choose the files to read

First read the newest earlier report in `~/ci-cache/opsmill-infrahub/test-times/` (`<date>-report.md`), when
there is one. Its fixes that nobody made yet count for this week too.

Then take the 5 most expensive files of each list: `new_tests`, `slower_files` and `slowest_files`. Replace a
file with the next one of its list when someone already handles it:

- **An open pull request makes the file cheaper or rewrites it.** A pull request that only adds tests, or
  that had no update for 30 days, does not count. List the test files of the open pull requests:

  ```bash
  gh pr list --state open --limit 500 --json number,updatedAt,changedFiles,files \
    --jq '.[] | "#\(.number) \(.updatedAt[:10])" as $pr
      | (select(.changedFiles > 100) | "INCOMPLETE \($pr)"),
        (.files[].path | select(startswith("backend/tests/")) | "\(.) \($pr)")'
  ```

  This list has at most 100 files of each pull request. For each line that starts with `INCOMPLETE`, get
  the full list:

  ```bash
  gh api --paginate "repos/opsmill/infrahub/pulls/<number>/files?per_page=100" --jq '.[].filename'
  ```

- **An open card lists it, or someone declined the fix.** Search Jira, in every status, for
  `project = INBOX AND (labels = "slow-tests" OR text ~ "component tests" OR text ~ "slow tests")`. When a card
  was closed without a merged pull request, read its last comments for the reason. A file whose fix was
  merged can come back when it is slow again.

An open pull request that changes a `conftest.py` or `backend/tests/helpers/` can make many other files
cheaper. Name it in the report, because the estimates below do not include its effect.

## 3. Find the cause of the time

Read the test, its fixtures and its base classes. Then look for these causes:

| Cause | Fix |
|---|---|
| Waits for a real limit, such as a missing Redis or a lock that the test holds | [Do not wait for a state that the test controls](../../../dev/guides/backend/choosing-tests.md#keep-a-component-test-cheap) |
| Saves the core schema to read a few kinds | [Save only the kinds that the test reads](../../../dev/guides/backend/choosing-tests.md#keep-a-component-test-cheap) |
| Repeats the same schema and data load for each test, class or file | [Share one schema and data load across a class](../../../dev/guidelines/backend/testing.md#share-one-schema-and-data-load-across-a-class) |
| Merges a branch for each combination of a decision | [Merge a branch only to test the merge](../../../dev/guides/backend/choosing-tests.md#keep-a-component-test-cheap) |
| Uses a database for code that runs in memory | [Choose unit or component coverage](../../../dev/guides/backend/choosing-tests.md#choose-unit-or-component-coverage) |
| Starts the application although no test in the class uses it | [Start the application only for a test that uses it](../../../dev/guides/backend/choosing-tests.md#keep-a-component-test-cheap) |
| Builds the same scenario in two tests that check different things | [Join them and keep every assertion](../../../dev/guides/backend/choosing-tests.md#review-overlapping-tests) |
| Starts one Docker stack per class in `integration_docker/` | Share a stack between classes whose schemas do not clash |

A cause that you only read in the code is a guess. For the five component test files with the largest
expected saving, run the file locally with the
[fixture timing plugin](../../../dev/guides/backend/investigating-test-timeouts.md#time-each-fixture), one file at a
time, and not while the computer is busy. Mark every other cause as *not measured*, also in the other suites.

Measure the code of `origin/develop`. When the checkout is on another commit, measure in a separate worktree
and remove it afterwards:

```bash
git worktree add --detach <directory> origin/develop
cd <directory> && git submodule update --init python_sdk && uv sync --all-groups
```

Leave a file out when its time is the work that its assertions need. Many slow files are like that.

## 4. Estimate the saving

Read [Avoid wrong conclusions about a saving](../../../dev/guides/backend/investigating-test-timeouts.md#avoid-wrong-conclusions-about-a-saving)
first. Then estimate each fix in machine seconds per CI run:

- Multiply the time that the fix removes from one test by the number of tests it applies to. Divide a
  time that you measured locally by the `workers` of the job.
- The saving of a file cannot be more than its `machine_seconds`.
- When two fixes remove the same work, count it once.

Keep at most 10 fixes, those with the best saving for their effort. **When they save less than 5 machine
minutes per CI run together, write no card.** List them in the report, so that a later week can add to
them.

## 5. Write the card

Use this structure:

```markdown
Title: Make the slowest backend tests cheaper (<year>, week <week>)

### Overview
<machine minutes per CI run now and before the window, and the total estimated saving>

### Suggested solution
1. `<file>` (<machine seconds> now, about <machine seconds> less)
   - Cause: <what takes the time, with file:line> (<measured locally | not measured>)
   - Fix: <the change, and the existing helper or class it uses>
   - Keep: <the behavior that the assertions must still check>

Done when:
- Every listed fix is made, or the pull request says why it was left out.
- No scenario or assertion is removed, and no product code changes.
- The pull request compares the CI time of the changed files with and without the change, as described
  in dev/guides/backend/investigating-test-timeouts.md under "Verify the result".
```

Then decide whether to file it:

1. **An earlier `slow-tests` card is not done yet:** file nothing. Name that card in the report.
2. **The arguments contain `file`:** file the card with the `create-jira-platform-health` skill, which adds the
   rest of its own format.
   - Use the labels `tdh`, `slow-tests`, `tdh-src-codebase`, `tdh-repo-infrahub` and
     `tdh-fp-slow-tests-<year>-w<week>`.
   - Add the effort, value and fit labels that match the fixes. The agent that works on these cards leaves
     out `tdh-effort-l`, `tdh-value-low` and `tdh-fit-low`, so shorten a list that needs a large effort.
3. **Otherwise:** show the card to the user and ask whether to file it. When the
   `create-jira-platform-health` skill is not installed, give the user the text to file.

## 6. Report

Write the report to `~/ci-cache/opsmill-infrahub/test-times/<date>-report.md` and give it to the user. Use one
page at most, in this order:

1. Machine minutes per CI run of each suite: now, before, and the minutes of the new and the removed tests.
   - New minutes minus removed minutes are real growth. The subtraction takes out renamed tests.
   - CI machines differ by 10% to 30%, so call the rest *no clear change* when it is smaller than that.
2. The files that added the most time, with the pull request that added them
   (`git log origin/develop --oneline -- <file>`).
3. The card, or the reason why there is none, and every fix found with its estimated saving.
4. *Needs a decision*: scenarios or assertions that a person could remove, and what the suite would no longer
   check.
5. Product findings: slow product code that a test showed, with the measurement.
6. The `warnings` of the script, and what you did not measure.
