from prefect import flow
from prefect.client.orchestration import get_client
from prefect.logging import get_run_logger

from infrahub.actions.gather import gather_trigger_action_rules
from infrahub.computed_attribute.gather import (
    gather_trigger_computed_attribute_jinja2,
    gather_trigger_computed_attribute_python,
)
from infrahub.core.merge.stored_schema_reader import DatabaseStoredSchemaReader
from infrahub.core.registry import registry
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.profiles.gather import gather_trigger_profile_refresh
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.schema.storage.loader import StoredSchemaLoader
from infrahub.schema.storage.refresher import RegistryBranchRefresher
from infrahub.trigger.catalogue import builtin_triggers
from infrahub.webhook.gather import gather_trigger_webhook
from infrahub.workers.dependencies import get_database

from .automation_store import PrefectAutomationStore
from .configurator import TriggerConfigurator
from .placeholder_fingerprint_recorder import PlaceholderAutomationParser, PlaceholderFingerprintRecorder
from .setup import template_fingerprint_locks
from .template_trigger_gatherer import TemplateTriggerGatherer


@flow(name="trigger-configure-all", flow_run_name="Configure all triggers")
async def trigger_configure_all() -> None:
    log = get_run_logger()
    database = await get_database()
    async with database.start_session() as db:
        schema_loader = StoredSchemaLoader(
            registry=registry,
            refresher=RegistryBranchRefresher(db=db),
            schema_reader=DatabaseStoredSchemaReader(db=db, schema_manager=registry.schema),
            schema_branches=RegistrySchemaBranches(registry=registry),
        )
        # The triggers gathered outside the family locks read the stored schemas, not the ones loaded at process start.
        await schema_loader.load()
        webhook_trigger = await gather_trigger_webhook(db=db)
        computed_attribute_j2_triggers = await gather_trigger_computed_attribute_jinja2()
        (
            computed_attribute_python_triggers,
            computed_attribute_python_query_triggers,
        ) = await gather_trigger_computed_attribute_python(db=db)
        action_rules = await gather_trigger_action_rules(db=db)
        profile_refresh_triggers = await gather_trigger_profile_refresh()
        other_triggers = (
            computed_attribute_j2_triggers
            + computed_attribute_python_triggers
            + computed_attribute_python_query_triggers
            + builtin_triggers
            + profile_refresh_triggers
            + webhook_trigger
            + action_rules
        )

        async with get_client(sync_client=False) as prefect_client:
            configurator = TriggerConfigurator(
                locks=template_fingerprint_locks,
                schema_loader=schema_loader,
                template_trigger_gatherer=TemplateTriggerGatherer(),
                automations=PrefectAutomationStore(client=prefect_client),
                recorder=PlaceholderFingerprintRecorder(
                    repository=TemplateFingerprintRepository(db=db), parser=PlaceholderAutomationParser()
                ),
            )
            created = await configurator.configure_all(other_triggers=other_triggers)
            log.info(f"Recorded {created} template fingerprints from placeholder automations")
