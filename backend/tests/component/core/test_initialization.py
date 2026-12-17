from uuid import UUID

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.initialization import first_time_initialization, get_root_node, reset_deployment_id
from infrahub.core.preferences.repository import PreferenceRepository
from infrahub.core.schema import SchemaRoot, core_models, internal_schema
from infrahub.core.schema.definitions.deprecated import deprecated_models
from infrahub.core.template_fingerprint.models import TemplateFamily
from infrahub.core.template_fingerprint.planner import TemplateFingerprintPlanner
from infrahub.database import InfrahubDatabase
from infrahub.trigger.setup import template_fingerprint_locks
from infrahub.workflows.initialization import seed_template_fingerprints, setup_task_manager_identifiers
from tests.helpers.template_fingerprint import (
    DEVICE,
    OWNER,
    TAG,
    TemplateFingerprintTestBase,
    schema_variant,
)


async def test_first_time_initialization(db: InfrahubDatabase, default_branch: Branch) -> None:
    await first_time_initialization(db=db)
    assert True


async def test_first_time_initialization_does_not_seed_preferences(
    db: InfrahubDatabase, delete_all_nodes_in_db: None
) -> None:
    """A fresh install seeds NO preference row.

    Preferences reads never create, and there is no init seed — a Preference row exists only after
    the first write.
    """
    # delete_all_nodes_in_db leaves a truly empty graph, so first_time_initialization runs against
    # a fresh install and builds its own Root.
    await first_time_initialization(db=db)

    assert await PreferenceRepository(db=db).get_all() == []


async def test_first_time_initialization_converges_core_schema(db: InfrahubDatabase, default_branch: Branch) -> None:
    """A fresh installation must persist the schema shape the upgrade flow builds as its candidate.

    The candidate includes the deprecated overlay, so the core-schema diff starts out empty.
    """
    await first_time_initialization(db=db)

    branch_schema = await registry.schema.load_schema_from_db(db=db, branch=default_branch)
    candidate_schema = branch_schema.duplicate()
    candidate_schema.load_schema(schema=SchemaRoot(**internal_schema))
    candidate_schema.load_schema(schema=SchemaRoot(**core_models))
    candidate_schema.load_schema(schema=SchemaRoot(**deprecated_models))
    candidate_schema.process()

    assert branch_schema.diff(other=candidate_schema).all == []


async def test_reset_deployment_id_generates_new_uuid(db: InfrahubDatabase, default_branch: Branch) -> None:
    root_before = await get_root_node(db=db)
    original = str(root_before.get_uuid())

    old_uuid, new_uuid = await reset_deployment_id(db=db)

    assert old_uuid == original
    assert new_uuid != original
    UUID(new_uuid)

    root_after = await get_root_node(db=db)
    assert str(root_after.get_uuid()) == new_uuid


async def test_reset_deployment_id_with_explicit_value(db: InfrahubDatabase, default_branch: Branch) -> None:
    explicit = "11111111-2222-3333-4444-555555555555"

    _, new_uuid = await reset_deployment_id(db=db, new_uuid=explicit)

    assert new_uuid == explicit
    root_after = await get_root_node(db=db)
    assert str(root_after.get_uuid()) == explicit


async def test_reset_deployment_id_rejects_unchanged_value(db: InfrahubDatabase, default_branch: Branch) -> None:
    root = await get_root_node(db=db)
    current = str(root.get_uuid())

    with pytest.raises(ValueError, match="must be different"):
        await reset_deployment_id(db=db, new_uuid=current)


SEED_BRANCHES = ["main", "seed-diverging"]


class TestFirstStartTemplateFingerprints(TemplateFingerprintTestBase):
    @staticmethod
    def template_kinds(family: TemplateFamily, branch_name: str) -> set[str]:
        schema_branch = registry.schema.get_schema_branch(name=branch_name)
        match family:
            case TemplateFamily.DISPLAY_LABEL_JINJA2:
                return set(schema_branch.display_labels.get_template_nodes())
            case TemplateFamily.HUMAN_FRIENDLY_ID:
                return set(schema_branch.hfids.get_template_nodes())

    async def test_first_start_records_every_template_and_next_update_recomputes_nothing(
        self, db: InfrahubDatabase, fingerprint_schema: None
    ) -> None:
        await self.create_branch_with_schema(
            db=db, branch_name=SEED_BRANCHES[1], schema=schema_variant(owner_display_label="{{ code__value }}")
        )
        await self.delete_all_records(db=db)

        async with template_fingerprint_locks():
            await setup_task_manager_identifiers()
            await seed_template_fingerprints(db=db)

        for family in TemplateFamily:
            records = await self.recorded(db=db, family=family)
            keys = sorted((record.key.branch, record.key.kind) for record in records)
            assert keys == sorted(
                (branch_name, kind)
                for branch_name in SEED_BRANCHES
                for kind in self.template_kinds(family=family, branch_name=branch_name)
            )
            assert {(branch_name, kind) for branch_name in SEED_BRANCHES for kind in (OWNER, DEVICE)} <= set(keys)
            assert TAG not in {kind for _, kind in keys}

            for branch_name in SEED_BRANCHES:
                plan = TemplateFingerprintPlanner(
                    default_branch="main", event_branch=branch_name, branch_deleted=False
                ).plan(schema=self.collector().collect(family=family), recorded=records)
                assert plan.to_recompute == []
                assert plan.to_record == []

        labels = {
            (record.key.branch, record.key.kind): record.fingerprint
            for record in await self.recorded(db=db, family=TemplateFamily.DISPLAY_LABEL_JINJA2)
        }
        assert labels[SEED_BRANCHES[1], OWNER] != labels["main", OWNER]
        assert labels[SEED_BRANCHES[1], DEVICE] == labels["main", DEVICE]
