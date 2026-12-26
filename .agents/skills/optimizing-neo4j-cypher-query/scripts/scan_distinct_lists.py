#!/usr/bin/env python3
"""List the `DISTINCT` clauses that name a collected list.

`DISTINCT` holds every distinct row, so a list in the row is counted once per row. The result is a
list of candidates: a clause over a few rows, or with a list of a few items, is not a problem. A clause
with a placeholder is a candidate too, because the scan cannot know what Python inserts there.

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
DISTINCT_CLAUSE = re.compile(r"\b(?:WITH|RETURN)\s+DISTINCT\s+(?P<items>.*)", re.IGNORECASE)
FUNCTION_CALL = re.compile(r"\w+\s*\([^()]*\)")
PLACEHOLDER = re.compile(r"%\(\w+\)s|(?<!\$)\{\w+\}")


@dataclass(frozen=True)
class Candidate:
    line: int
    lists: tuple[str, ...]
    clause: str


def collected_lists(text: str) -> set[str]:
    names = set(COLLECTED.findall(text)) | SHARED_LISTS
    return names | {name for source, name in CONCATENATED.findall(text) if source in names}


def _names_list(items: str, name: str) -> bool:
    """Whether the clause carries the whole list: not one of its items, a property or a parameter."""
    return re.search(rf"(?<![\w.$]){name}\b(?!\s*[\[.(])", items) is not None


def _joined_clause(lines: list[str], start: int) -> str:
    """Return the line and the lines that continue it after a comma."""
    end = start
    while lines[end].rstrip().endswith(",") and end + 1 < len(lines):
        end += 1
    return " ".join(line.strip() for line in lines[start : end + 1])


def scan(text: str) -> list[Candidate]:
    if "MATCH" not in text:
        return []
    names = sorted(collected_lists(text))
    candidates = []
    lines = text.splitlines()
    for number, line in enumerate(lines, start=1):
        clause = DISTINCT_CLAUSE.search(_joined_clause(lines, start=number - 1))
        if clause is None:
            continue
        # `collect(x) AS xs` creates the list after the rows are distinct, and `size(xs)` reduces it to a number.
        items = FUNCTION_CALL.sub("", clause["items"])
        items = re.sub(r"(?i)\bAS\s+\w+", "", items)
        lists = (*(name for name in names if _names_list(items, name)), *PLACEHOLDER.findall(items))
        if lists:
            candidates.append(Candidate(line=number, lists=lists, clause=line.strip()))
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
