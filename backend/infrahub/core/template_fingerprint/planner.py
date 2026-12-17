from __future__ import annotations

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    FingerprintPlan,
    RecordedFingerprint,
    SchemaFingerprints,
    TemplateFamily,
)


class TemplateFingerprintPlanner:
    """Plan the work of one template family after a schema update.

    A fingerprint is the hash of the template that a kind declares in the schema of a branch; node data never
    changes it. A record keeps, for one branch and one kind, the last fingerprint handled, which is not the state
    of the derived values on the nodes.
    """

    def __init__(self, default_branch: str, event_branch: str | None, branch_deleted: bool) -> None:
        self._default_branch = default_branch
        self._event_branch = event_branch
        self._branch_deleted = branch_deleted

    def plan(self, schema: SchemaFingerprints, recorded: list[RecordedFingerprint]) -> FingerprintPlan:
        """Delete stale records on every branch; recompute and record only the event branch.

        A branch enters or leaves the scope through an update of the default branch, so its own flow never sees it.
        """
        to_delete = self._stale_keys(schema=schema, recorded=recorded)
        event_branch = self._event_branch
        if self._branch_deleted or event_branch is None or event_branch not in schema.by_branch:
            return FingerprintPlan(to_recompute=[], to_record=[], to_delete=to_delete, skipped_identical=[])

        changed = self._changed_fingerprints(event_branch=event_branch, schema=schema, recorded=recorded)
        identical = [
            kind
            for kind, fingerprint in changed.items()
            if self._matches_default(event_branch=event_branch, kind=kind, fingerprint=fingerprint, schema=schema)
        ]
        return FingerprintPlan(
            to_recompute=[kind for kind in changed if kind not in identical],
            to_record=self._records(family=schema.family, event_branch=event_branch, fingerprints=changed),
            to_delete=to_delete,
            skipped_identical=identical,
        )

    def _stale_keys(self, schema: SchemaFingerprints, recorded: list[RecordedFingerprint]) -> list[FingerprintKey]:
        """Keys of the records whose kind has no template in the schema of their branch."""
        return [record.key for record in recorded if record.key.kind not in schema.by_branch.get(record.key.branch, {})]

    def _changed_fingerprints(
        self, event_branch: str, schema: SchemaFingerprints, recorded: list[RecordedFingerprint]
    ) -> dict[str, str]:
        """Fingerprints of the event branch that differ from its records, by kind in alphabetical order."""
        recorded_by_kind = {
            record.key.kind: record.fingerprint for record in recorded if record.key.branch == event_branch
        }
        return {
            kind: fingerprint
            for kind, fingerprint in sorted(schema.by_branch[event_branch].items())
            if recorded_by_kind.get(kind) != fingerprint
        }

    def _matches_default(self, event_branch: str, kind: str, fingerprint: str, schema: SchemaFingerprints) -> bool:
        """Whether a branch other than the default one uses the same template as the default branch."""
        return (
            event_branch != self._default_branch
            and schema.by_branch.get(self._default_branch, {}).get(kind) == fingerprint
        )

    def _records(
        self, family: TemplateFamily, event_branch: str, fingerprints: dict[str, str]
    ) -> list[RecordedFingerprint]:
        """Records of the event branch that store the given fingerprints."""
        return [
            RecordedFingerprint(
                key=FingerprintKey(family=family, branch=event_branch, kind=kind), fingerprint=fingerprint
            )
            for kind, fingerprint in fingerprints.items()
        ]
