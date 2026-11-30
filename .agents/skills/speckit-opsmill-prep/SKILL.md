---
name: speckit-opsmill-prep
description: Prepare a feature for implementation — specify, plan, critique, tasks, alignment check — by running the opsmill-prep workflow. Stops before implementation.
compatibility: Requires spec-kit project structure with .specify/ directory
metadata:
  author: opsmill
  source: opsmill:commands/prep.md
  version: 1.5.3
user-invocable: true
disable-model-invocation: false
---

## User Input

```text
$ARGUMENTS
```

You **MUST** consider the user input before proceeding (if not empty).

## Outline

The `opsmill-prep` workflow holds the preparation logic: its phases, their order, and when a phase is repeated and how often. Read it in `.specify/workflows/opsmill-prep/workflow.yml`.

This command only **starts that workflow, follows it, and reports its result**. Do not run the phases yourself, and do not write or correct the spec artifacts: each phase runs as its own agent process, started by Spec Kit.

### 1. Check that the workflow can run

Run from the repository root:

```bash
specify workflow info opsmill-prep
```

If it fails, stop and tell the user to install a bundle: `specify bundle install opsmill-sdd`, or `specify bundle install opsmill-jira` in a repo that tracks its work in Jira. `opsmill-jira` includes `opsmill-sdd`, so a repo installs only one of them.

### 2. Start the workflow

The workflow takes the user input as its `spec` input, verbatim.

1. Write the user input, verbatim, to a file **outside the repository**: in your scratchpad directory when you have one, otherwise in the system temporary directory. The workflow commits after each phase, and a file inside the repository would end up in those commits.
2. Start the workflow from the repository root, with the path of that file:

   ```bash
   specify workflow run opsmill-prep -i "spec=$(cat <path of the request file>)"
   ```

   Start it as a **background** shell command: a run takes several minutes, more than a foreground command may take. Do not redirect its output into the repository: a file in the working tree stops the run at its clean-tree check, or ends up in the commit of a phase. Leave it in the output file that the harness keeps for a background command, or write it to your scratchpad directory or the system temporary directory.

Each phase is a separate agent process, which does not inherit the approvals of this session. It can use only the tools allowed beforehand: in the `permissions.allow` list of the Claude Code settings (`.claude/settings.json` or `.claude/settings.local.json` of the repo, or `~/.claude/settings.json`), or in `SPECKIT_INTEGRATION_CLAUDE_EXTRA_ARGS`, for example `--allowedTools Read Edit Write Glob Grep Skill Task TodoWrite 'Bash(git add:*)' 'Bash(git commit:*)' 'Bash(git rm:*)' 'Bash(git status:*)' 'Bash(git diff:*)' 'Bash(git log:*)' 'Bash(git show:*)' 'Bash(git rev-parse:*)' 'Bash(git restore:*)' 'Bash(git clean:*)' 'Bash(git checkout:*)'` plus the commands that run the repo's tests. These are the git commands that the phases run; leave out `git push`, which no phase needs. The opsmill-speckit README lists what the phases need. A phase that is refused a tool reports it and the run fails.

### 3. Follow the run

The command prints one line when a step starts, such as `▸ [plan] speckit.plan …`, and a `Status:` line when the run ends. Between them, it prints the text that each phase wrote.

Watch the output of the command for the lines that match this pattern, and for nothing else:

```text
▸ \[([a-z-]+:)*(specify|realign|plan|plan-after-realign|replan|critique|tasks|align)(:[0-9]+)?\]|^Status:
```

In Claude Code, that is the `Monitor` tool on the output file of the background command, with `grep -E --line-buffered` and this pattern. Do not add words such as `error` or `failed` to the pattern: the phases write them in their own text, and each match would interrupt you for nothing.

In Claude Code, give the `Monitor` the longest duration it accepts, 30 minutes (`timeout_ms: 1800000`): in a session in the default permission mode, the user approves each watch that you start. The watch can still end before the run does. Start it again without reporting a phase twice or missing one: list the matching lines that the file already holds with `grep -nE '<pattern>' <output file>`, report those that you have not reported yet, then watch `tail -n +<line number of the last match plus 1> -f <output file>` with the same `grep`. Tell the user in one short line that the watch restarted, since they may be asked to approve it.

In a session that ends as soon as you stop, such as a `claude -p` session, a watch cannot wake you: the session ends when you wait for it, and the background run ends with it. There, wait in the foreground instead: run `until grep -q '^Status:' <output file>; do sleep 20; done` as a foreground command with the longest timeout it accepts, and run it again each time it times out. When it returns, report the phases from `grep -nE '<pattern>' <output file>`, then go to step 4.

Each line that the pattern lets through, except the `Status:` line, is the start of a phase. Tell the user which phase started, in one short line:

| Step in the output | Phase |
|---|---|
| `specify` | Writing the spec |
| `realign` | Correcting the spec after the alignment check found drift (a remediation pass) |
| `plan` | Planning |
| `plan-after-realign` | Updating the plan to match the corrected spec, in a remediation pass |
| `replan` | Reworking the plan after a `RETHINK` critique |
| `critique` | Critique of the spec and the plan |
| `tasks` | Generating the tasks |
| `align` | Checking the spec against the request |

A step of a repeated pass carries the pass number, for example `design:critique:1` for the second critique.

**When the `Status:` line arrives, stop the watch first**, so that it sends you nothing after the report. Then go to step 4, and write the report once.

### 4. Report the result

Read the result of the run:

```bash
python3 .specify/extensions/opsmill/scripts/python/workflow_result.py
```

It prints the status of the run, how many times each phase started, the verdict line of each critique and alignment check, and the reason of a run that stopped.

It also prints one `coverage:` line for each quality gate that ran. A line that does not say `full` reports a critique or a review of reduced coverage, with the command that installs the full one: copy that line as it is, as the first line of your summary.

- **`completed`**: the spec is ready to implement, with the critique coverage and the alignment verdict that the result gives.
- **`failed`, with a `BLOCKED:` line**: the workflow reached one of its limits, the working tree had uncommitted changes, the alignment check could not read the PRD that the request points to, the critique or the alignment phase printed no verdict line, or the alignment phase wrote no `alignment-check.md`. Quote that line.
- **`failed`, without a `BLOCKED:` line**: a phase could not complete. Name the step and quote the error. The result gives only an exit code for an agent phase, such as `Command exited with code 1`: read the end of the output file of the background command, above the `Status:` line, and quote the error that the phase printed there.

The last `CRITIQUE_VERDICT` line and the last `ALIGNMENT` line are the final verdicts.

Then give a brief summary, from the files of the feature directory recorded in `.specify/feature.json`:

- Feature name and spec directory
- Number of tasks in `tasks.md`
- The `coverage: critique` line of the result, and the findings that were addressed
- The alignment verdict, its source, and the number of remediation passes
- The number of plan and critique passes

**Machine-readable status line (REQUIRED).** The **final line** of your output MUST be exactly:

`STATUS: <READY|BLOCKED> | SPEC_DIR: <absolute spec-dir path> | CRITIQUE: <extension|fallback|none|n/a> | REASON: <short reason or n/a>`

- `STATUS: READY` — the workflow completed: no critique asked for a rethink, and the alignment check found no significant drift. Only in this state is the spec safe to implement. `READY` does not say that a critique ran or that the alignment check ran: `CRITIQUE` and the `coverage: critique` line give the critique that ran (`none` when none ran), and an alignment verdict of `SKIPPED` means that the spec was not checked against a PRD. Name both in the summary when they apply.
- `STATUS: BLOCKED` — the workflow stopped on one of its limits, on uncommitted changes, on a PRD that the alignment check could not read, on a critique or alignment phase that printed no verdict line, or on an alignment phase that wrote no `alignment-check.md`, or a phase could not complete. This is the failure signal for a script or an agent that reads this output.
- `SPEC_DIR` MUST be the absolute path to the spec directory.
- `CRITIQUE` is the mode on the last `CRITIQUE_VERDICT` line. Use `n/a` only when the run stopped before the critique.

Keep this as the literal last line, unwrapped.

Do **not** proceed to implementation, review, or extraction. The user runs those when ready.