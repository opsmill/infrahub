from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from infrahub.core.template_fingerprint.models import FingerprintKey, RecordedFingerprint, TemplateFamily
from infrahub.log import get_logger
from infrahub.trigger.constants import HASH_MARKER, NAME_SEPARATOR

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from prefect.events.schemas.automations import Automation

    from infrahub.core.template_fingerprint.models import InsertMissingResult, SchemaFingerprints


class MissingFingerprintWriter(Protocol):
    async def insert_missing(self, records: list[RecordedFingerprint]) -> InsertMissingResult: ...


BY_SEGMENT = "by"
# <branch>, <kind>, "by", <kind>: the branch name may itself contain the separator, so split from the right.
NAME_SEGMENT_SPLITS = 3


class PlaceholderAutomationParser:
    """Read the template fingerprint held by a display label or HFID automation of a kind on itself.

    A placeholder and a peer automation of a kind on itself both hold the hash of the template of that kind.
    """

    def parse(
        self, automation: Automation, in_scope: Mapping[TemplateFamily, frozenset[str]]
    ) -> RecordedFingerprint | None:
        """Return the fingerprint held by a display label or HFID automation of a kind on itself, or None for any other."""
        family = self._family_of(automation.name)
        if family is None:
            return None

        branch_and_kind = self._branch_and_kind(name=automation.name, family=family)
        fingerprint = self._fingerprint(description=automation.description)
        if branch_and_kind is None or fingerprint is None:
            return None

        branch, kind = branch_and_kind
        if branch not in in_scope.get(family, frozenset()):
            return None

        return RecordedFingerprint(key=FingerprintKey(family=family, branch=branch, kind=kind), fingerprint=fingerprint)

    def _family_of(self, name: str) -> TemplateFamily | None:
        """Return the family whose prefix starts the automation name, or None when no family matches."""
        for family in TemplateFamily:
            if name.startswith(f"{family.value}{NAME_SEPARATOR}"):
                return family
        return None

    def _branch_and_kind(self, name: str, family: TemplateFamily) -> tuple[str, str] | None:
        """Return the branch and the kind named by a placeholder automation, or None when the name has another shape."""
        segments = name.removeprefix(f"{family.value}{NAME_SEPARATOR}").rsplit(NAME_SEPARATOR, NAME_SEGMENT_SPLITS)
        if len(segments) != NAME_SEGMENT_SPLITS + 1:
            return None
        branch, target_kind, by_segment, node_kind = segments
        if not branch or by_segment != BY_SEGMENT or target_kind != node_kind:
            return None
        return branch, node_kind

    def _fingerprint(self, description: str) -> str | None:
        """Return the fingerprint after the hash marker of the description, or None when it is missing or empty."""
        _, marker, fingerprint = description.rpartition(HASH_MARKER)
        fingerprint = fingerprint.strip()
        if not marker or not fingerprint:
            return None
        return fingerprint


class PlaceholderFingerprintRecorder:
    """Record the fingerprints held by display label and HFID placeholder automations.

    Only needed while an instance may still hold placeholder automations created by an earlier release.
    """

    def __init__(self, repository: MissingFingerprintWriter, parser: PlaceholderAutomationParser) -> None:
        self._repository = repository
        self._parser = parser

    async def record_missing(self, automations: Sequence[Automation], schemas: Sequence[SchemaFingerprints]) -> int:
        """Record the fingerprints that have no record yet, and return the number of records created."""
        log = get_logger()
        in_scope = self._branches_in_scope(schemas=schemas)
        records: list[RecordedFingerprint] = []
        for automation in automations:
            record = self._parser.parse(automation=automation, in_scope=in_scope)
            if record is None:
                log.debug(f"Automation {automation.name} is not a placeholder with a fingerprint to record")
                continue
            records.append(record)

        result = await self._repository.insert_missing(records=records)
        if result.skipped_branches:
            log.debug(f"Placeholder fingerprints not recorded for branches {list(result.skipped_branches)}")
        return result.created

    def _branches_in_scope(self, schemas: Sequence[SchemaFingerprints]) -> dict[TemplateFamily, frozenset[str]]:
        """Return, for each family, the branches whose schema the family covers."""
        branches: dict[TemplateFamily, set[str]] = {family: set() for family in TemplateFamily}
        for schema in schemas:
            branches[schema.family].update(schema.by_branch)
        return {family: frozenset(names) for family, names in branches.items()}
