from __future__ import annotations

import re
from datetime import datetime  # noqa: TC003
from typing import TYPE_CHECKING, Self

import ujson
from fastapi import APIRouter, Depends, Request
from lunr.index import Index
from pydantic import BaseModel, Field

from infrahub import config
from infrahub.api.dependencies import get_current_user, get_db, get_permission_manager
from infrahub.config import (  # noqa: TC001
    AnalyticsSettings,
    ExperimentalFeaturesSettings,
    LoggingSettings,
    MainSettings,
)
from infrahub.core import registry
from infrahub.core.preferences.constants import GLOBAL_OWNER_ID
from infrahub.core.preferences.repository import PreferenceRepository
from infrahub.database import InfrahubDatabase  # noqa: TC001
from infrahub.exceptions import NodeNotFoundError
from infrahub.instance_identity import InstanceColor  # noqa: TC001
from infrahub.license.models import BannerAudience, LicenseValidity  # noqa: TC001
from infrahub.license.service import LicenseStatusReader  # noqa: TC001
from infrahub.log import get_logger
from infrahub.message_bus.messages import RefreshSettingsResponseDelay
from infrahub.permissions.globals import SUPER_ADMIN_PERMISSION
from infrahub.workers.dependencies import get_installation_type

if TYPE_CHECKING:
    from infrahub.auth.session import AccountSession
    from infrahub.license.models import LicenseStatus
    from infrahub.permissions import PermissionManager
    from infrahub.services import InfrahubServices

log = get_logger()

router = APIRouter()


class InstanceIdentityAPI(BaseModel):
    """A label and a color that identify this instance to every visitor."""

    label: str | None = Field(description="Instance label shown in the header badge and the tab title")
    color: InstanceColor | None = Field(description="Preset color of the instance badge, bar and tab icon")


class ConfigAPI(BaseModel):
    main: MainSettings
    logging: LoggingSettings
    analytics: AnalyticsSettings
    experimental_features: ExperimentalFeaturesSettings
    sso: config.SSOInfo
    ldap: config.LDAPInfo
    installation_type: str
    policy: config.PolicySettings
    instance: InstanceIdentityAPI = Field(
        description=(
            "Instance identity: each field is the value saved in the global preferences, else the deployment default;"
            " both fields are null when the saved values cannot be read"
        )
    )
    instance_defaults: InstanceIdentityAPI = Field(
        description="Instance identity set by the deployment configuration, used for a field with no saved value"
    )


class BannerLinkAPI(BaseModel):
    label: str = Field(description="Text of the link")
    href: str = Field(description="Address the link opens")


class BannerAPI(BaseModel):
    """The license banner the UI shows, if any."""

    audience: BannerAudience = Field(
        description=(
            "Who views the banner: `all_users` includes visitors who are not signed in when anonymous access is on;"
            " `none` means no banner"
        )
    )
    message: str | None = Field(
        description=(
            "Text of the banner, set whenever the audience is not `none`; it may contain `{ends_at}`, which the UI"
            " shows as a date in the viewer's time zone"
        )
    )
    link: BannerLinkAPI | None = Field(description="Link the banner shows, if any")


class LicenseInfoAPI(BaseModel):
    """The license of this deployment, as the license service reports it, and the banner the UI shows for it."""

    status: LicenseValidity = Field(
        description=(
            "`not_required` when no license is required, `valid` or `invalid` as an edition that requires a license"
            " reports it, `unknown` when the status could not be determined"
        )
    )
    kind: str | None = Field(
        description="Machine-readable name of the situation, such as an evaluation, set by the edition; null when none"
    )
    label: str | None = Field(description="Name of the situation to show, set by the edition; null when none")
    starts_at: datetime | None = Field(
        description="First instant of the current evaluation or license, in UTC; null when none"
    )
    ends_at: datetime | None = Field(description="First instant after it, in UTC; null when none")
    banner: BannerAPI = Field(description="Banner the UI shows for the license")

    @classmethod
    def from_status(cls, status: LicenseStatus) -> Self:
        link = status.banner.link
        return cls(
            status=status.status,
            kind=status.kind,
            label=status.label,
            starts_at=status.starts_at,
            ends_at=status.ends_at,
            banner=BannerAPI(
                audience=status.banner.audience,
                message=status.banner.message,
                link=BannerLinkAPI(label=link.label, href=link.href) if link is not None else None,
            ),
        )


class InfoAPI(BaseModel):
    deployment_id: str
    version: str
    storage_encryption_enabled: bool = Field(
        default=False, description="Whether new artifacts and files are stored encrypted"
    )
    license: LicenseInfoAPI = Field(
        description="License state of this deployment, returned to every caller of this endpoint"
    )


def get_instance_defaults() -> InstanceIdentityAPI:
    return InstanceIdentityAPI(label=config.SETTINGS.instance.label, color=config.SETTINGS.instance.color)


class InstanceIdentityResolver:
    def __init__(self, repository: PreferenceRepository, defaults: InstanceIdentityAPI) -> None:
        self.repository = repository
        self.defaults = defaults

    async def resolve(self) -> InstanceIdentityAPI:
        """Resolve each field to its saved value, else the deployment default; a failed read serves no identity."""
        try:
            global_preference = await self.repository.get_for_owner(owner_id=GLOBAL_OWNER_ID)
        # The config response loads every page, the login page included, so no read error may fail it.
        except Exception:
            # A default could name another stage than the saved value it stands in for, so show nothing.
            log.exception("Instance identity unavailable, serving it as unset")
            return InstanceIdentityAPI(label=None, color=None)
        if global_preference is None:
            return self.defaults.model_copy()
        label = global_preference.instance_label
        color = global_preference.instance_color
        return InstanceIdentityAPI(
            label=label if label is not None else self.defaults.label,
            color=color if color is not None else self.defaults.color,
        )


async def build_instance_identity_resolver(db: InfrahubDatabase = Depends(get_db)) -> InstanceIdentityResolver:
    return InstanceIdentityResolver(repository=PreferenceRepository(db=db), defaults=get_instance_defaults())


@router.get("/config")
async def get_config(
    instance_resolver: InstanceIdentityResolver = Depends(build_instance_identity_resolver),
) -> ConfigAPI:
    return ConfigAPI(
        main=config.SETTINGS.main,
        logging=config.SETTINGS.logging,
        analytics=config.SETTINGS.analytics,
        experimental_features=config.SETTINGS.experimental_features,
        sso=config.SETTINGS.security.public_sso_config,
        ldap=config.LDAPInfo(
            enabled=config.SETTINGS.ldap.admin_enabled,
            display_label=config.SETTINGS.ldap.display_label,
            icon=config.SETTINGS.ldap.icon,
        ),
        installation_type=get_installation_type(),
        policy=config.SETTINGS.policy,
        instance=await instance_resolver.resolve(),
        instance_defaults=instance_resolver.defaults,
    )


async def get_license_status_reader(request: Request) -> LicenseStatusReader:
    return request.app.state.license_status_reader


@router.get("/info")
async def get_info(
    request: Request,
    _: AccountSession = Depends(get_current_user),
    db: InfrahubDatabase = Depends(get_db),
    license_status_reader: LicenseStatusReader = Depends(get_license_status_reader),
) -> InfoAPI:
    status = await license_status_reader.read(db=db)
    return InfoAPI(
        deployment_id=str(registry.id),
        version=request.app.version,
        storage_encryption_enabled=config.SETTINGS.storage.encryption_enabled,
        license=LicenseInfoAPI.from_status(status),
    )


class ResponseDelayAPI(BaseModel):
    response_delay: int = Field(ge=0, description="Delay in seconds added to each GraphQL request")


@router.post("/response-delay", include_in_schema=False)
async def set_response_delay(
    request: Request,
    delay: ResponseDelayAPI,
    permission_manager: PermissionManager = Depends(get_permission_manager),
) -> ResponseDelayAPI:
    """Update the API response delay at runtime (testing facility).

    The new value is broadcast over the message bus so every API worker process
    across all server replicas applies it without a restart.
    """
    permission_manager.raise_for_permission(permission=SUPER_ADMIN_PERMISSION)

    service: InfrahubServices = request.app.state.service
    await service.send(message=RefreshSettingsResponseDelay(response_delay=delay.response_delay))
    return delay


class SearchDocs:
    def __init__(self) -> None:
        self._title_documents: list[dict] = []
        self._heading_documents: list[dict] = []
        self._heading_index: Index | None = None

    def _load_json(self) -> Index:
        """The structure of search-index.json is organized into an array of 3 arrays representing indexes for:

        [titleDocuments, headingDocuments, contentDocuments].

        For titleDocuments, it consists of an array of dictionaries with the following structure:
        {
            i: title_id,
            t: page_title,
            u: url,
            b: breadcrumb,
        }

        For headingDocuments, it is an array of dictionaries with the following structure:
        {
            i: incremental_id,
            t: section.title,
            u: url,
            h: section.hash,
            p: title_id,
        }

        For contentDocuments, it is an array of dictionaries with the following structure:
        {
            i: incremental_id,
            t: section.content,
            s: section.title or page_title,
            u: url,
            h: section.hash,
            p: title_id,
        }

        Raises:
            NodeNotFoundError: When the documentation index file cannot be found on disk.

        """
        try:
            with config.SETTINGS.main.docs_index_path.open(encoding="utf-8") as f:
                search_index = ujson.loads(f.read())
                self._title_documents = search_index[0]["documents"]
                heading_json = search_index[1]
                self._heading_documents = heading_json["documents"]
                heading_index = Index.load(heading_json["index"])
        except FileNotFoundError as exc:
            raise NodeNotFoundError(
                identifier=str(config.SETTINGS.main.docs_index_path),
                message="documentation index not found",
                node_type="file",
            ) from exc

        self._heading_index = heading_index
        return heading_index

    @property
    def heading_index(self) -> Index:
        if not self._heading_index:
            return self._load_json()

        return self._heading_index

    @property
    def title_documents(self) -> list[dict]:
        if not self._title_documents:
            self._load_json()

        return self._title_documents

    @property
    def heading_documents(self) -> list[dict]:
        if not self._heading_documents:
            self._load_json()

        return self._heading_documents


search_docs_loader = SearchDocs()


def tokenize(text: str) -> list[str]:
    return re.findall(r"[^-\s]+", text.lower()) or []


def smart_queries(query: str) -> str:
    tokens = tokenize(query)
    if len(tokens) == 0:
        return ""

    term_required_and_wildcard = [f"{term}*" for term in tokens]

    return " ".join(term_required_and_wildcard)


class SearchResultAPI(BaseModel):
    title: str
    url: str
    breadcrumb: list[str]


@router.get("/search/docs", include_in_schema=False)
async def search_docs(
    query: str, limit: int | None = None, _: AccountSession = Depends(get_current_user)
) -> list[SearchResultAPI]:
    if not query:
        return []
    smart_query = smart_queries(query)
    search_results = search_docs_loader.heading_index.search(smart_query)
    heading_results = [
        next(doc for doc in search_docs_loader.heading_documents if doc["i"] == int(result["ref"]))
        for result in search_results
    ]

    if limit is not None:
        heading_results = heading_results[:limit]

    response_list: list[SearchResultAPI] = [
        SearchResultAPI(
            title=result["t"],
            url=result["u"] + result["h"],
            breadcrumb=next(
                doc["b"] + [doc["t"]] for doc in search_docs_loader.title_documents if doc["i"] == int(result["p"])
            ),
        )
        for result in heading_results
    ]

    return response_list
