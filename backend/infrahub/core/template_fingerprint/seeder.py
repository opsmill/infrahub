from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository

if TYPE_CHECKING:
    from infrahub.core.template_fingerprint.models import RecordedFingerprint
    from infrahub.database import InfrahubDatabase
    from infrahub.schema.storage.branches import RegistrySchemaBranches


class TemplateFingerprintSeeder:
    """Record the template fingerprints of the default branch and of the branches that own their schema.

    A new instance holds no value computed from an older template, so no recompute is submitted, and an existing
    record is never overwritten.
    """

    def __init__(self, db: InfrahubDatabase, schema_branches: RegistrySchemaBranches) -> None:
        self._db = db
        self._schema_branches = schema_branches

    async def seed(self) -> None:
        """Insert the fingerprint records that do not exist yet."""
        async with self._db.start_session() as session:
            await TemplateFingerprintRepository(db=session).insert_missing(records=self._records())

    def _records(self) -> list[RecordedFingerprint]:
        """Return one record per branch and kind for every family, from the schemas the registry holds."""
        collector = TemplateFingerprintCollector(schema_branches=self._schema_branches.in_scope())
        return [record for schema in collector.collect_all() for record in schema.as_records()]
