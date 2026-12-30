from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.prefect_server.retention import EVENTS_RETENTION_PERIOD

from .variables import DOCKET_URL, REDIS_MESSAGING_URL, DerivedVariable, derive_prefect_variables

if TYPE_CHECKING:
    from collections.abc import Mapping, MutableMapping

    from infrahub.config import Settings

    from .sources import PrefectSources

# Child processes inherit the variables that Infrahub wrote, and this one tells them apart from the ones an operator set.
WRITTEN_VARIABLES = "INFRAHUB_PREFECT_PLUGIN_VARIABLES"
PLUGINS_ENABLED = "PREFECT_PLUGINS_ENABLED"

# A connection URL can hold a password, which a short fingerprint written to the log would let a reader test guesses against.
_VALUES_LEFT_OUT_OF_THE_FINGERPRINT = frozenset({REDIS_MESSAGING_URL, DOCKET_URL})
_FINGERPRINT_LENGTH = 12

PLUGIN_NOT_RUN_WARNING = (
    "Infrahub's Prefect plugin did not run in this process, so the workflow, task_manager and cache settings of "
    f"Infrahub's configuration are not applied to Prefect. Set {PLUGINS_ENABLED}=1 in the environment of every "
    "Infrahub component, as the Infrahub container image does."
)


@dataclass(frozen=True)
class ReplacedVariable:
    """A variable that Infrahub derives and that a Prefect source sets to another value.

    Attributes:
        set_as: The name under which the environment sets it, or None when a Prefect settings file or profile does.

    """

    variable: DerivedVariable
    set_by: str
    set_as: str | None

    def warning(self) -> str | None:
        """Return the warning to log, or None when the variable replaces no Infrahub setting."""
        if self.variable.setting is None:
            return None
        replaces = f"replaces the value that Infrahub derives from {self.variable.setting}"
        if self.set_as is None:
            return f"{self.set_by} is set in a Prefect settings file or profile and {replaces}"
        return f"{self.set_as} is set and {replaces}"


@dataclass(frozen=True)
class OverriddenVariable:
    """A variable that a Prefect source sets and that Prefect ignores, because Infrahub sets the one that overrides it.

    Attributes:
        set_as: The name under which the environment sets it, or None when a Prefect settings file or profile does.
        instead: The Infrahub setting or the fixed value that applies instead.

    """

    name: str
    set_as: str | None
    overridden_by: DerivedVariable
    instead: str

    def warning(self) -> str:
        """Return the warning to log."""
        where = "" if self.set_as is not None else " in a Prefect settings file or profile"
        without = " or ".join(self.overridden_by.also_replaced_by)
        return (
            f"{self.set_as or self.name} is set{where} without {without}, and Infrahub uses {self.instead} for this "
            "connection, so it has no effect"
        )


@dataclass(frozen=True)
class PrefectEnvironment:
    """What Infrahub's configuration contributes to the Prefect settings of this process.

    Attributes:
        written: The variables that Infrahub sets, with their values.
        replaced: The variables that Infrahub derives and that a Prefect source sets to another value.
        overridden: The variables that a Prefect source sets and that a variable set by Infrahub overrides.
        without_effect: The `PREFECT_*` names of the environment that no Prefect setting reads.

    """

    written: dict[str, str]
    replaced: tuple[ReplacedVariable, ...]
    overridden: tuple[OverriddenVariable, ...]
    without_effect: tuple[str, ...]

    def to_write(self) -> dict[str, str]:
        """Return the variables to set in the environment, with the record of which ones Infrahub wrote."""
        return {**self.written, WRITTEN_VARIABLES: ",".join(sorted(self.written))}

    def fingerprint(self) -> str:
        """Return a short value that two processes share when Infrahub sets the same Prefect settings in both.

        A variable that a Prefect source replaces counts by its name only, and so does a connection URL.
        """
        written = [
            [name, "" if name in _VALUES_LEFT_OUT_OF_THE_FINGERPRINT else value]
            for name, value in sorted(self.written.items())
        ]
        replaced = sorted(replacement.variable.name for replacement in self.replaced)
        canonical = json.dumps({"written": written, "replaced": replaced}, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:_FINGERPRINT_LENGTH]

    def summary(self) -> str:
        """Return the line that a component logs at its start, to compare the components of a deployment."""
        return (
            f"Infrahub's configuration sets {len(self.written)} Prefect settings in this process, and Prefect's own "
            f"sources replace {len(self.replaced)} (fingerprint {self.fingerprint()}). The components of a deployment "
            "log the same fingerprint when their configurations agree."
        )

    def warnings(self) -> list[str]:
        """Return one warning per Infrahub setting that Prefect does not apply and per variable that Prefect ignores."""
        warnings = [warning for replaced in self.replaced if (warning := replaced.warning()) is not None]
        warnings.extend(overridden.warning() for overridden in self.overridden)
        warnings.extend(
            f"{name} is set, and no setting of the installed Prefect release reads it, so it has no effect"
            for name in self.without_effect
        )
        return warnings


def forget_written_variables(environ: MutableMapping[str, str]) -> None:
    """Remove the variables that Infrahub wrote in a parent process, so that only an operator's variables count as set."""
    for name in environ.pop(WRITTEN_VARIABLES, "").split(","):
        environ.pop(name, None)


def _replacement(
    variable: DerivedVariable, sources: PrefectSources, environ: Mapping[str, str]
) -> ReplacedVariable | None:
    for name in (variable.name, *variable.also_replaced_by):
        if not sources.sets(variable=name):
            continue
        set_as = sources.name_in(variable=name, environ=environ)
        # An operator who sets the value that Infrahub derives hides no Infrahub setting.
        if name == variable.name and set_as is not None and environ[set_as].strip() == variable.value:
            continue
        return ReplacedVariable(variable=variable, set_by=name, set_as=set_as)
    return None


def _is_set_in_prefect(variable: DerivedVariable, sources: PrefectSources) -> bool:
    return any(sources.sets(variable=name) for name in (variable.name, *variable.also_replaced_by))


def resolve_prefect_environment(
    settings: Settings, sources: PrefectSources, environ: Mapping[str, str]
) -> PrefectEnvironment:
    """Decide which Prefect variables Infrahub sets from its configuration.

    A setting that a Prefect source already supplies is left as it is, so an operator's explicit Prefect
    setting keeps precedence.

    Raises:
        UnknownPrefectVariableError: When Infrahub derives a variable that the installed Prefect release does not read.

    """
    derived = derive_prefect_variables(
        settings=settings, events_retention_set_in_prefect=sources.sets(variable=EVENTS_RETENTION_PERIOD)
    )
    sources.check(
        variables=[
            name for variable in derived for name in (variable.name, *variable.also_replaced_by, *variable.overrides)
        ]
    )
    written = {
        variable.name: variable.value
        for variable in derived
        if not _is_set_in_prefect(variable=variable, sources=sources)
    }
    replaced = [
        replacement
        for variable in derived
        if (replacement := _replacement(variable=variable, sources=sources, environ=environ)) is not None
    ]
    overridden = [
        OverriddenVariable(
            name=name,
            set_as=sources.name_in(variable=name, environ=environ),
            overridden_by=variable,
            instead=instead,
        )
        for variable in derived
        if variable.name in written
        for name, instead in variable.overrides.items()
        if sources.sets(variable=name)
    ]
    return PrefectEnvironment(
        written=written,
        replaced=tuple(replaced),
        overridden=tuple(overridden),
        without_effect=tuple(sources.names_without_effect(environ=environ)),
    )
