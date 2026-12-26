#!/usr/bin/env python3
"""Read Neo4j query logs: list expensive queries, compare two runs, and profile one query again.

Reads `query.log*` from the local database container, or from a folder with `--logs`. Neo4j writes
this log only on the Enterprise edition.

Subcommands:
  find-slow                      List the most expensive queries, failed queries first
  summary                        Show the worst time, memory and page hits of each query name
  compare <small> <large>        Show how much each query name grows between two folders of logs
  extract <bolt_id|span_id>      Print the text and parameters of one query
  profile <bolt_id|span_id>      Run one query again with PROFILE and store the plan

`bolt_id` is the number after `id:` in the log. `span_id` is only present when tracing is enabled.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess  # noqa: S404
import sys
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

DEFAULT_CONTAINER = "infrahub-database-1"
MEBIBYTE = 1024 * 1024
UNNAMED_WIDTH = 48

# A query spans several lines, so an entry ends where the next timestamp starts a line.
ENTRY_START = re.compile(r"(?m)^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+[+-]\d{4}\s+(?:INFO|WARN|ERROR)\s+")
STARTED = re.compile(r"^\S+ \S+\s+\w+\s+Query started: ")
# <time> <level>  id:<n> - transaction id:<n> - <n> ms: (planning: ...) - <n> B - <n> page hits, <n> page faults - ...
HEADER = re.compile(
    r"^\S+ \S+\s+(?P<level>\w+)\s+id:(?P<bolt_id>\d+) - transaction id:-?\d+ - (?P<ms>\d+) ms: "
    r"\(planning: (?P<planning_ms>\d+)[^)]*\) - (?P<memory>-?\d+) B - (?P<page_hits>\d+) page hits, \d+ page faults - "
)
# ... <session details>> <database> - <user> - <query> - <parameters> - runtime=<name> - <metadata>[ - <error>]
BODY = re.compile(r">\s+\S+ - \S* - ")
RUNTIME = " - runtime="
METADATA = re.compile(r"^(?P<runtime>\w+) - (?P<metadata>\{[^}]*\})(?: - (?P<error>.*))?$", re.DOTALL)
NAME = re.compile(r"\bname: '(?P<name>[^']+)'")
SPAN = re.compile(r"\binfrahub_id: '(?P<span>[0-9a-fA-F]+)'")


@dataclass(frozen=True)
class LogEntry:
    bolt_id: int
    ms: int
    planning_ms: int
    memory: int
    page_hits: int
    query: str
    params: str
    runtime: str
    name: str | None
    span: str | None
    error: str | None

    @property
    def label(self) -> str:
        """The name of the query, or the start of its text when Infrahub gave it no name."""
        return self.name or f"unnamed: {' '.join(self.query.split())[:UNNAMED_WIDTH]}"


@dataclass(frozen=True)
class NameCost:
    runs: int
    failed: int
    ms: int
    memory: int
    page_hits: int


def split_entries(text: str) -> list[str]:
    bounds = [*(match.start() for match in ENTRY_START.finditer(text)), len(text)]
    return [text[start:end].rstrip("\n") for start, end in pairwise(bounds)]


def parse_entry(entry: str) -> LogEntry | None:
    """Parse the entry of a finished or failed query. Return None when the log layout is not the expected one."""
    header = HEADER.search(entry)
    body = BODY.search(entry)
    if not header or not body:
        return None
    text, runtime, tail = entry[body.end() :].rpartition(RUNTIME)
    metadata = METADATA.search(tail)
    query, parameters, params = text.rpartition(" - {")
    if not runtime or not metadata or not parameters:
        return None
    name = NAME.search(metadata["metadata"])
    span = SPAN.search(metadata["metadata"])
    return LogEntry(
        bolt_id=int(header["bolt_id"]),
        ms=int(header["ms"]),
        planning_ms=int(header["planning_ms"]),
        memory=int(header["memory"]),
        page_hits=int(header["page_hits"]),
        query=query.strip(),
        params="{" + params.strip(),
        runtime=metadata["runtime"],
        name=name["name"] if name else None,
        span=span["span"].lower() if span and span["span"].strip("0") else None,
        error=metadata["error"] or ("failed" if header["level"] == "ERROR" else None),
    )


def parse_log(text: str) -> tuple[list[LogEntry], int]:
    """Return the finished and failed queries, and the number of entries with an unknown layout."""
    entries = [parse_entry(entry) for entry in split_entries(text) if not STARTED.search(entry)]
    parsed = [entry for entry in entries if entry is not None]
    return parsed, len(entries) - len(parsed)


def cost_by_name(entries: Iterable[LogEntry]) -> dict[str, NameCost]:
    by_name: dict[str, list[LogEntry]] = defaultdict(list)
    for entry in entries:
        by_name[entry.label].append(entry)
    return {
        name: NameCost(
            runs=len(group),
            failed=sum(entry.error is not None for entry in group),
            ms=max(entry.ms for entry in group),
            memory=max(entry.memory for entry in group),
            page_hits=max(entry.page_hits for entry in group),
        )
        for name, group in by_name.items()
    }


def find_entry(entries: Iterable[LogEntry], identifier: str) -> LogEntry | None:
    """Find a query by bolt id, then by span id, because a span id can hold digits only."""
    candidates = list(entries)
    matches = [entry for entry in candidates if identifier.isdigit() and entry.bolt_id == int(identifier)]
    matches = matches or [entry for entry in candidates if entry.span == identifier.lower()]
    return max(matches, key=lambda entry: entry.ms) if matches else None


def without_runtime_option(query: str) -> str:
    """Remove a leading `CYPHER runtime = ...` line, because the parallel runtime hides the cost of a single thread."""
    first, _, rest = query.partition("\n")
    return rest.lstrip() if re.match(r"(?i)\s*CYPHER\s+runtime\b", first) else query


def _run(command: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, input=stdin, check=False)  # noqa: S603


def _read_folder(folder: Path) -> str:
    files = sorted(folder.rglob("query.log*"))
    if not files:
        sys.exit(f"error: no query.log* file under {folder}")
    return "\n".join(file.read_text(encoding="utf-8", errors="replace") for file in files)


def _read_container(container: str) -> str:
    result = _run(["docker", "exec", container, "sh", "-c", "cat /logs/query.log*"])
    if result.returncode:
        sys.exit(f"error: cannot read the query log of the container {container}: {result.stderr.strip()}")
    return result.stdout


def _load(folder: Path | None, container: str) -> list[LogEntry]:
    entries, unknown = parse_log(_read_folder(folder) if folder else _read_container(container))
    if unknown:
        sys.stderr.write(f"warning: {unknown} entries have an unknown layout and are left out\n")
    if not entries:
        sys.exit("error: no finished query in the log. The Community edition of Neo4j writes no query log.")
    return entries


def _print_table(header: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(row[index]) for row in [header, *rows]) for index in range(len(header))]
    for row in [header, *rows]:
        print("  ".join([row[0].ljust(widths[0]), *(cell.rjust(widths[i + 1]) for i, cell in enumerate(row[1:]))]))


def _mebibytes(size: int) -> str:
    return f"{size / MEBIBYTE:,.1f}"


def find_slow(args: argparse.Namespace) -> None:
    entries = [
        entry
        for entry in _load(args.logs, args.container)
        if (args.name is None or entry.name == args.name) and (entry.ms >= args.min_ms or entry.error)
    ]
    entries.sort(key=lambda entry: (entry.error is None, -getattr(entry, args.sort)))
    _print_table(
        ["query", "ms", "planning ms", "MiB", "page hits", "bolt_id", "span_id", "result"],
        [
            [
                entry.label,
                f"{entry.ms:,}",
                f"{entry.planning_ms:,}",
                _mebibytes(entry.memory),
                f"{entry.page_hits:,}",
                str(entry.bolt_id),
                entry.span or "-",
                "FAILED" if entry.error else "ok",
            ]
            for entry in entries[: args.limit]
        ],
    )


def summary(args: argparse.Namespace) -> None:
    costs = cost_by_name(_load(args.logs, args.container))
    ranked = sorted(costs.items(), key=lambda item: (-item[1].failed, -getattr(item[1], args.sort)))
    _print_table(
        ["query", "runs", "failed", "max ms", "max MiB", "max page hits"],
        [
            [name, f"{cost.runs:,}", str(cost.failed), f"{cost.ms:,}", _mebibytes(cost.memory), f"{cost.page_hits:,}"]
            for name, cost in ranked[: args.limit]
        ],
    )


def compare(args: argparse.Namespace) -> None:
    small = cost_by_name(_load(args.small, args.container))
    large = cost_by_name(_load(args.large, args.container))
    shared = [(name, small[name], large[name]) for name in small.keys() & large.keys()]
    shared.sort(key=lambda item: -getattr(item[2], args.sort) / max(getattr(item[1], args.sort), 1))
    _print_table(
        ["query", "ms", "MiB", "page hits", "max ms", "max MiB", "max page hits"],
        [
            [
                name,
                f"{after.ms / max(before.ms, 1):,.1f}x",
                f"{after.memory / max(before.memory, 1):,.1f}x",
                f"{after.page_hits / max(before.page_hits, 1):,.1f}x",
                f"{after.ms:,}",
                _mebibytes(after.memory),
                f"{after.page_hits:,}",
            ]
            for name, before, after in shared[: args.limit]
        ],
    )
    only_in_one = sorted(small.keys() ^ large.keys())
    if only_in_one:
        print(f"\nIn one of the two runs only: {', '.join(only_in_one)}")


def _entry_or_exit(args: argparse.Namespace) -> LogEntry:
    entry = find_entry(_load(args.logs, args.container), args.identifier)
    if entry is None:
        sys.exit(f"error: no query with the bolt id or span id {args.identifier}")
    return entry


def extract(args: argparse.Namespace) -> None:
    entry = _entry_or_exit(args)
    print(f"// {entry.label}: {entry.ms} ms, {_mebibytes(entry.memory)} MiB, {entry.page_hits:,} page hits")
    if entry.error:
        print(f"// {entry.error}")
    print(f":params {entry.params}\n{entry.query};")


def profile(args: argparse.Namespace) -> None:
    entry = _entry_or_exit(args)
    query = entry.query if args.keep_runtime else without_runtime_option(entry.query)
    script = f":params {entry.params}\n:begin\nPROFILE {query};\n:rollback\n"
    password = os.environ.get("NEO4J_PASSWORD", "admin")
    command = ["docker", "exec", "-i", args.container, "cypher-shell", "-u", "neo4j", "-p", password]
    result = _run([*command, "--format", "verbose"], stdin=script)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"bolt{entry.bolt_id}.cypher").write_text(script, encoding="utf-8")
    plan = args.out / f"bolt{entry.bolt_id}.plan.txt"
    plan.write_text(result.stdout + result.stderr, encoding="utf-8")
    print(result.stdout)
    if result.returncode:
        sys.exit(f"error: {result.stderr.strip()}")
    print(f"The plan is stored in {plan}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--container", default=DEFAULT_CONTAINER, help="Database container (default: %(default)s)")
    parser.add_argument("--logs", type=Path, help="Read query.log* files under this folder, not from the container")
    commands = parser.add_subparsers(dest="command", required=True)
    ranking = argparse.ArgumentParser(add_help=False)
    ranking.add_argument("--limit", type=int, default=20)
    ranking.add_argument("--sort", choices=["ms", "memory", "page_hits"], default="ms")

    command = commands.add_parser("find-slow", parents=[ranking], help="List the most expensive queries")
    command.add_argument("--min-ms", type=int, default=0)
    command.add_argument("--name", help="Only this query name, such as diff_property_paths")
    command.set_defaults(run=find_slow)

    command = commands.add_parser("summary", parents=[ranking], help="Show the worst cost of each query name")
    command.set_defaults(run=summary)

    command = commands.add_parser("compare", parents=[ranking], help="Show the growth between two folders of logs")
    command.add_argument("small", type=Path)
    command.add_argument("large", type=Path)
    command.set_defaults(run=compare)

    command = commands.add_parser("extract", help="Print the text and parameters of one query")
    command.add_argument("identifier", help="bolt_id or span_id")
    command.set_defaults(run=extract)

    command = commands.add_parser("profile", help="Run one query again with PROFILE, then roll back")
    command.add_argument("identifier", help="bolt_id or span_id")
    command.add_argument("--keep-runtime", action="store_true", help="Keep a leading CYPHER runtime option")
    command.add_argument("--out", type=Path, default=Path("profile-out"))
    command.set_defaults(run=profile)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
