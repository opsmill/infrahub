from __future__ import annotations

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    InsertMissingResult,
    RecordedFingerprint,
    TemplateFamily,
)


class InMemoryFingerprintStore:
    """Hold template fingerprint records in memory, with the read and write results of the database repository."""

    def __init__(self, records: list[RecordedFingerprint]) -> None:
        self.records: dict[FingerprintKey, str] = {record.key: record.fingerprint for record in records}

    async def get_by_family(self, family: TemplateFamily) -> list[RecordedFingerprint]:
        return [
            RecordedFingerprint(key=key, fingerprint=fingerprint)
            for key, fingerprint in self.records.items()
            if key.family == family
        ]

    async def upsert(self, records: list[RecordedFingerprint]) -> tuple[str, ...]:
        self.records.update({record.key: record.fingerprint for record in records})
        return ()

    async def insert_missing(self, records: list[RecordedFingerprint]) -> InsertMissingResult:
        missing = {record.key: record.fingerprint for record in records if record.key not in self.records}
        self.records.update(missing)
        return InsertMissingResult(created=len(missing), skipped_branches=())

    async def delete(self, keys: list[FingerprintKey]) -> None:
        for key in keys:
            self.records.pop(key, None)

    def by_key(self, family: TemplateFamily) -> dict[tuple[str, str], str]:
        """Return the fingerprint of each record of the family, by branch and kind."""
        return {
            (key.branch, key.kind): fingerprint for key, fingerprint in self.records.items() if key.family == family
        }
