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

`bolt_id` is the number after `id:` in the log. Neo4j starts again at 0 after a restart, so select one
of several queries with `--time`. `span_id` is only present when tracing is enabled.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess  # noqa: S404
import sys
import uuid
import zlib
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

DEFAULT_CONTAINER = "infrahub-database-1"
MEBIBYTE = 1024 * 1024
UNNAMED_WIDTH = 48
SHOWN_QUERY_WIDTH = 160
SHOWN_MATCHES = 20
SHOWN_UNFINISHED = 5
# Infrahub logs this name for a query that its caller did not name.
UNNAMED = "undefined"

# A query spans several lines, so an entry ends where the next timestamp starts a line.
ENTRY_START = re.compile(r"(?m)^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+[+-]\d{4}\s+(?:INFO|WARN|ERROR)\s+")
TIME = slice(len("2026-01-31 14:05:00.000"))
STARTED = re.compile(r"^(?P<time>\S+ [\d:.]+)\S*\s+\w+\s+Query started: (?:id:(?P<bolt_id>\d+) )?")
# <time> <level>  id:<n> - transaction id:<n> - <n> ms: (planning: ...) - <n> B - <n> page hits, <n> page faults - ...
# The id is missing when the server logs only the queries above a threshold.
HEADER = re.compile(
    r"^(?P<time>\S+ [\d:.]+)\S*\s+(?P<level>\w+)\s+(?:id:(?P<bolt_id>\d+) - )?(?:transaction id:-?\d+ - )?(?P<ms>\d+) ms: "
    r"\(planning: (?P<planning_ms>\d+)[^)]*\) - (?P<memory>-?\d+) B - (?P<page_hits>\d+) page hits, \d+ page faults - "
)
# ... <session details>> <database> - <user> - <query> - <parameters> - runtime=<name> - <metadata>[ - <error>]
BODY = re.compile(r">\s+(?P<database>\S+) - \S* - ")
RUNTIME = " - runtime="
METADATA = re.compile(r"^(?P<runtime>\w+) - (?P<metadata>\{[^}]*\})(?: - (?P<error>.*))?$", re.DOTALL)
NAME = re.compile(r"\bname: '(?P<name>[^']+)'")
SPAN = re.compile(r"\binfrahub_id: '(?P<span>[0-9a-fA-F]+)'")

# cypher-shell prints the message of the error, not its code.
OUT_OF_MEMORY = re.compile(r"would use more than the limit|MemoryPoolOutOfMemory")
PARAMETERS = re.compile(r" - (?=\{)")
# The log does not escape an apostrophe, so a string ends at an apostrophe that the next item or a bracket follows.
STRING = re.compile(r"'(?P<value>.*?)'(?=\]|\}|, (?:[\w`.-]+: |'|\[|\{|<null>|-?\d|true|false))", re.DOTALL)
KEY = re.compile(r"(?P<key>[^:,{}\[\]']+): ")
SCALAR = re.compile(r"[^,\[\]{}']+")
# In the parameters written as Cypher: an odd number of backslashes before the apostrophe.
ESCAPED_APOSTROPHE = re.compile(r"(?<!\\)(?:\\\\)*\\'")
# Neo4j refuses these queries inside an explicit transaction, so their writes cannot be rolled back.
RUNTIME_OPTION = re.compile(r"^\s*CYPHER\s+runtime\s*=\s*\w+\s+", re.IGNORECASE)
IN_TRANSACTIONS = re.compile(r"\bIN\s+(?:\S+\s+)?(?:CONCURRENT\s+)?TRANSACTIONS\b", re.IGNORECASE)

# Neo4j leaves the uncommitted changes out of a profile, but counts them against its memory limit.
TRANSACTION_MEMORY = """SHOW TRANSACTIONS YIELD currentQuery, estimatedUsedHeapMemory
WHERE currentQuery CONTAINS "estimatedUsedHeapMemory"
RETURN round(estimatedUsedHeapMemory / 1048576.0, 1) AS `MiB held by the transaction after the query`"""
# Marks the transactions of this script, to terminate one that is still running and to leave them out of the log.
MARK = "profile_slow_query"
TERMINATE = """SHOW TRANSACTIONS YIELD transactionId AS id, metaData WHERE metaData.{mark} = "{token}"
TERMINATE TRANSACTIONS id YIELD message RETURN message;
"""


@dataclass(frozen=True)
class LogEntry:
    time: str
    database: str
    bolt_id: int | None
    ms: int
    planning_ms: int
    memory: int
    page_hits: int
    text: str
    runtime: str
    name: str | None
    span: str | None
    error: str | None

    @property
    def query(self) -> str:
        """The query text, up to the first text that can start the parameters."""
        return PARAMETERS.split(self.text, maxsplit=1)[0].strip()

    @property
    def label(self) -> str:
        """The name of the query, or a checksum and the start of its text when it has no name."""
        if self.name:
            return self.name
        checksum = zlib.crc32(self.query.encode()) & 0xFFFF
        return f"unnamed {checksum:04x}: {' '.join(self.query.split())[:UNNAMED_WIDTH]}"


@dataclass(frozen=True)
class NameCost:
    runs: int
    failed: int
    ms: int
    memory: int
    page_hits: int
    total_ms: int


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
    if not runtime or not metadata:
        return None
    name = NAME.search(metadata["metadata"])
    span = SPAN.search(metadata["metadata"])
    return LogEntry(
        time=header["time"],
        database=body["database"],
        bolt_id=int(header["bolt_id"]) if header["bolt_id"] else None,
        ms=int(header["ms"]),
        planning_ms=int(header["planning_ms"]),
        memory=int(header["memory"]),
        page_hits=int(header["page_hits"]),
        text=text,
        runtime=metadata["runtime"],
        name=name["name"] if name and name["name"] != UNNAMED else None,
        span=(span["span"].lower().lstrip("0") or None) if span else None,
        error=metadata["error"] or ("failed" if header["level"] == "ERROR" else None),
    )


def _is_same_failure(entry: LogEntry, previous: LogEntry) -> bool:
    """Neo4j can log one failure twice, with a slightly different time and cost."""
    return (
        entry.error is not None
        and previous.error is not None
        and entry.bolt_id is not None
        and (entry.bolt_id, entry.text) == (previous.bolt_id, previous.text)
    )


def parse_log(text: str) -> tuple[list[LogEntry], int]:
    """Return the finished and failed queries, and the number of entries with an unknown layout.

    The queries that this script profiled are left out.
    """
    parsed: list[LogEntry] = []
    unknown = 0
    for logged in split_entries(text):
        if STARTED.search(logged) or f"{{{MARK}: '" in logged:
            continue
        entry = parse_entry(logged)
        if entry is None:
            unknown += 1
        elif not (parsed and _is_same_failure(entry, parsed[-1])):
            parsed.append(entry)
    return parsed, unknown


def unfinished(text: str) -> list[str]:
    """Return the time and the start of the text of each query that started and has no end in the log."""
    running: dict[str, str] = {}
    lost = []
    # The files are not in the order of time, and an id is used again after a restart of Neo4j.
    for logged in sorted(split_entries(text), key=itemgetter(TIME)):
        if started := STARTED.search(logged):
            if started["bolt_id"] is None:
                continue
            if started["bolt_id"] in running:
                lost.append(running[started["bolt_id"]])
            body = BODY.search(logged)
            running[started["bolt_id"]] = f"{started['time']}  {' '.join(logged[body.end() if body else 0 :].split())}"
        elif header := HEADER.search(logged):
            running.pop(header["bolt_id"], None)
    return [*lost, *running.values()]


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
            total_ms=sum(entry.ms for entry in group),
        )
        for name, group in by_name.items()
    }


def by_growth(small: dict[str, NameCost], large: dict[str, NameCost], sort: str) -> list[str]:
    """Return the queries of both runs, the failed ones first, then by what the large run needs more."""
    return sorted(
        small.keys() & large.keys(),
        key=lambda name: (-large[name].failed, getattr(small[name], sort) - getattr(large[name], sort), name),
    )


def only_in(costs: dict[str, NameCost], other: dict[str, NameCost]) -> list[str]:
    """Return the queries that `other` does not have, the failed ones first."""
    names = sorted(costs.keys() - other.keys(), key=lambda name: (-costs[name].failed, name))
    return [
        f"{name} ({costs[name].failed} of {costs[name].runs} FAILED)" if costs[name].failed else name for name in names
    ]


def find_entries(entries: Iterable[LogEntry], identifier: str | None, time: str = "") -> list[LogEntry]:
    """Find queries by bolt id, then by span id, because a span id can hold digits only. Without an id, use the time."""
    candidates = [entry for entry in entries if entry.time.startswith(time)]
    if identifier is None:
        return candidates
    matches = [entry for entry in candidates if identifier.isdigit() and entry.bolt_id == int(identifier)]
    return matches or [entry for entry in candidates if entry.span == identifier.lower().lstrip("0")]


def _read_items(text: str, position: int, closing: str) -> tuple[list[str], int]:
    items: list[str] = []
    while text[position : position + 1] != closing:
        if items:
            if not text.startswith(", ", position):
                raise ValueError(f"unexpected text at {position}")
            position += 2
        key = ""
        if closing == "}":
            match = KEY.match(text, position)
            if match is None:
                raise ValueError(f"no key at {position}")
            key = f"`{match['key'].strip('`')}`: "
            position = match.end()
        value, position = _read_value(text, position)
        items.append(f"{key}{value}")
    return items, position + 1


def _read_value(text: str, position: int) -> tuple[str, int]:
    opening = text[position : position + 1]
    if opening == "{":
        items, end = _read_items(text, position + 1, closing="}")
        return f"{{{', '.join(items)}}}", end
    if opening == "[":
        items, end = _read_items(text, position + 1, closing="]")
        return f"[{', '.join(items)}]", end
    if string := STRING.match(text, position):
        return "'" + string["value"].replace("'", r"\'") + "'", string.end()
    if scalar := SCALAR.match(text, position):
        return "null" if scalar[0] == "<null>" else scalar[0], scalar.end()
    raise ValueError(f"no value at {position}")


def split_parameters(text: str) -> tuple[str, str]:
    """Split the logged text into the query and its parameters, written as a Cypher map.

    Raises:
        ValueError: When a value holds text that cannot be told apart from the layout of the log.

    """
    for start in PARAMETERS.finditer(text):
        try:
            parameters, end = _read_value(text, start.end())
        except ValueError:
            continue
        if end == len(text):
            return text[: start.start()].strip(), parameters
    raise ValueError("the parameters of this query cannot be read from the log")


def has_apostrophe(parameters: str) -> bool:
    """Whether a value holds an apostrophe, so that the end of this value or of the one before can be wrong."""
    return ESCAPED_APOSTROPHE.search(parameters) is not None


def without_runtime_option(query: str) -> str:
    """Remove a leading `CYPHER runtime = ...`, because the parallel runtime hides the cost of a single thread."""
    return RUNTIME_OPTION.sub("", query)


def _run(
    command: list[str], stdin: str | None = None, environment: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        command, capture_output=True, text=True, input=stdin, check=False, env={**os.environ, **(environment or {})}
    )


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


def _load(folder: Path | None, container: str | None, since: str = "") -> list[LogEntry]:
    text = _read_folder(folder) if folder else _read_container(container or DEFAULT_CONTAINER)
    entries, unknown = parse_log(text)
    if unknown:
        sys.stderr.write(f"warning: {unknown} entries have an unknown layout and are left out\n")
    if not entries:
        sys.exit("error: no query in the log. The Community edition of Neo4j leaves the query log empty.")
    times = [entry.time for entry in entries]
    sys.stderr.write(f"note: the log has {len(entries):,} queries from {min(times)} to {max(times)}\n")
    if lost := [query for query in unfinished(text) if query >= since and f"{{{MARK}: '" not in query]:
        shown = "\n".join(f"  {query[:SHOWN_QUERY_WIDTH]}" for query in lost[-SHOWN_UNFINISHED:])
        sys.stderr.write(
            f"warning: {len(lost)} queries started and have no end in the log. They still run, or Neo4j stopped before"
            f" they ended. The last ones:\n{shown}\n"
        )
    return [entry for entry in entries if entry.time >= since]


def _print_table(header: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(row[index]) for row in [header, *rows]) for index in range(len(header))]
    for row in [header, *rows]:
        print("  ".join([row[0].ljust(widths[0]), *(cell.rjust(widths[i + 1]) for i, cell in enumerate(row[1:]))]))


def _note_hidden(total: int, limit: int) -> None:
    if total > limit:
        print(f"\n{total - limit} more queries are not shown. Use --limit to show them.")


def _mebibytes(size: int) -> str:
    return f"{size / MEBIBYTE:,.1f}"


def find_slow(args: argparse.Namespace) -> None:
    every = _load(args.logs, args.container, since=args.since)
    entries = [
        entry
        for entry in every
        if (args.name is None or entry.name == args.name)
        and (args.text is None or args.text in entry.query)
        and (entry.ms >= args.min_ms or entry.error)
    ]
    unnamed = sum(entry.name is None for entry in every)
    if args.name and unnamed:
        sys.stderr.write(
            f"note: {unnamed} queries have no name, such as those in a transaction. Use --text for them.\n"
        )
    entries.sort(key=lambda entry: (entry.error is None, -getattr(entry, args.sort)))
    _print_table(
        ["query", "ms", "planning ms", "MiB", "page hits", "bolt_id", "span_id", "time", "result"],
        [
            [
                entry.label,
                f"{entry.ms:,}",
                f"{entry.planning_ms:,}",
                _mebibytes(entry.memory),
                f"{entry.page_hits:,}",
                "-" if entry.bolt_id is None else str(entry.bolt_id),
                entry.span or "-",
                entry.time,
                "FAILED" if entry.error else "ok",
            ]
            for entry in entries[: args.limit]
        ],
    )
    _note_hidden(len(entries), args.limit)


def summary(args: argparse.Namespace) -> None:
    costs = cost_by_name(_load(args.logs, args.container, since=args.since))
    ranked = sorted(costs.items(), key=lambda item: (-item[1].failed, -getattr(item[1], args.sort)))
    _print_table(
        ["query", "runs", "failed", "total ms", "max ms", "max MiB", "max page hits"],
        [
            [
                name,
                f"{cost.runs:,}",
                str(cost.failed),
                f"{cost.total_ms:,}",
                f"{cost.ms:,}",
                _mebibytes(cost.memory),
                f"{cost.page_hits:,}",
            ]
            for name, cost in ranked[: args.limit]
        ],
    )
    _note_hidden(len(ranked), args.limit)


def compare(args: argparse.Namespace) -> None:
    small = cost_by_name(_load(args.small, args.container))
    large = cost_by_name(_load(args.large, args.container))
    shared = [(name, small[name], large[name]) for name in by_growth(small, large, sort=args.sort)]
    _print_table(
        ["query", "ms", "MiB", "page hits", "max ms", "max MiB", "max page hits", "failed small", "failed large"],
        [
            [
                name,
                f"{after.ms / max(before.ms, 1):,.1f}x",
                f"{after.memory / max(before.memory, 1):,.1f}x",
                f"{after.page_hits / max(before.page_hits, 1):,.1f}x",
                f"{after.ms:,}",
                _mebibytes(after.memory),
                f"{after.page_hits:,}",
                str(before.failed),
                str(after.failed),
            ]
            for name, before, after in shared[: args.limit]
        ],
    )
    _note_hidden(len(shared), args.limit)
    for run, only in (("small", only_in(small, large)), ("large", only_in(large, small))):
        if only:
            print(f"\nOnly in the {run} run: {', '.join(only)}")


def _entry_or_exit(args: argparse.Namespace) -> tuple[LogEntry, str, str]:
    if args.identifier is None and not args.time:
        sys.exit("error: give a bolt id, a span id or --time")
    entries = find_entries(_load(args.logs, args.container), identifier=args.identifier, time=args.time)
    if not entries:
        sys.exit("error: no query with this id and time")
    if len(entries) > 1:
        found = "\n".join(f"  {entry.time}  {entry.ms:>7} ms  {entry.label}" for entry in entries[:SHOWN_MATCHES])
        sys.exit(f"error: {len(entries)} queries match. Select one with --time:\n{found}")
    try:
        query, parameters = split_parameters(entries[0].text)
    except ValueError as exc:
        sys.exit(f"error: {exc}. The logged text is:\n{entries[0].text}")
    if has_apostrophe(parameters):
        sys.stderr.write(
            "warning: a value holds an apostrophe. Neo4j does not mark it in the log, so a value can be split in the"
            f" wrong place. Compare the values with the call before you use the result:\n{parameters}\n"
        )
    return entries[0], query, parameters


def extract(args: argparse.Namespace) -> None:
    entry, query, parameters = _entry_or_exit(args)
    print(f"// {entry.label}: {entry.ms} ms, {_mebibytes(entry.memory)} MiB, {entry.page_hits:,} page hits")
    if entry.error:
        print(f"// {entry.error}")
    print(f":params {parameters}\n{query};")


def profile(args: argparse.Namespace) -> None:
    if args.logs and not args.container:
        sys.exit("error: with --logs, name the database container that holds the same data with --container")
    entry, query, parameters = _entry_or_exit(args)
    if not args.keep_runtime and without_runtime_option(query) != query:
        query = without_runtime_option(query)
        sys.stderr.write(
            "note: profiled without the runtime option of the query. The parallel runtime can need more memory, so use"
            " --keep-runtime for a query that ran out of memory\n"
        )
    # Every user of the host can read the arguments of a process, so the password goes through the environment.
    environment = {"NEO4J_PASSWORD": os.environ.get("NEO4J_PASSWORD", "admin")}
    shell = ["docker", "exec", "-i", "-e", "NEO4J_PASSWORD", args.container or DEFAULT_CONTAINER]
    shell += ["cypher-shell", "-u", "neo4j", "-d", entry.database, "--format", "verbose"]
    # Neo4j applies this limit itself, so it also stops a query whose script was killed.
    shell += ["--transaction-timeout", args.time_limit]
    token = uuid.uuid4().hex
    mark = f'CALL tx.setMetaData({{{MARK}: "{token}"}});'
    explain = f":params {parameters}\nEXPLAIN {query};\n"
    script = f":params {parameters}\n:begin\n{mark}\nPROFILE {query};\n{TRANSACTION_MEMORY};\n:rollback\n"

    if IN_TRANSACTIONS.search(query):
        sys.stderr.write("note: a query with CALL IN TRANSACTIONS cannot be rolled back, so it is only planned\n")
        script = explain
    # Stopping the script does not stop the query, so a request to stop terminates the transaction first.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        result = _run(shell, stdin=script, environment=environment)
    except KeyboardInterrupt:
        _run(shell, stdin=TERMINATE.format(mark=MARK, token=token), environment=environment)
        sys.exit("error: stopped, and the query was terminated in Neo4j")
    if result.returncode and OUT_OF_MEMORY.search(result.stdout + result.stderr):
        sys.stderr.write("note: the query runs out of memory, so it is only planned, without rows and database hits\n")
        script = explain
        result = _run(shell, stdin=script, environment=environment)

    args.out.mkdir(parents=True, exist_ok=True)
    file_name = f"bolt{entry.bolt_id}" if entry.bolt_id is not None else re.sub(r"\W+", "-", entry.time)
    (args.out / f"{file_name}.cypher").write_text(script, encoding="utf-8")
    plan = args.out / f"{file_name}.plan.txt"
    plan.write_text(result.stdout + result.stderr, encoding="utf-8")
    print(result.stdout)
    if result.returncode:
        sys.exit(f"error: {result.stderr.strip()}")
    print(f"The plan is stored in {plan}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--container", help=f"Database container (default: {DEFAULT_CONTAINER})")
    parser.add_argument("--logs", type=Path, help="Read query.log* files under this folder, not from the container")
    commands = parser.add_subparsers(dest="command", required=True)
    ranking = argparse.ArgumentParser(add_help=False)
    ranking.add_argument("--limit", type=int, default=20)
    single_run = argparse.ArgumentParser(add_help=False)
    single_run.add_argument("--sort", choices=["ms", "memory", "page_hits"], default="ms")
    period = argparse.ArgumentParser(add_help=False)
    period.add_argument("--since", default="", help='Only queries from this time of the log, as "2026-01-31 14:05"')

    command = commands.add_parser(
        "find-slow", parents=[ranking, single_run, period], help="List the most expensive queries"
    )
    command.add_argument("--min-ms", type=int, default=0)
    command.add_argument("--name", help="Only this query name, such as diff_property_paths")
    command.add_argument("--text", help="Only queries whose text contains this")
    command.set_defaults(run=find_slow)

    command = commands.add_parser("summary", parents=[ranking, period], help="Show the cost of each query name")
    command.add_argument("--sort", choices=["total_ms", "ms", "memory", "page_hits"], default="total_ms")
    command.set_defaults(run=summary)

    command = commands.add_parser(
        "compare", parents=[ranking, single_run], help="Show the growth between two folders of logs"
    )
    command.add_argument("small", type=Path)
    command.add_argument("large", type=Path)
    command.set_defaults(run=compare)

    selection = argparse.ArgumentParser(add_help=False)
    selection.add_argument("identifier", nargs="?", help="bolt_id or span_id")
    selection.add_argument("--time", default="", help="Start of the time, for a query without an id or with a used one")

    command = commands.add_parser("extract", parents=[selection], help="Print the text and parameters of one query")
    command.set_defaults(run=extract)

    command = commands.add_parser("profile", parents=[selection], help="Run one query again, then roll back")
    command.add_argument("--keep-runtime", action="store_true", help="Keep a leading CYPHER runtime option")
    command.add_argument("--time-limit", default="5m", help="Neo4j stops the query after this time, such as 30s or 10m")
    command.add_argument("--out", type=Path, default=Path("profile-out"))
    command.set_defaults(run=profile)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
