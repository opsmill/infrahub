from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector

if TYPE_CHECKING:
    from infrahub.core.template_fingerprint.models import SchemaFingerprints, TemplateFamily
    from infrahub.schema.storage.branches import RegistrySchemaBranches


class SchemaFingerprintReader:
    """Read the template fingerprints of the branches in scope from the schemas the registry holds at call time."""

    def __init__(self, schema_branches: RegistrySchemaBranches) -> None:
        self._schema_branches = schema_branches

    def collect(self, family: TemplateFamily) -> SchemaFingerprints:
        return TemplateFingerprintCollector(schema_branches=self._schema_branches.in_scope()).collect(family=family)
