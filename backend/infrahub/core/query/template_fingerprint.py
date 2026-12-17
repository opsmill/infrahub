from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Unpack

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.query import Query, QueryInitKwargs, QueryType
from infrahub.core.template_fingerprint.constants import TEMPLATE_FINGERPRINT_LABEL

if TYPE_CHECKING:
    from collections.abc import Generator


@dataclass(frozen=True)
class TemplateFingerprintGetQueryResult:
    branch: str
    kind: str
    fingerprint: str


class TemplateFingerprintGetByFamilyQuery(Query):
    name = "template-fingerprint-get-by-family"
    type = QueryType.READ

    def __init__(self, family: str, **kwargs: Unpack[QueryInitKwargs]) -> None:
        super().__init__(**kwargs)
        self.params["family"] = family
        self.add_to_query(f"MATCH (f:{TEMPLATE_FINGERPRINT_LABEL} {{ family: $family }})")
        self.return_labels = [
            "f.branch AS branch",
            "f.kind AS kind",
            "f.fingerprint AS fingerprint",
        ]
        # A stable order lets callers compare successive reads directly.
        self.order_by = ["branch", "kind"]

    def get_data(self) -> Generator[TemplateFingerprintGetQueryResult]:
        for result in self.get_results():
            yield TemplateFingerprintGetQueryResult(
                branch=result.get_as_type("branch", str),
                kind=result.get_as_type("kind", str),
                fingerprint=result.get_as_type("fingerprint", str),
            )


@dataclass(frozen=True)
class TemplateFingerprintUpsertQueryResult:
    skipped_branches: list[str]


@dataclass(frozen=True)
class TemplateFingerprintInsertMissingQueryResult:
    created: int
    skipped_branches: list[str]


_WRITABLE_RECORDS = """
UNWIND $records AS r
OPTIONAL MATCH (b:Branch { name: r.branch })
// A branch created again while a deletion of its name is unfinished matches only the new Branch vertex
WHERE b.status <> $deleting
// Concurrent writes lock the Branch vertices in one order, so they cannot deadlock
WITH r, b ORDER BY r.branch, r.kind
// ----------
// Take the Branch vertex's write lock, so the status read below waits for a
// deletion that has started and sees the status it committed
// ----------
SET b._template_fingerprint_lock = TRUE
REMOVE b._template_fingerprint_lock
WITH r, b
// A branch deleted while the write waited reads a null status: coalesce reports it as skipped
WITH r, b IS NOT NULL AND coalesce(b.status <> $deleting, FALSE) AS writable
"""
_SKIPPED_BRANCHES = "collect(DISTINCT CASE WHEN NOT writable THEN r.branch END) AS skipped_branches"


class TemplateFingerprintUpsertQuery(Query):
    """Create or overwrite one record per entry, and return the branches whose entries were skipped.

    An entry is skipped when its branch is missing or being deleted.
    """

    name = "template-fingerprint-upsert"
    type = QueryType.WRITE

    def __init__(self, records: list[dict[str, Any]], **kwargs: Unpack[QueryInitKwargs]) -> None:
        super().__init__(**kwargs)
        self.params["records"] = records
        self.params["deleting"] = BranchStatus.DELETING.value
        self.add_to_query(_WRITABLE_RECORDS)
        self.add_to_query(
            f"""
            FOREACH (_ IN CASE WHEN writable THEN [1] ELSE [] END |
                MERGE (f:{TEMPLATE_FINGERPRINT_LABEL} {{ family: r.family, branch: r.branch, kind: r.kind }})
                ON CREATE SET f.uuid = r.uuid
                SET f.fingerprint = r.fingerprint
            )
            """
        )
        self.return_labels = [_SKIPPED_BRANCHES]

    def get_data(self) -> Generator[TemplateFingerprintUpsertQueryResult]:
        for result in self.get_results():
            yield TemplateFingerprintUpsertQueryResult(
                skipped_branches=result.get_as_list_of_type("skipped_branches", str)
            )


class TemplateFingerprintInsertMissingQuery(Query):
    """Create the records that do not exist yet, never overwrite one, and return the branches whose entries were skipped.

    Each entry carries a fresh uuid, so a vertex holding that uuid after the merge is one this query created.
    """

    name = "template-fingerprint-insert-missing"
    type = QueryType.WRITE

    def __init__(self, records: list[dict[str, Any]], **kwargs: Unpack[QueryInitKwargs]) -> None:
        super().__init__(**kwargs)
        self.params["records"] = records
        self.params["deleting"] = BranchStatus.DELETING.value
        self.add_to_query(_WRITABLE_RECORDS)
        self.add_to_query(
            f"""
            FOREACH (_ IN CASE WHEN writable THEN [1] ELSE [] END |
                MERGE (f:{TEMPLATE_FINGERPRINT_LABEL} {{ family: r.family, branch: r.branch, kind: r.kind }})
                ON CREATE SET f.uuid = r.uuid, f.fingerprint = r.fingerprint
            )
            WITH r, writable
            OPTIONAL MATCH (f:{TEMPLATE_FINGERPRINT_LABEL} {{ family: r.family, branch: r.branch, kind: r.kind }})
            WHERE writable
            """
        )
        self.return_labels = ["sum(CASE WHEN f.uuid = r.uuid THEN 1 ELSE 0 END) AS created", _SKIPPED_BRANCHES]

    def get_data(self) -> Generator[TemplateFingerprintInsertMissingQueryResult]:
        for result in self.get_results():
            yield TemplateFingerprintInsertMissingQueryResult(
                created=result.get_as_type("created", int),
                skipped_branches=result.get_as_list_of_type("skipped_branches", str),
            )


class TemplateFingerprintDeleteQuery(Query):
    name = "template-fingerprint-delete"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, keys: list[dict[str, str]], **kwargs: Unpack[QueryInitKwargs]) -> None:
        super().__init__(**kwargs)
        self.params["keys"] = keys
        self.add_to_query(
            f"""
            UNWIND $keys AS k
            MATCH (f:{TEMPLATE_FINGERPRINT_LABEL} {{ family: k.family, branch: k.branch, kind: k.kind }})
            DETACH DELETE f
            """
        )


class TemplateFingerprintDeleteBranchQuery(Query):
    name = "template-fingerprint-delete-branch"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Unpack[QueryInitKwargs]) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.add_to_query(
            f"""
            MATCH (f:{TEMPLATE_FINGERPRINT_LABEL} {{ branch: $branch_name }})
            DETACH DELETE f
            """
        )
