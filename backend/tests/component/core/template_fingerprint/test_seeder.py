from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.initialization import create_branch
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.models import FingerprintPlan, TemplateFamily
from infrahub.core.template_fingerprint.planner import TemplateFingerprintPlanner
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.core.template_fingerprint.seeder import TemplateFingerprintSeeder
from infrahub.schema.storage.branches import RegistrySchemaBranches
from tests.helpers.schema import save_schema
from tests.helpers.template_fingerprint import DEVICE, FINGERPRINT_SCHEMA, OWNER, schema_variant

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

DIVERGING = "seed-diverging"
EMPTY_PLAN = FingerprintPlan(to_recompute=[], to_record=[], to_delete=[], skipped_identical=[])


def collector() -> TemplateFingerprintCollector:
    return TemplateFingerprintCollector(schema_branches=RegistrySchemaBranches(registry=registry).in_scope())


async def test_seed_records_every_template_so_the_next_update_changes_nothing(
    db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
) -> None:
    await save_schema(db=db, schema=FINGERPRINT_SCHEMA)
    await create_branch(branch_name=DIVERGING, db=db)
    await save_schema(db=db, schema=schema_variant(owner_display_label="{{ code__value }}"), branch_name=DIVERGING)

    await TemplateFingerprintSeeder(db=db, schema_branches=RegistrySchemaBranches(registry=registry)).seed()

    repository = TemplateFingerprintRepository(db=db)
    for family in TemplateFamily:
        schema = collector().collect(family=family)
        records = await repository.get_by_family(family=family)
        assert list(schema.by_branch) == [default_branch.name, DIVERGING]
        for branch_name in schema.by_branch:
            plan = TemplateFingerprintPlanner(
                default_branch=default_branch.name, event_branch=branch_name, branch_deleted=False
            ).plan(schema=schema, recorded=records)
            assert plan == EMPTY_PLAN

    labels = {
        (record.key.branch, record.key.kind): record.fingerprint
        for record in await repository.get_by_family(family=TemplateFamily.DISPLAY_LABEL_JINJA2)
    }
    assert labels[DIVERGING, OWNER] != labels[default_branch.name, OWNER]
    assert labels[DIVERGING, DEVICE] == labels[default_branch.name, DEVICE]
