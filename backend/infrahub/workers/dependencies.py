from typing import Any

from fast_depends import Depends, inject
from infrahub_sdk.client import InfrahubClient
from infrahub_sdk.config import Config

from infrahub import config
from infrahub.components import ComponentType
from infrahub.constants.environment import INSTALLATION_TYPE
from infrahub.core.registry import registry
from infrahub.database import InfrahubDatabase, get_db
from infrahub.events.models import workflow_priority_to_request_priority
from infrahub.execution_priority import get_execution_priority
from infrahub.ldap_auth.service import LDAPAuthService, LDAPAuthServiceCommunity
from infrahub.license.service import LicenseService, LicenseServiceCommunity, LicenseServiceUnavailable
from infrahub.log import get_logger
from infrahub.log_forwarding.service import LogForwardingService, LogForwardingServiceCommunity
from infrahub.permissions.change_check.community import ChangeCheckCommunity
from infrahub.permissions.change_check.interface import ChangeCheck
from infrahub.serve.processes import processes_per_container
from infrahub.services.adapters.cache import InfrahubCache
from infrahub.services.adapters.event import InfrahubEventService
from infrahub.services.adapters.http import InfrahubHTTP
from infrahub.services.adapters.http.httpx import HttpxAdapter
from infrahub.services.adapters.message_bus import InfrahubMessageBus
from infrahub.services.adapters.workflow import InfrahubWorkflow
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.services.adapters.workflow.worker import WorkflowWorkerExecution
from infrahub.services.component import InfrahubComponent
from infrahub.telemetry.resources import ProcessResources, PsutilMachine
from infrahub.tls.registry import TlsContextRegistry

log = get_logger()

_singletons: dict[str, Any] = {}


def clear_singletons() -> None:
    """Drop every cached singleton."""
    _singletons.clear()


def set_component_type(component_type: ComponentType) -> None:
    if "component_type" not in _singletons:
        _singletons["component_type"] = component_type


def get_component_type() -> ComponentType:
    try:
        return _singletons["component_type"]
    except KeyError as exc:
        raise ValueError("Component type is not set. It needs to be initialized before working with services.") from exc


def build_client() -> InfrahubClient:
    client_config = Config(address=config.SETTINGS.main.infrahub_address, retry_on_failure=True)
    # Only a bound priority replaces the default priority that the environment can set for every client.
    priority = workflow_priority_to_request_priority(get_execution_priority())
    if priority is not None:
        client_config.priority = priority
    tls_regsistry = get_tls_registry()
    # No force_verify: `http.tls_insecure` outranks the CA bundle for every component, so a bundle that
    # stays configured next to it does not put verification back on.
    ssl_context = tls_regsistry.get(
        insecure=config.SETTINGS.http.tls_insecure, ca_bundle=config.SETTINGS.http.tls_ca_bundle
    )
    client_config.set_ssl_context(context=ssl_context)
    client = InfrahubClient(config=client_config)
    # Populate client schema cache using our internal schema cache
    if registry.schema:
        for branch in registry.schema.get_branches():
            client.schema.set_cache(schema=registry.schema.get_sdk_schema_branch(name=branch), branch=branch)

    return client


@inject
def get_client(client: InfrahubClient = Depends(build_client)) -> InfrahubClient:  # noqa: B008
    return client


def build_installation_type() -> str:
    return INSTALLATION_TYPE


@inject
def get_installation_type(installation_type: str = Depends(build_installation_type)) -> str:
    return installation_type


async def build_database(singleton: bool = True) -> InfrahubDatabase:
    if not singleton or "database" not in _singletons:
        db = InfrahubDatabase(
            driver=await get_db(retry=5),
            writer_read_priorities=frozenset(config.SETTINGS.database.writer_read_priorities),
        )

        if singleton:
            _singletons["database"] = db

        return db

    return _singletons["database"]


@inject
async def get_database(database: InfrahubDatabase = Depends(build_database)) -> InfrahubDatabase:  # noqa: B008
    return database


async def build_cache() -> InfrahubCache:
    if "cache" not in _singletons:
        _singletons["cache"] = config.OVERRIDE.cache or await InfrahubCache.new_from_driver(
            driver=config.SETTINGS.cache.driver
        )
    return _singletons["cache"]


@inject
async def get_cache(cache: InfrahubCache = Depends(build_cache)) -> InfrahubCache:  # noqa: B008
    return cache


async def build_message_bus() -> InfrahubMessageBus:
    if "message_bus" not in _singletons:
        _singletons["message_bus"] = config.OVERRIDE.message_bus or (
            await InfrahubMessageBus.new_from_driver(
                component_type=get_component_type(), driver=config.SETTINGS.broker.driver
            )
        )
    return _singletons["message_bus"]


@inject
async def get_message_bus(message_bus: InfrahubMessageBus = Depends(build_message_bus)) -> InfrahubMessageBus:  # noqa: B008
    return message_bus


async def build_event_service() -> InfrahubEventService:
    if "event_service" not in _singletons:
        _singletons["event_service"] = InfrahubEventService(message_bus=await get_message_bus())
    return _singletons["event_service"]


@inject
async def get_event_service(event_service: InfrahubEventService = Depends(build_event_service)) -> InfrahubEventService:  # noqa: B008
    return event_service


def build_workflow() -> InfrahubWorkflow:
    if "workflow" not in _singletons:
        _singletons["workflow"] = config.OVERRIDE.workflow or (
            WorkflowWorkerExecution(tls_registry=build_tls_registry())
            if config.SETTINGS.workflow.driver == config.WorkflowDriver.WORKER
            else WorkflowLocalExecution()
        )
    return _singletons["workflow"]


@inject
def get_workflow(workflow: InfrahubWorkflow = Depends(build_workflow)) -> InfrahubWorkflow:  # noqa: B008
    return workflow


def build_tls_registry() -> TlsContextRegistry:
    if "tls_registry" not in _singletons:
        _singletons["tls_registry"] = TlsContextRegistry()
    return _singletons["tls_registry"]


@inject
def get_tls_registry(tls_registry: TlsContextRegistry = Depends(build_tls_registry)) -> TlsContextRegistry:  # noqa: B008
    return tls_registry


def build_http_service() -> InfrahubHTTP:
    if "http_service" not in _singletons:
        _singletons["http_service"] = HttpxAdapter(tls_registry=build_tls_registry())
    return _singletons["http_service"]


@inject
def get_http(http_service: InfrahubHTTP = Depends(build_http_service)) -> InfrahubHTTP:  # noqa: B008
    return http_service


async def build_component() -> InfrahubComponent:
    if "component" not in _singletons:
        _singletons["component"] = await InfrahubComponent.new(
            cache=await get_cache(),
            component_type=get_component_type(),
            db=await get_database(),
            message_bus=await get_message_bus(),
            process_resources=ProcessResources(
                machine=PsutilMachine(), processes_per_container=processes_per_container()
            ),
        )
    return _singletons["component"]


@inject
async def get_component(component: InfrahubComponent = Depends(build_component)) -> InfrahubComponent:  # noqa: B008
    return component


def build_log_forwarding_service() -> LogForwardingService:
    if "log_forwarding_service" not in _singletons:
        _singletons["log_forwarding_service"] = LogForwardingServiceCommunity()
    return _singletons["log_forwarding_service"]


@inject
def get_log_forwarding_service(
    log_forwarding_service: LogForwardingService = Depends(build_log_forwarding_service),  # noqa: B008
) -> LogForwardingService:
    return log_forwarding_service


def build_ldap_auth_service() -> LDAPAuthService:
    if "ldap_auth_service" not in _singletons:
        _singletons["ldap_auth_service"] = LDAPAuthServiceCommunity()
    return _singletons["ldap_auth_service"]


@inject
def get_ldap_auth_service(
    ldap_auth_service: LDAPAuthService = Depends(build_ldap_auth_service),  # noqa: B008
) -> LDAPAuthService:
    return ldap_auth_service


def build_change_check() -> ChangeCheck:
    if "change_check" not in _singletons:
        _singletons["change_check"] = ChangeCheckCommunity()
    return _singletons["change_check"]


@inject
def get_change_check(change_check: ChangeCheck = Depends(build_change_check)) -> ChangeCheck:  # noqa: B008
    return change_check


def build_license_service() -> LicenseService:
    if "license_service" not in _singletons:
        _singletons["license_service"] = LicenseServiceCommunity()
    return _singletons["license_service"]


@inject
def _resolve_license_service(
    license_service: LicenseService = Depends(build_license_service),  # noqa: B008
) -> LicenseService:
    return license_service


def get_license_service() -> LicenseService:
    """Return the license service, or when it cannot be built a stand-in that allows every start and reports unknown."""
    if (unavailable := _singletons.get("license_service_unavailable")) is not None:
        return unavailable
    try:
        return _resolve_license_service()
    # Top-level boundary: a defect while building a replaceable license service must not fail a startup or a request.
    except Exception:
        log.exception("The license service could not be built; reporting the license state as unknown")
        unavailable = LicenseServiceUnavailable()
        _singletons["license_service_unavailable"] = unavailable
        return unavailable
