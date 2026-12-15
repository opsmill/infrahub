from __future__ import annotations

from typing import TYPE_CHECKING, assert_never

from infrahub.core.template_fingerprint.models import SchemaFingerprints, TemplateFamily

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch


class TemplateFingerprintCollector:
    """Compute the template fingerprints of the default branch and of the branches that own their schema."""

    def __init__(self, schema_manager: SchemaManager, default_branch: str, altered_branches: Sequence[str]) -> None:
        self._schema_manager = schema_manager
        self._branch_names = [default_branch, *altered_branches]

    def collect(self, family: TemplateFamily) -> SchemaFingerprints:
        """Return the fingerprint of each template of the family, by branch then by kind."""
        return SchemaFingerprints(
            family=family,
            by_branch={
                name: self._branch_fingerprints(
                    family=family, schema_branch=self._schema_manager.get_schema_branch(name=name)
                )
                for name in self._branch_names
            },
        )

    def _branch_fingerprints(self, family: TemplateFamily, schema_branch: SchemaBranch) -> dict[str, str]:
        """Return the fingerprint of each kind that declares a template of the family in one schema branch."""
        match family:
            case TemplateFamily.DISPLAY_LABEL_JINJA2:
                return {
                    kind: label.get_hash() for kind, label in schema_branch.display_labels.get_template_nodes().items()
                }
            case TemplateFamily.HUMAN_FRIENDLY_ID:
                return {kind: hfid.get_hash() for kind, hfid in schema_branch.hfids.get_template_nodes().items()}
            case _:
                assert_never(family)
