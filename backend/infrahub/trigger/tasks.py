from prefect import flow
from prefect.client.orchestration import get_client
from prefect.logging import get_run_logger

from infrahub.actions.gather import gather_trigger_action_rules
from infrahub.computed_attribute.gather import (
    gather_trigger_computed_attribute_jinja2,
    gather_trigger_computed_attribute_python,
)
from infrahub.core.registry import registry
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.models import TemplateFamily
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.gather import gather_trigger_display_labels_jinja2
from infrahub.hfid.gather import gather_trigger_hfid
from infrahub.profiles.gather import gather_trigger_profile_refresh
from infrahub.trigger.catalogue import builtin_triggers
from infrahub.webhook.gather import gather_trigger_webhook
from infrahub.workers.dependencies import get_database

from .placeholder_fingerprint_recorder import PlaceholderAutomationParser, PlaceholderFingerprintRecorder
from .setup import gather_all_automations, setup_triggers, template_fingerprint_locks


@flow(name="trigger-configure-all", flow_run_name="Configure all triggers")
async def trigger_configure_all() -> None:
    log = get_run_logger()
    database = await get_database()
    async with database.start_session() as db:
        recorder = PlaceholderFingerprintRecorder(
            repository=TemplateFingerprintRepository(db=db), parser=PlaceholderAutomationParser()
        )
        webhook_trigger = await gather_trigger_webhook(db=db)
        computed_attribute_j2_triggers = await gather_trigger_computed_attribute_jinja2()
        (
            computed_attribute_python_triggers,
            computed_attribute_python_query_triggers,
        ) = await gather_trigger_computed_attribute_python(db=db)
        action_rules = await gather_trigger_action_rules(db=db)
        profile_refresh_triggers = await gather_trigger_profile_refresh()

        async with get_client(sync_client=False) as prefect_client, template_fingerprint_locks():
            # The display label and HFID definitions are read under the family locks, so a setup for a newer schema
            # cannot write its automations between this read and the write that would overwrite them.
            collector = TemplateFingerprintCollector(
                schema_manager=registry.schema,
                default_branch=registry.default_branch,
                altered_branches=registry.get_altered_schema_branches(),
            )
            display_label_triggers = await gather_trigger_display_labels_jinja2()
            human_friendly_id_triggers = await gather_trigger_hfid()
            triggers = (
                computed_attribute_j2_triggers
                + computed_attribute_python_triggers
                + computed_attribute_python_query_triggers
                + display_label_triggers
                + human_friendly_id_triggers
                + builtin_triggers
                + profile_refresh_triggers
                + webhook_trigger
                + action_rules
            )

            # The fingerprints commit before any automation is deleted, so an interrupted run loses none of them.
            created = await recorder.record_missing(
                automations=await gather_all_automations(client=prefect_client),
                schemas=[collector.collect(family=family) for family in TemplateFamily],
            )
            log.info(f"Recorded {created} template fingerprints from placeholder automations")
            await setup_triggers(client=prefect_client, triggers=triggers, force_update=True)
