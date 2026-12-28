#!/usr/bin/env python3
"""List the `DISTINCT` clauses that name a collected list.

`DISTINCT` holds every distinct row, so a list in the row is counted once per row. The result is a
list of candidates: a clause over a few rows, or with a list of a few items, is not a problem. A clause
with a placeholder is a candidate too, because the scan cannot know what Python inserts there.

The scan misses a list that a later `WITH` renames, a list comprehension over a collected list, and a
`collect()` with two levels of function calls inside.

Usage: python scan_distinct_lists.py [file or folder ...]
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_FOLDER = Path("backend/infrahub")

# These lists come from query fragments that several modules share. They hold one item per open branch.
SHARED_LISTS = frozenset({"branch_windows", "deleting_branches"})

# The list can be wrapped, as in `COALESCE(collect(n), []) AS nodes`.
COLLECTED = re.compile(r"\bcollect\s*\((?:[^()]|\([^()]*\))*\)(?:\s*,\s*\[\]\s*\))?\s*AS\s+(\w+)", re.IGNORECASE)
CONCATENATED = re.compile(r"\b(\w+)\s*\+\s*\w+\s+AS\s+(\w+)", re.IGNORECASE)
DISTINCT = re.compile(r"\b(?:WITH|RETURN)\s+DISTINCT\b", re.IGNORECASE)
NEXT_CLAUSE = (
    "MATCH|OPTIONAL|WHERE|WITH|RETURN|UNWIND|CALL|CREATE|MERGE|SET|DELETE|DETACH|REMOVE|FOREACH|ORDER|SKIP|LIMIT|UNION"
)
# What matters to find the end of a clause: a query fragment on a line of its own, strings and comments, which can hold
# any text, brackets and the next clause.
TOKEN = re.compile(
    rf"""(?P<fragment>^[ \t]*(?:%\(\w+\)s|\{{\w+\}})[ \t]*$)
    |(?P<python_end>\"{{3}})
    |(?P<string>'[^'\n]*'|"[^"\n]*")
    |(?P<comment>//.*)
    |(?P<open>[({{\[])
    |(?P<close>[)}}\]])
    |(?P<next>(?<![\w.$`])(?:{NEXT_CLAUSE})\b)
    |(?P<quote>["`;])""",
    re.VERBOSE | re.MULTILINE,
)
COLLECT_SUBQUERY = re.compile(r"\bCOLLECT\s*(?=\{)", re.IGNORECASE)
CONDITION = re.compile(r"\bWHEN\b.*?\bTHEN\b", re.IGNORECASE | re.DOTALL)
FUNCTION_CALL = re.compile(r"(?!(?:WHEN|THEN|ELSE|AND|OR|NOT|IN)\b)\b(\w+)\s*\(([^()]*)\)", re.IGNORECASE)
# Every other function reduces its list to one value, or creates the list after the rows are distinct.
FUNCTIONS_THAT_KEEP_THE_LIST = frozenset({"coalesce", "reverse", "tail"})
PLACEHOLDER = re.compile(r"%\(\w+\)s|(?<!\$)\{\w+\}")


@dataclass(frozen=True)
class Candidate:
    line: int
    lists: tuple[str, ...]
    clause: str


def _block_end(text: str, start: int) -> int:
    """Return the position after the bracket that closes the one at `start`."""
    depth = 0
    for token in TOKEN.finditer(text, start):
        depth += (token["open"] is not None) - (token["close"] is not None)
        if depth == 0:
            return token.end()
    return len(text)


def collected_lists(text: str) -> set[str]:
    names = set(COLLECTED.findall(text)) | SHARED_LISTS
    for subquery in COLLECT_SUBQUERY.finditer(text):
        if name := re.compile(r"\s*AS\s+(\w+)", re.IGNORECASE).match(text, _block_end(text, subquery.end())):
            names.add(name[1])
    return names | {name for source, name in CONCATENATED.findall(text) if source in names}


def _names_list(items: str, name: str) -> bool:
    """Whether the clause carries the whole list: not one of its items, a property or a parameter."""
    return re.search(rf"(?<![\w.$]){name}\b(?!\s*[\[.(])", items) is not None


def _clause_items(text: str, start: int) -> str:
    """Return the text from `start` to the end of the clause, without comments and strings."""
    items = []
    depth = 0
    position = start
    for token in TOKEN.finditer(text, start):
        depth += (token["open"] is not None) - (token["close"] is not None)
        before = "".join([*items, text[position : token.start()]]).rstrip()
        if token["fragment"] and before and not before.endswith(","):
            return before
        if depth < 0 or token["python_end"] or token["quote"] or (depth == 0 and token["next"]):
            return before
        if token["comment"] or token["string"]:
            items.append(text[position : token.start()])
            position = token.end()
    return "".join([*items, text[position:]])


def _without_reduced_lists(items: str) -> str:
    """Remove the calls that do not keep a whole list, from the innermost one outwards."""
    while (
        reduced := FUNCTION_CALL.sub(
            lambda call: f" {call[2]} " if call[1].lower() in FUNCTIONS_THAT_KEEP_THE_LIST else " ", items
        )
    ) != items:
        items = reduced
    return items


def _lists_in(items: str, names: list[str], query_before: str) -> tuple[str, ...]:
    if items.strip() == "*":
        return tuple(name for name in names if re.search(rf"\b{name}\b", query_before))
    lists = []
    while subquery := COLLECT_SUBQUERY.search(items):
        lists.append("COLLECT { }")
        items = items[: subquery.start()] + items[_block_end(items, subquery.end()) :]
    items = _without_reduced_lists(CONDITION.sub(" ", items))
    items = re.sub(r"(?i)\bAS\s+\w+", "", items)
    return (*lists, *(name for name in names if _names_list(items, name)), *PLACEHOLDER.findall(items))


def scan(text: str) -> list[Candidate]:
    if "MATCH" not in text:
        return []
    names = sorted(collected_lists(text))
    candidates = []
    for clause in DISTINCT.finditer(text):
        items = _clause_items(text, start=clause.end())
        query_start = text.rfind('"""', 0, clause.start()) + 1
        if lists := _lists_in(items, names=names, query_before=text[query_start : clause.start()]):
            shown = " ".join(f"{clause[0]} {items}".split())
            candidates.append(Candidate(line=text.count("\n", 0, clause.start()) + 1, lists=lists, clause=shown))
    return candidates


def main() -> None:
    folders = [Path(argument) for argument in sys.argv[1:]] or [DEFAULT_FOLDER]
    missing = [str(folder) for folder in folders if not folder.exists()]
    if missing:
        sys.exit(f"error: not found: {', '.join(missing)}. Run the script from the repository root.")
    found = 0
    for folder in folders:
        for path in [folder] if folder.is_file() else sorted(folder.rglob("*.py")):
            for candidate in scan(path.read_text(encoding="utf-8")):
                found += 1
                print(f"{path}:{candidate.line}: {', '.join(candidate.lists)}\n    {candidate.clause}")
    print(f"\n{found} clauses to check")


if __name__ == "__main__":
    main()
