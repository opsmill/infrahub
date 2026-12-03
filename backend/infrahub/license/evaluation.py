from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from infrahub.core.constants import NULL_VALUE
from infrahub.core.query import Query, QueryType
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import DatabaseError

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase

_STARTED_AT_LABEL = "started_at"


@dataclass(frozen=True)
class EvaluationStartQueryResult:
    started_at: datetime | None
    """First instant of the evaluation in UTC, or None when no start is recorded."""


def _parse_started_at(value: object) -> datetime | None:
    if value is None or value == NULL_VALUE:
        return None
    if not isinstance(value, str):
        raise DatabaseError(f"The evaluation start on the Root node is not text: {value!r}")
    return Timestamp(value).to_datetime().astimezone(UTC)


class _EvaluationStartQuery(Query):
    def get_data(self) -> EvaluationStartQueryResult:
        """Return the evaluation start the query read or stored.

        Raises:
            DatabaseError: When the database has no Root node, or the stored value is not text.

        """
        result = self.get_result()
        if result is None:
            raise DatabaseError("The database has no Root node to hold the evaluation start.")
        return EvaluationStartQueryResult(started_at=_parse_started_at(result.get(_STARTED_AT_LABEL)))


class EvaluationStartRecordQuery(_EvaluationStartQuery):
    """Store the evaluation start on the Root node unless one is stored already, and return the stored value."""

    name = "license_evaluation_start_record"
    type = QueryType.WRITE

    def __init__(self, started_at: str) -> None:
        super().__init__()
        self.params["started_at"] = started_at
        self.params["null_value"] = NULL_VALUE
        # Writing a throwaway property locks the node before the read, so concurrent records store one value.
        query = """
        MATCH (root:Root)
        SET root._license_lock = true
        REMOVE root._license_lock
        WITH root
        SET root.evaluation_started_at = CASE
            WHEN root.evaluation_started_at IS NULL OR root.evaluation_started_at = $null_value THEN $started_at
            ELSE root.evaluation_started_at
        END
        WITH root.evaluation_started_at AS %(label)s
        """ % {"label": _STARTED_AT_LABEL}
        self.add_to_query(query)
        self.return_labels = [_STARTED_AT_LABEL]


class EvaluationStartGetQuery(_EvaluationStartQuery):
    name = "license_evaluation_start_get"
    type = QueryType.READ

    def __init__(self) -> None:
        super().__init__()
        query = """
        MATCH (root:Root)
        WITH root.evaluation_started_at AS %(label)s
        """ % {"label": _STARTED_AT_LABEL}
        self.add_to_query(query)
        self.return_labels = [_STARTED_AT_LABEL]


class EvaluationStartRepository:
    """The first start of an evaluation, kept on the Root node for a replacing license service."""

    def __init__(self, db: InfrahubDatabase) -> None:
        self._db = db

    async def record(self, at: datetime) -> datetime:
        """Store ``at`` as the evaluation start unless one is stored already, and return the stored start.

        Raises:
            ValueError: When ``at`` is not timezone-aware.
            DatabaseError: When the database has no Root node, or the stored value is not text.

        """
        if at.utcoffset() is None:
            raise ValueError(f"The evaluation start must be a timezone-aware datetime, got {at!r}")
        query = EvaluationStartRecordQuery(started_at=Timestamp(at.isoformat()).to_string())
        await query.execute(db=self._db)
        started_at = query.get_data().started_at
        if started_at is None:
            raise DatabaseError("The evaluation start was not stored on the Root node.")
        return started_at

    async def get(self) -> datetime | None:
        """Return the stored evaluation start, or None when none is stored.

        Raises:
            DatabaseError: When the database has no Root node, or the stored value is not text.

        """
        query = EvaluationStartGetQuery()
        await query.execute(db=self._db)
        return query.get_data().started_at
