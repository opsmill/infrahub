from __future__ import annotations

from typing import TYPE_CHECKING, assert_never

from infrahub.core.template_fingerprint.models import SchemaFingerprints, TemplateFamily

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.schema.schema_branch import SchemaBranch


class TemplateFingerprintCollector:
    """Compute the template fingerprints of the given schema branches, by branch name."""

    def __init__(self, schema_branches: Mapping[str, SchemaBranch]) -> None:
        self._schema_branches = schema_branches

    def collect(self, family: TemplateFamily) -> SchemaFingerprints:
        """Return the fingerprint of each template of the family, by branch then by kind."""
        return SchemaFingerprints(
            family=family,
            by_branch={
                name: self._branch_fingerprints(family=family, schema_branch=schema_branch)
                for name, schema_branch in self._schema_branches.items()
            },
        )

    def collect_all(self) -> list[SchemaFingerprints]:
        """Return the fingerprints of every family."""
        return [self.collect(family=family) for family in TemplateFamily]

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
