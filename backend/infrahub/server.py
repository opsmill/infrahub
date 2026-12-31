import logging
import os
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from asgi_correlation_id import CorrelationIdMiddleware
from asgi_correlation_id.context import correlation_id
from fastapi import FastAPI, Request, Response
from fastapi.logger import logger
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from infrahub_sdk.exceptions import TimestampFormatError
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Span
from starlette_exporter import PrometheusMiddleware, handle_metrics

from infrahub import __version__, config
from infrahub.api import router as api
from infrahub.api.admission.factory import build_admission_controller
from infrahub.api.admission.middleware import AdmissionMiddleware
from infrahub.api.admission.observers import (
    AdmissionMetricsObserver,
    SlotPoolMetricsObserver,
    SustainedLoadMetricsObserver,
)
from infrahub.api.exception_handlers import generic_api_exception_handler, log_forwarding_exception_handler
from infrahub.api.request_priority import RequestPriorityMiddleware
from infrahub.components import ComponentType
from infrahub.constants.environment import INSTALLATION_TYPE
from infrahub.core.initialization import initialization
from infrahub.core.merge.failure_identifier import scan_for_failed_merges
from infrahub.core.registry import registry
from infrahub.database.graph import validate_graph_version
from infrahub.dependencies.registry import build_component_registry
from infrahub.exceptions import Error, ForwardableError, ValidationError
from infrahub.graphql.api.endpoints import router as graphql_router
from infrahub.license.service import LicenseStatusReader, run_license_startup
from infrahub.license.startup import ensure_license_allows_start
from infrahub.lock import initialize_lock
from infrahub.log import clear_log_context, get_logger, set_log_data
from infrahub.middleware import ConditionalGZipMiddleware, InfrahubCORSMiddleware
from infrahub.prefect_plugin.hooks import prefect_environment_summary, prefect_environment_warnings
from infrahub.prefect_plugin.startup import ensure_plugin_ran
from infrahub.schema.export.runner import build_schema_export_runner
from infrahub.services import InfrahubServices
from infrahub.storage import InfrahubObjectStorage
from infrahub.storage_encryption.codec import build_storage_codec
from infrahub.trace import add_span_exception, configure_trace, get_traceid, mask_recording_span_attributes
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import (
    get_cache,
    get_component,
    get_database,
    get_http,
    get_installation_type,
    get_license_service,
    get_log_forwarding_service,
    get_message_bus,
    get_workflow,
    set_component_type,
)

CURRENT_DIRECTORY = Path(__file__).parent.resolve()

REQUEST_DURATION_BUCKETS = [0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 1200]


async def app_initialization(application: FastAPI, enable_scheduler: bool = True) -> None:
    ensure_plugin_ran()
    config.SETTINGS.initialize_and_exit()
    _validate_feature_selection(configuration=config.SETTINGS.active_settings)
    license_service = get_license_service()
    ensure_license_allows_start(service=license_service)
    # One reader per process, so a failing license service is logged once per error type, not on every request.
    application.state.license_status_reader = LicenseStatusReader(service=license_service)
    for warning in prefect_environment_warnings():
        log.warning(warning)
    if summary := prefect_environment_summary():
        log.info(summary)
    storage_codec = build_storage_codec(storage=config.SETTINGS.storage, security=config.SETTINGS.security)

    # Build the admission controller once here, at startup, and publish it (with the kill-switch)
    # on app.state for AdmissionMiddleware to read. Constructing it at the app entry
    # point keeps settings resolution and the controller's object graph out of the middleware, and
    # naming the metric sinks here keeps them out of the admission internals' import chain.
    application.state.admission_controller = build_admission_controller(
        settings=config.SETTINGS.active_settings,
        admission_observers=[AdmissionMetricsObserver()],
        slot_pool_observers=[SlotPoolMetricsObserver()],
        retry_policy_observers=[SustainedLoadMetricsObserver()],
    )
    application.state.admission_enabled = config.SETTINGS.api.backpressure_enabled
    application.state.schema_export_runner = build_schema_export_runner(schema_registry=registry)

    # Initialize trace
    if config.SETTINGS.trace.enable:
        configure_trace(
            service="infrahub-server",
            version=__version__,
            exporter_type=config.SETTINGS.trace.exporter_type,
            sample_ratio=config.SETTINGS.trace.sample_ratio,
            exporter_endpoint=config.SETTINGS.trace.exporter_endpoint,
            exporter_protocol=config.SETTINGS.trace.exporter_protocol,
            insecure=config.SETTINGS.trace.insecure,
            tls_insecure=config.SETTINGS.trace.tls_insecure,
            tls_ca_bundle=config.SETTINGS.trace.tls_ca_bundle,
        )

    component_type = ComponentType.API_SERVER
    set_component_type(component_type=component_type)

    # Initialize database Driver and load local registry
    database = application.state.db = await get_database()

    build_component_registry()

    workflow = get_workflow()
    message_bus = await get_message_bus()
    cache = await get_cache()
    component = await get_component()
    http_service = get_http()
    log_forwarding = get_log_forwarding_service()
    service = await InfrahubServices.new(
        cache=cache,
        database=database,
        message_bus=message_bus,
        workflow=workflow,
        component=component,
        component_type=component_type,
        http=http_service,
        log_forwarding=log_forwarding,
    )
    await log_forwarding.start()
    initialize_lock(service=service)
    # We must initialize DB after initialize lock
    async with application.state.db.start_session() as db:
        is_initial_setup = await initialization(db=db, add_database_indexes=True)
        registry.storage = await InfrahubObjectStorage.init(settings=config.SETTINGS.storage, codec=storage_codec)
        # Detect a failed merge, best effort to not block startup
        try:
            await scan_for_failed_merges(db=db, service=service)
        except Exception:
            log.exception("Failed-merge detection on startup failed; the recurring scan will retry")

    async with database.start_session() as dbs:
        await validate_graph_version(db=dbs)
        await run_license_startup(service=license_service, db=dbs)

    # Initialize the workflow after the registry has been setup
    await service.initialize_workflow(is_initial_setup=is_initial_setup)

    application.state.service = service

    if enable_scheduler:
        await service.scheduler.start_schedule()


async def shutdown(application: FastAPI) -> None:
    application.state.schema_export_runner.shutdown()
    await application.state.service.shutdown()
    await application.state.db.close()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator:
    await app_initialization(application)
    yield
    await shutdown(application)


app = FastAPI(
    title="Infrahub",
    version=__version__,
    lifespan=lifespan,
    openapi_url="/api/openapi.json",
    docs_url=None,
    redoc_url=None,
    # The OpenTelemetry instrumentation added below traces each request, so FastAPI's own telemetry stays off.
    telemetry={"tracing": False, "metrics": False, "logs": False},
)


def server_request_hook(span: Span, scope: dict) -> None:  # noqa: ARG001
    if span and span.is_recording():
        span.set_attribute("worker", WORKER_IDENTITY)
        mask_recording_span_attributes(span=span)


FastAPIInstrumentor().instrument_app(app, excluded_urls=".*/metrics", server_request_hook=server_request_hook)

FRONTEND_DIRECTORY = Path(os.environ.get("INFRAHUB_FRONTEND_DIRECTORY", "frontend/app")).resolve()
FRONTEND_DIST_DIRECTORY = FRONTEND_DIRECTORY / "dist"

DOCS_DIRECTORY = Path(os.environ.get("INFRAHUB_DOCS_DIRECTORY", Path("docs").resolve()))
DOCS_BUILD_DIRECTORY = DOCS_DIRECTORY / "build"

log = get_logger()
gunicorn_logger = logging.getLogger("gunicorn.error")
logger.handlers = gunicorn_logger.handlers

app.include_router(api)


@app.middleware("http")
async def logging_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    clear_log_context()
    request_id = correlation_id.get()

    set_log_data(key="request_id", value=request_id)
    set_log_data(key="app", value="infrahub.api")
    set_log_data(key="worker", value=WORKER_IDENTITY)

    trace_id = get_traceid()
    if trace_id:
        set_log_data(key="trace_id", value=trace_id)

    return await call_next(request)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    return response


@app.middleware("http")
async def add_telemetry_span_exception(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    try:
        return await call_next(request)
    except Exception as exc:
        add_span_exception(exc)
        raise


app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    PrometheusMiddleware,
    app_name="infrahub",
    group_paths=True,
    prefix="infrahub",
    buckets=REQUEST_DURATION_BUCKETS,
    skip_paths=["/health"],
)
app.add_middleware(
    ConditionalGZipMiddleware,
    minimum_size=100_000,
    compresslevel=1,
    include_paths=(
        "/assets",
        "/favicons",
        "/docs",
        "/api/schema",
    ),
)

# Registered before (so inside) the gate, so a request the gate sheds never reaches it.
app.add_middleware(RequestPriorityMiddleware)

# The gate: load is shed before any downstream work runs, and only CORS is registered after (so
# outside) it. Its controller and kill-switch are built during startup and read from app.state per
# request, so the middleware itself builds nothing and depends on no settings.
app.add_middleware(AdmissionMiddleware)

# Outside admission so a shed 429 still passes back through CORS; without those headers a
# cross-origin browser blocks the response and the client sees an opaque network error. Rationale:
# dev/knowledge/backend/api-backpressure.md, "The request path".
app.add_middleware(InfrahubCORSMiddleware)

app.add_exception_handler(ForwardableError, log_forwarding_exception_handler)
app.add_exception_handler(Error, generic_api_exception_handler)
app.add_exception_handler(TimestampFormatError, partial(generic_api_exception_handler, http_code=400))
app.add_exception_handler(ValidationError, partial(generic_api_exception_handler, http_code=400))

app.add_route(path="/metrics", route=handle_metrics)
app.include_router(graphql_router)

app.mount("/api-static", StaticFiles(directory=CURRENT_DIRECTORY / "api" / "static"), name="static")


if DOCS_BUILD_DIRECTORY.exists() and DOCS_BUILD_DIRECTORY.is_dir():
    app.mount("/docs", StaticFiles(directory=DOCS_BUILD_DIRECTORY, html=True, check_dir=True), name="infrahub-docs")


@app.get("/docs", include_in_schema=False)
async def documentation() -> RedirectResponse:
    return RedirectResponse("/docs/")


# Serve the built single-page app. Registered as a low-priority route group, so it is only
# consulted after every API/GraphQL/metrics/static route has been given a chance to match and can
# never shadow them. With fallback="auto" an unmatched path serves index.html (200) only for
# browser navigation requests (Accept: text/html); non-navigation requests, such as an unknown
# /api/* path fetched as JSON, get a real 404 instead of the SPA shell. The directory may be
# absent in development, where the Vite dev server serves the frontend separately, so guard the
# registration to avoid failing at startup when no build is present.
if FRONTEND_DIST_DIRECTORY.is_dir():
    app.frontend("/", directory=FRONTEND_DIST_DIRECTORY, fallback="auto", check_dir=False)

    # The GraphQL sandbox is a single-page-app view reached at /graphql and /graphql/{branch},
    # paths that also expose the POST-only GraphQL API. A browser navigation (GET) to those paths
    # is a method mismatch on the API route, which FastAPI resolves before the low-priority
    # app.frontend() routes are consulted, so the SPA shell is never served for them. Serve
    # index.html explicitly for these navigations to keep the sandbox reachable.
    frontend_index = FRONTEND_DIST_DIRECTORY / "index.html"

    async def graphql_sandbox_app(branch_name: str = "") -> FileResponse:  # noqa: ARG001
        return FileResponse(frontend_index)

    app.add_api_route("/graphql", graphql_sandbox_app, include_in_schema=False)
    app.add_api_route("/graphql/{branch_name:path}", graphql_sandbox_app, include_in_schema=False)


def _validate_feature_selection(configuration: config.Settings) -> None:
    if configuration.enterprise_features and not configuration.dev.allow_enterprise_configuration:
        installation_type = get_installation_type()
        if installation_type == INSTALLATION_TYPE:
            raise ValidationError(
                f"Enterprise features [{','.join(configuration.enterprise_features)}] are not supported when running Infrahub 'community'."
            )
