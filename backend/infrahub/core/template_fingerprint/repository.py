from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub_sdk.uuidt import UUIDT

from infrahub.core.query.template_fingerprint import (
    TemplateFingerprintDeleteBranchQuery,
    TemplateFingerprintDeleteQuery,
    TemplateFingerprintGetByFamilyQuery,
    TemplateFingerprintInsertMissingQuery,
    TemplateFingerprintUpsertQuery,
)
from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    InsertMissingResult,
    RecordedFingerprint,
    TemplateFamily,
)

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


def _key_params(key: FingerprintKey) -> dict[str, str]:
    return {"family": key.family.value, "branch": key.branch, "kind": key.kind}


def _record_params(records: list[RecordedFingerprint]) -> list[dict[str, Any]]:
    # One entry per key, so that both writes keep the last record of a key: the insert query keeps the first one it sees.
    unique = {record.key: record for record in records}
    return [
        {**_key_params(record.key), "fingerprint": record.fingerprint, "uuid": str(UUIDT())}
        for record in unique.values()
    ]


class TemplateFingerprintRepository:
    """Database access for the recorded template fingerprints.

    A write takes the write lock of each record's Branch vertex before it reads the branch status, so a
    write and a branch deletion run one after the other: a write skips the records of a branch that has no
    Branch vertex or whose deletion has started, and returns the branches it skipped. A branch is matched by
    name only: a write that runs after a branch with the same name was created again writes to that new branch.
    """

    def __init__(self, db: InfrahubDatabase) -> None:
        self.db = db

    async def get_by_family(self, family: TemplateFamily) -> list[RecordedFingerprint]:
        query = TemplateFingerprintGetByFamilyQuery(family=family.value)
        await query.execute(db=self.db)

        return [
            RecordedFingerprint(
                key=FingerprintKey(family=family, branch=row.branch, kind=row.kind), fingerprint=row.fingerprint
            )
            for row in query.get_data()
        ]

    async def upsert(self, records: list[RecordedFingerprint]) -> tuple[str, ...]:
        """Create or overwrite the records, and return the branches whose records were skipped."""
        if not records:
            return ()
        query = TemplateFingerprintUpsertQuery(records=_record_params(records))
        await query.execute(db=self.db)
        return tuple(sorted(branch for row in query.get_data() for branch in row.skipped_branches))

    async def insert_missing(self, records: list[RecordedFingerprint]) -> InsertMissingResult:
        """Create the records that do not exist yet and never overwrite one."""
        if not records:
            return InsertMissingResult(created=0, skipped_branches=())
        query = TemplateFingerprintInsertMissingQuery(records=_record_params(records))
        await query.execute(db=self.db)
        rows = list(query.get_data())
        return InsertMissingResult(
            created=sum(row.created for row in rows),
            skipped_branches=tuple(sorted(branch for row in rows for branch in row.skipped_branches)),
        )

    async def delete(self, keys: list[FingerprintKey]) -> None:
        if not keys:
            return
        query = TemplateFingerprintDeleteQuery(keys=[_key_params(key) for key in keys])
        await query.execute(db=self.db)

    async def delete_for_branch(self, branch: str) -> None:
        """Delete every record of one branch, across all families."""
        query = TemplateFingerprintDeleteBranchQuery(branch_name=branch)
        await query.execute(db=self.db)
