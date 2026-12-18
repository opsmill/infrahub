from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import prefect.settings
from prefect.settings import Settings
from prefect.settings.base import PrefectBaseSettings
from prefect.settings.legacy import Setting
from prefect_redis.client import RedisMessagingSettings
from prefect_redis.messaging import RedisMessagingPublisherSettings

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PREFECT_PREFIX = "PREFECT_"
# Prefect reads these names outside its settings models, so the models cannot tell whether one of them is valid.
_PREFIXES_NOT_IN_SETTINGS = (
    "PREFECT__",
    "PREFECT_LOGGING_",
    "PREFECT_REDIS_",
    "PREFECT_INTEGRATIONS_",
    "PREFECT_PROFILE",
)
_REDIS_MESSAGING_PREFIX = "PREFECT_REDIS_MESSAGING_"
_REDIS_PUBLISHER_PREFIX = "PREFECT_REDIS_MESSAGING_PUBLISHER_"


class UnknownPrefectVariableError(Exception):
    """A variable that Infrahub derives is not a setting of the installed Prefect release."""

    def __init__(self, variable: str) -> None:
        super().__init__(
            f"{variable} is not a setting of the installed Prefect release, so Infrahub cannot set it; "
            "the list of the Prefect variables that Infrahub sets has to be updated for this release"
        )
        self.variable = variable


@dataclass(frozen=True)
class _Location:
    model: PrefectBaseSettings
    field: str

    def accepted_names(self) -> list[str]:
        """Every environment variable Prefect reads the setting from, in the order Prefect tries them."""
        properties = type(self.model).model_json_schema()["properties"]
        names: list[str] = properties[self.field].get("supported_environment_variables", [])
        return names


def _service_link_names(environ: Mapping[str, str]) -> set[str]:
    """Return the names of the variables that Kubernetes adds to a pod for each Service of its namespace.

    A Service named `prefect-server` gives `PREFECT_SERVER_SERVICE_HOST`, `PREFECT_SERVER_PORT` and their
    variants, which no operator wrote.
    """
    names = {name.upper() for name in environ}
    services = [
        name.removesuffix("_SERVICE_HOST")
        for name in names
        if name.endswith("_SERVICE_HOST") and f"{name.removesuffix('_SERVICE_HOST')}_SERVICE_PORT" in names
    ]
    return {
        name
        for name in names
        for service in services
        if name == f"{service}_PORT" or name.startswith((f"{service}_PORT_", f"{service}_SERVICE_"))
    }


def _settings_variable_names(model: type[PrefectBaseSettings]) -> set[str]:
    schema = model.model_json_schema()
    definitions = [schema, *schema.get("$defs", {}).values()]
    return {
        name
        for definition in definitions
        for field in definition.get("properties", {}).values()
        for name in field.get("supported_environment_variables", [])
    }


class PrefectSources:
    """The settings that Prefect's own sources supply: the environment, a `.env` file, `prefect.toml`, `pyproject.toml` and the active profile."""

    def __init__(
        self, settings: Settings, redis: RedisMessagingSettings, redis_publisher: RedisMessagingPublisherSettings
    ) -> None:
        self._settings = settings
        self._redis = redis
        self._redis_publisher = redis_publisher

    @classmethod
    def read(cls) -> PrefectSources:
        """Read the sources as they are now, rather than as Prefect read them when it was imported."""
        return cls(
            settings=Settings(), redis=RedisMessagingSettings(), redis_publisher=RedisMessagingPublisherSettings()
        )

    def _locate(self, variable: str) -> _Location:
        if variable.startswith(_REDIS_PUBLISHER_PREFIX):
            return self._locate_field(
                variable=variable, model=self._redis_publisher, field=variable.removeprefix(_REDIS_PUBLISHER_PREFIX)
            )
        if variable.startswith(_REDIS_MESSAGING_PREFIX):
            return self._locate_field(
                variable=variable, model=self._redis, field=variable.removeprefix(_REDIS_MESSAGING_PREFIX)
            )
        try:
            # Prefect resolves a setting from its variable name only through the attributes of this module.
            setting = getattr(prefect.settings, variable)
        except AttributeError as exc:
            raise UnknownPrefectVariableError(variable=variable) from exc
        if not isinstance(setting, Setting):
            raise UnknownPrefectVariableError(variable=variable)
        *parents, field = setting.accessor.split(".")
        model: PrefectBaseSettings = self._settings
        for parent in parents:
            child = getattr(model, parent)
            if not isinstance(child, PrefectBaseSettings):
                raise UnknownPrefectVariableError(variable=variable)
            model = child
        return self._locate_field(variable=variable, model=model, field=field)

    @staticmethod
    def _locate_field(variable: str, model: PrefectBaseSettings, field: str) -> _Location:
        name = field.lower()
        if name not in type(model).model_fields:
            raise UnknownPrefectVariableError(variable=variable)
        return _Location(model=model, field=name)

    def check(self, variables: Iterable[str]) -> None:
        """Confirm that each variable is a setting of the installed Prefect release.

        Raises:
            UnknownPrefectVariableError: For the first variable that is not.

        """
        for variable in variables:
            self._locate(variable=variable)

    def sets(self, variable: str) -> bool:
        """Whether a Prefect source supplies the setting, under any name Prefect accepts for it.

        Raises:
            UnknownPrefectVariableError: When the variable is not a setting of the installed Prefect release.

        """
        location = self._locate(variable=variable)
        return location.field in location.model.model_fields_set

    def name_in(self, variable: str, environ: Mapping[str, str]) -> str | None:
        """Return the name under which the environment supplies the setting, or None when another source supplies it.

        Raises:
            UnknownPrefectVariableError: When the variable is not a setting of the installed Prefect release.

        """
        location = self._locate(variable=variable)
        # Prefect matches environment names case-insensitively and reads the first accepted name present.
        names_in_environ = {name.upper(): name for name in environ}
        for accepted in location.accepted_names() or [variable]:
            if accepted.upper() in names_in_environ:
                return names_in_environ[accepted.upper()]
        return None

    def names_without_effect(self, environ: Mapping[str, str]) -> list[str]:
        """Return the `PREFECT_*` names of the environment that no setting of the installed Prefect release reads."""
        accepted = {name.upper() for name in _settings_variable_names(type(self._settings))}
        not_checked = accepted | _service_link_names(environ=environ)
        return sorted(
            name
            for name in environ
            if name.upper().startswith(PREFECT_PREFIX)
            and not name.upper().startswith(_PREFIXES_NOT_IN_SETTINGS)
            and name.upper() not in not_checked
        )
