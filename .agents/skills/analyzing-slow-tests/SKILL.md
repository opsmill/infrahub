---
name: analyzing-slow-tests
description: >-
  Finds the tests that take the most CI time, the new expensive tests and the tests that became slower,
  and proposes the fixes that save the most. TRIGGER when: the user asks which tests are
  slow or expensive, why CI became slower or what to fix to make it cheaper, or starts a recurring
  slow-test analysis. DO NOT TRIGGER when: fixing one slow test or test timeout that is already known;
  finding tests that fail intermittently → analyzing-ci-flakiness; measuring how fast the product is.
argument-hint: "[days] [file], e.g. `7 file`. days: length of the window for this run. file: deliver the proposal without asking"
allowed-tools:
  - Bash(python3 .agents/skills/analyzing-slow-tests/scripts/collect.py:*)
  - Bash(gh pr list:*)
  - Bash(gh run list:*)
  - Bash(gh run view:*)
  - Bash(git log:*)
compatibility: The script requires Python 3.11 or later (stdlib only) and the gh CLI, and reads GitHub Actions logs of pytest. Codecov is an optional second source, for public repositories. Writes a cache under ~/ci-cache.
metadata:
  version: 0.1.0
  author: OpsMill
---

# Analyzing slow tests

Find the few changes that save the most CI time, and describe them so that a person or an agent can make them.
A run that proposes nothing is a normal result. The skill covers the time of tests, and not the time that CI
spends on installation, linters or waiting for a machine.

## The frame for Infrahub

The frame decides which numbers matter, so it is set before any data is read. To use this skill in another
project, change this section.

- **Question:** which backend tests should the platform-health agent make cheaper next?
- **Tests:** the component, functional, integration and Docker integration tests, in the `ci.yml` runs that a push
  to `develop` starts. The unit, E2E and benchmark jobs are left out. The script cannot read the logs of the E2E
  jobs.
- **Period:** the last 7 days, compared with the runs before them.
- **Smallest saving worth a proposal:** 5 machine minutes per CI run, about 3% of the 182 minutes that these jobs
  take.
- **Guides:** `dev/guides/backend/choosing-tests.md`, `dev/guidelines/backend/testing.md` and
  `dev/guides/backend/investigating-test-timeouts.md`.
- **Where the proposal goes:** one Tech Debt card in the Jira project INBOX, filed with the
  `create-jira-platform-health` skill.
  - Labels: `tdh`, `slow-tests`, `tdh-src-codebase`, `tdh-repo-infrahub`, `tdh-fp-slow-tests-<year>-w<week>`, and
    the effort, value and fit labels that match the fixes. The agent that takes these cards leaves out
    `tdh-effort-l`, `tdh-value-low` and `tdh-fit-low`, so shorten a list that needs a large effort.
  - Earlier proposals: `project = INBOX AND (labels = "slow-tests" OR text ~ "component tests" OR text ~ "slow tests")`

This command reads the times of these tests:

```bash
python3 .agents/skills/analyzing-slow-tests/scripts/collect.py --repo opsmill/infrahub --branch develop --workflow ci.yml --jobs '^(backend-tests-(component|functional|integration)|backend-docker-integration)\b'
```

## Limits

- Change no code and open no pull request.
- Never list the removal of a scenario or an assertion as a fix. Put it under *Needs a decision* in the report.
  Joining two tests that build the same scenario is a fix when every assertion stays.
- When a test is slow because the product is slow, report a product finding, not a fix.

## 1. Tell the user the frame

Before you collect data, tell the user the frame in a few lines: the question, the tests that are in and out, the
period, the smallest saving and where the result goes. Continue without waiting for an answer.

When the request needs other tests or another period, change the frame for this run only, and say what you
changed. When the question is how long people wait for CI, and not what CI costs, read only the jobs that decide
when the run ends: the longest chain of jobs that wait for each other.

## 2. Collect the test times

Run the command of the frame after you sent the summary.

A number in the arguments of this skill replaces the 7 days: add `--days <number>`. The script reads the newest
passed runs of each test job in the window, and of the same jobs before it. It prints a JSON report:

- `warnings`: data that is missing, or counted for one job only. Repeat them in your report, and give a number
  when many files have the same warning. Missing tests and empty lists are not an improvement, and missing
  earlier tests make `new_tests` too large. A job that is left out because the script cannot read its log is not
  covered: name it with the tests that your answer covers.
- `suites`: machine minutes per CI run, now and before, and the minutes of the new and the removed tests
- `new_tests`: tests that did not run before the window, added up per file. A renamed or moved test counts as
  new and as removed.
- `slower_files`: files whose fastest run is now slower than their slowest run before, over the tests that both
  periods ran
- `slowest_files`: files that take the most time, with their three slowest tests

How to read the numbers:

- They are **machine** seconds: worker time divided by the `workers` of the job. Do not divide again.
- `first_test_seconds` adds up the first test of each class, or of the file for tests outside a class. It
  contains most of the setup. `null` means unknown.
- A service that starts with the first test that needs it can move that time to another test. When only one
  test of a file became slower, look in `~/ci-cache/<owner>-<name>/test-times/<date>-tests.json` for a test that
  became faster by about the same amount. When there is one, no test became slower.
- Cancelled runs are not read, and `warnings` does not name them.
- When `new_tests` and `slower_files` are `null`, there are no earlier runs: report only the slowest files.

**Codecov is the second source.** The script reads its times for the same tests and the same runs:

- `codecov_machine_seconds`: the time that pytest measured for the tests of the file, with setup and teardown. Use
  it in place of `machine_seconds`, also in the estimate and the proposal, because the logs charge a pause of the
  CI worker to a test. The script already sorts by it, and `slowest_tests` and `first_test_seconds` come from it
  too.
- `became_slower_in`: the commits between the last run with the old time and the first run with the new time.
  `git log --oneline <became_slower_in>` lists them after a `git fetch`. When the time did not move from another
  test, look for the cause in them first.
- `null`: Codecov does not have the time, so use the time from the logs. `suites`, `previous_machine_seconds`,
  `slower_tests` and `<date>-tests.json` always come from the logs, so compare `previous_machine_seconds` only with
  `machine_seconds`.
- `warnings` names the runs without Codecov times, and the files that became slower only in the logs. Those files are
  not in `slower_files`: propose nothing for them.

When the request asks only for a list or for numbers, answer it now and stop.

## 3. Choose the files to read

Read the newest earlier `<date>-report.md` in the cache directory, when there is one. Its fixes that nobody
made yet count for this run too.

Then take the 5 most expensive files of each list: `new_tests`, `slower_files` and `slowest_files`. Replace a
file with the next one of its list when someone already handles it:

- **An open pull request makes the file cheaper or rewrites it.** A pull request that only adds tests, or that
  had no update for 30 days, does not count. This lists the open pull requests per test file, with at most 100
  files of each pull request:

  ```bash
  gh pr list --repo <repo> --state open --limit 500 --json number,updatedAt,files \
    --jq '.[] | "#\(.number) \(.updatedAt[:10])" as $pr
      | .files[].path | select(startswith("<test directory>/")) | "\(.) \($pr)"'
  ```

- **An earlier proposal lists it, or someone declined the fix.** Search for earlier proposals as the
  frame says, closed ones included. A file whose fix was merged can come back when it is slow again.

Name in the report each open pull request that changes shared fixtures or helpers, because the estimates below
do not include its effect.

## 4. Find the cause of the time

Read the guides of the frame first, because they name the helpers and the rules that a fix must use. Then read
each test, its fixtures and its base classes, and look for these causes:

| Cause | Fix |
|---|---|
| Waits for a real timeout, retry or polling interval | Control the state or the clock, and keep one test for the real limit |
| Loads or saves more data than the test reads | Load only what the test reads |
| Repeats the same setup for each test, class or file | Share the setup between tests that do not change it |
| Runs a full scenario for each combination of a decision | Test the combinations where the decision is made, and keep one scenario per outcome |
| Uses a database or a service for code that runs in memory | Test the code without it |
| Starts an application or a container that no test in the group uses | Start it only for the tests that use it |
| Builds the same scenario in two tests that check different things | Join them and keep every assertion |

A cause that you only read in the code is a guess. Run the five files with the largest expected saving locally,
one at a time, with the time of each fixture or setup step. Use the code of the frame's branch, in a separate
worktree when the checkout is on another commit. Mark every other cause as *not measured*.

Leave a file out when its time is the work that its assertions need. Many slow files are like that.

## 5. Estimate the saving

Estimate each fix in machine seconds per CI run:

- Multiply the time that the fix removes from one test by the number of tests it applies to, and by the number
  of jobs that run the same tests. Divide a time that you measured locally by the `workers` of the job.
- The saving of a file in one job cannot be more than its time in the report.
- When two fixes remove the same work, count it once.

Keep at most 10 fixes, those with the best saving for their effort. **When they save less than
the smallest saving of the frame together, write no proposal.** List them in the report, so that a later run can add to
them.

## 6. Write the proposal

```markdown
Title: Make the slowest tests cheaper (<date>)

<machine minutes per CI run now and before the window, and the total estimated saving>

1. `<file>` (<machine seconds> now, about <machine seconds> less)
   - Cause: <what takes the time, with file:line> (<measured locally | not measured>)
   - Fix: <the change, and the existing helper it uses>
   - Keep: <the behavior that the assertions must still check>

Done when:
- Every listed fix is made, or the pull request says why it was left out.
- No scenario or assertion is removed, and no product code changes.
- The pull request compares the CI time of the changed files with and without the change.
```

1. **An earlier proposal is not done yet:** deliver nothing. Name that proposal in the report.
2. **The arguments contain `file`:** deliver it as the frame says.
3. **Otherwise:** show it to the user and ask whether to deliver it.

## 7. Report

Write the report to `~/ci-cache/<owner>-<name>/test-times/<date>-report.md` and give it to the user, one page at
most, in this order:

1. The answer to the question of the frame, and the tests and the period it covers.
2. Machine minutes per CI run of each suite: now, before, and the minutes of the new and the removed tests.
   New minutes minus removed minutes are real growth, because the subtraction takes out renamed tests. CI
   machines often differ by 10% to 30%, so call the rest *no clear change* when it is smaller than that.
3. The files that added the most time, with the pull request that added them (`git log`), and the slower files
   with the commits in `became_slower_in`.
4. The proposal, or the reason why there is none, and every fix found with its estimated saving.
5. *Needs a decision*: scenarios or assertions that a person could remove, and what is then no longer checked.
6. Product findings: slow product code that a test showed, with the measurement.
7. The `warnings` of the script, and what you did not measure.
