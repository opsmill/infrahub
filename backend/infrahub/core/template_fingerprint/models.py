from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TemplateFamily(StrEnum):
    """Derived-value families whose template fingerprints are recorded.

    The values equal the trigger type values of the same families, so an automation name prefix maps
    to a family directly.
    """

    DISPLAY_LABEL_JINJA2 = "display_label_jinja2"
    HUMAN_FRIENDLY_ID = "human_friendly_id"


@dataclass(frozen=True)
class FingerprintKey:
    family: TemplateFamily
    branch: str
    kind: str


@dataclass(frozen=True)
class RecordedFingerprint:
    key: FingerprintKey
    fingerprint: str


@dataclass(frozen=True)
class InsertMissingResult:
    created: int
    skipped_branches: tuple[str, ...]
