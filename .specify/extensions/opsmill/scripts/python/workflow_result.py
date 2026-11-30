#!/usr/bin/env python3
"""Print the result of a Spec Kit workflow run, for the command that started it.

Usage: workflow_result.py [RUN_ID]    (default: the most recent run of the project)

It prints the status of the run, how many times each agent phase started, the
verdict line that each phase ended with, the coverage of the critique and of
the review, and the reason of a run that stopped.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

RUNS = Path(".specify/workflows/runs")
WORKFLOWS = Path(".specify/workflows")
# A line such as `ALIGNMENT: ALIGNED` or `STATUS: DONE | SPEC_DIR: ...`.
VERDICT = re.compile(r"^[A-Z][A-Z_]*: \S")
# What a stop step of a workflow prints before it ends the run, as its output
# records it: up to the end of the line, which may quote an input such as a
# spec directory.
PRINTED = re.compile(r"\b(?:BLOCKED|INCOMPLETE): [^\n]*")
# The same message as the workflow file writes it, between shell quotes.
STOP = re.compile(r"\b(?:BLOCKED|INCOMPLETE): [^'\"\n]*")
# The phases whose output the workflow reads for a verdict. Spec Kit does not
# print the output of these steps, so the result quotes its end when it holds
# no verdict line.
VERDICT_STEPS = ("critique", "align", "report")
# For each quality gate: the verdict line that holds its mode, the modes that
# give a full check, and how to get a full check.
GATES = {
    "critique": (
        re.compile(r"CRITIQUE_VERDICT: .*\bCRITIQUE: ([a-z/]+)"),
        ("extension",),
        "install the critique extension: specify bundle install opsmill-sdd",
    ),
    "review": (
        re.compile(r"STATUS: .*\bREVIEW: ([a-z/]+)"),
        ("plugin", "command"),
        (
            "install the review plugin in Claude Code: "
            "/plugin install pr-review-toolkit@claude-plugins-official"
        ),
    ),
}
REDUCED = {
    "fallback": "REDUCED (fallback): a built-in {gate} of reduced depth ran",
    "none": "NONE: no {gate} ran",
}
# The critique phase reports `fallback` or `none` also when the extension is
# installed but could not run, for example because Claude Code refused a tool.
NOT_RUN = (
    "the {gate} {kind} is installed but did not run; "
    "the output of the {gate} phase says why, often a tool that Claude Code refused"
)
KINDS = {"critique": "extension", "review": "plugin"}
REVIEW_PLUGIN = "pr-review-toolkit@"
# The Claude Code settings that can enable a plugin, from the most local.
SETTINGS = (
    Path(".claude/settings.local.json"),
    Path(".claude/settings.json"),
    Path.home() / ".claude" / "settings.json",
)


def plugin_enabled(prefix: str) -> bool:
    """Whether the most local Claude Code settings file that names the plugin enables it."""
    for path in SETTINGS:
        try:
            enabled = json.loads(path.read_text()).get("enabledPlugins") or {}
        except (OSError, ValueError, AttributeError):
            continue
        values = [on for name, on in enabled.items() if name.startswith(prefix)]
        if values:
            return bool(values[0])
    return False


def integration() -> str:
    """The agent that runs the phases, from the Spec Kit config of the project."""
    try:
        config = json.loads(Path(".specify/integration.json").read_text())
    except (OSError, ValueError):
        return "claude"
    return str(
        config.get("default_integration") or config.get("integration") or "claude"
    )


def installed(gate: str) -> bool:
    """Whether the extension or plugin of a quality gate is installed."""
    if gate == "review":
        return plugin_enabled(REVIEW_PLUGIN)
    if gate != "critique":
        return False
    registry = Path(".specify/extensions/.registry")
    return Path(".specify/extensions/critique").is_dir() or (
        registry.exists() and '"critique"' in registry.read_text()
    )


def last_line(text: object) -> str:
    lines = str(text or "").strip().splitlines()
    return lines[-1].strip() if lines else ""


def state_of(run_id: str | None) -> tuple[Path, dict]:
    states = (
        [RUNS / run_id / "state.json"] if run_id else list(RUNS.glob("*/state.json"))
    )
    states = [path for path in states if path.exists()]
    if not states:
        sys.exit(f"no workflow run found in {RUNS}")
    path = max(states, key=lambda path: path.stat().st_mtime)
    return path.parent, json.loads(path.read_text())


def phases(run: Path) -> tuple[Counter, list[int]]:
    """How many times each agent phase started, nested workflows included.

    Also the numbers of the log lines that are not JSON, such as a line cut
    short when the run was killed.
    """
    started: Counter = Counter()
    unread: list[int] = []
    log = run / "log.jsonl"
    if not log.exists():
        return started, unread
    for number, line in enumerate(log.read_text().splitlines(), start=1):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            unread.append(number)
            continue
        if event.get("event") == "step_started" and event.get("type") == "command":
            # A step of a repeated pass is named `design:critique:1`.
            names = [
                part
                for part in str(event.get("step_id", "")).split(":")
                if not part.isdigit()
            ]
            started[names[-1] if names else "?"] += 1
    return started, unread


def output_verdicts(name: str, output: dict) -> list[str]:
    lines = []
    for key, value in output.items():
        if key in ("stderr", "error") or not isinstance(value, str):
            continue
        line = last_line(value)
        if VERDICT.match(line):
            lines.append(f"{name}{'' if key == 'stdout' else '.' + key} -> {line}")
        elif (
            key == "stdout"
            and name.rsplit(".", 1)[-1] in VERDICT_STEPS
            and not any(VERDICT.match(text.strip()) for text in value.splitlines())
        ):
            end = line or "nothing"
            lines.append(f"{name} -> no verdict line; the output of the phase ends: {end}")
    return lines


def step_ids(source: str) -> list[str]:
    """The IDs of the top-level steps of a list of steps, or of a workflow file."""
    found = re.search(r"^steps:\s*$", source, re.MULTILINE)
    steps = source[found.end() :] if found else source
    return re.findall(r"^- id: (\S+)", steps, re.MULTILINE)


def verdict_of(line: str) -> str:
    return line.split(" -> ", 1)[1]


def tree_verdicts(container: dict, ids: list[str], prefix: str) -> list[str]:
    """The verdict line of each step of the execution tree, below the given container.

    The lines follow the order of the run: the steps inside a step come before
    its own output, which leaves out a verdict that repeats one of theirs, such
    as the output of a nested workflow.
    """
    lines = []
    for index, node in enumerate(container.get("nodes", [])):
        name = f"{prefix}.{ids[index]}" if index < len(ids) else f"{prefix}.?"
        inner = []
        binding = node.get("binding") or {}
        child_ids = step_ids(str(binding.get("definition") or ""))
        for child in node.get("children", []):
            # The passes of a loop after the first one do not repeat its steps.
            if isinstance(child.get("source"), str):
                child_ids = step_ids(child["source"])
            inner += tree_verdicts(child, child_ids, name)
        seen = {verdict_of(line) for line in inner}
        own = output_verdicts(name, (node.get("result") or {}).get("output") or {})
        lines += inner + [line for line in own if verdict_of(line) not in seen]
    return lines


def verdicts(state: dict) -> list[str]:
    """The verdict line of each step, nested workflows included.

    A nested workflow that fails records the output of its steps only in the
    execution tree, so the tree is read too. The tree holds every pass of a
    loop, in the order of the run; a step result whose verdict the tree
    already holds is left out.
    """
    lines = []
    for name, result in state.get("step_results", {}).items():
        lines += output_verdicts(name, result.get("output") or {})
    sequence = (state.get("execution") or {}).get("sequence") or {}
    if not isinstance(sequence.get("source"), str):
        return lines
    nested = [
        line.lstrip(".")
        for line in tree_verdicts(sequence, step_ids(sequence["source"]), "")
    ]
    seen = {verdict_of(line) for line in nested}
    return nested + [line for line in lines if verdict_of(line) not in seen]


def coverage(lines: list[str]) -> list[str]:
    """One line per quality gate that ran, from the last verdict that names its mode."""
    report = []
    for gate, (pattern, full, remedy) in GATES.items():
        modes = [match.group(1) for match in map(pattern.search, lines) if match]
        if not modes or modes[-1] == "n/a":
            continue
        mode = modes[-1]
        if mode in full:
            report.append(f"coverage: {gate} full ({mode})")
        else:
            reduced = REDUCED.get(mode, f"REDUCED ({mode})").format(gate=gate)
            if gate == "review" and integration() != "claude":
                remedy = f"the review plugin exists only for Claude Code; with {integration()}, the review runs in this mode"
            elif installed(gate):
                remedy = NOT_RUN.format(gate=gate, kind=KINDS[gate])
            report.append(f"coverage: {gate} {reduced}; {remedy}")
    return report


def stop_reasons(state: dict) -> list[str]:
    """Why the run stopped: what the stop step printed, or what its workflow file says it prints."""
    recorded = [
        match.group(0).strip()
        for result in state.get("step_results", {}).values()
        for match in PRINTED.finditer(
            str((result.get("output") or {}).get("stderr") or "")
        )
    ]
    step = state.get("current_step_id")
    if recorded or state.get("status") != "failed" or not step:
        return recorded
    # A nested workflow keeps the output of its steps to itself.
    for workflow in WORKFLOWS.glob("*/workflow.yml"):
        text = workflow.read_text()
        found = re.search(rf"^\s*- id: {re.escape(step)}\s*$", text, re.MULTILINE)
        if found:
            block = re.split(
                r"^\s*- id: ", text[found.end() :], maxsplit=1, flags=re.MULTILINE
            )[0]
            return [match.group(0).strip() for match in STOP.finditer(block)]
    return []


def main() -> int:
    run, state = state_of(sys.argv[1] if len(sys.argv) > 1 else None)
    print(
        f"run {state.get('run_id')} | workflow {state.get('workflow_id')} | {state.get('status')}"
    )
    started, unread = phases(run)
    if started:
        print(
            "phases started: "
            + ", ".join(f"{name} x{count}" for name, count in started.items())
        )
    if unread:
        print(
            f"error: {run / 'log.jsonl'} has {len(unread)} lines that are not JSON, "
            f"left out of the phase counts: {', '.join(map(str, unread))}"
        )
    lines = verdicts(state)
    for line in lines:
        print(line)
    for line in coverage(lines):
        print(line)
    reasons = stop_reasons(state)
    for reason in reasons:
        print(reason if len(reasons) == 1 else f"possible reason: {reason}")
    if state.get("status") == "failed":
        print(f"failed at step {state.get('current_step_id')}: {state.get('error')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
