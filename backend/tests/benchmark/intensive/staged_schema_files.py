"""The schema files of `models/` that the benchmarks of staged schema changes load and stage."""

from __future__ import annotations

from http import HTTPStatus
from time import perf_counter
from typing import TYPE_CHECKING, Any

import yaml

from infrahub.utils import get_models_dir

from .staged_schema_generator import ADDED_ATTRIBUTE_DEFAULT_VALUE, ADDED_ATTRIBUTE_NAME, CHANGED_ATTRIBUTE_MAX_LENGTH

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers.test_client import InfrahubTestClient

BASE_MODELS_FILE = "organization.yml"
BASE_GENERIC = "OrganizationGeneric"
BASE_KIND = "OrganizationManufacturer"
EXAMPLE_EXTENSION_FILES = ("extension_contract.yml", "extension_peering_manager.yml")
"""The extensions of `models/examples/` that load over `models/base/`; the power and rack extensions name kinds that it does not hold."""


async def load_schema_files(test_client: InfrahubTestClient, token: str, files: list[dict[str, Any]]) -> float:
    """Load the schema files on the default branch in one request, and return its duration."""
    started = perf_counter()
    response = await test_client.post("/api/schema/load", json={"schemas": files}, headers={"X-INFRAHUB-KEY": token})
    seconds = perf_counter() - started
    assert response.status_code == HTTPStatus.OK, response.text
    return seconds


def _read_files(paths: list[Path]) -> list[dict[str, Any]]:
    return [yaml.safe_load(path.read_text(encoding="utf-8")) for path in sorted(paths)]


def base_models_files() -> list[dict[str, Any]]:
    return _read_files([path for path in (get_models_dir() / "base").iterdir() if path.suffix == ".yml"])


def example_extension_files() -> list[dict[str, Any]]:
    return _read_files([get_models_dir() / "examples" / name for name in EXAMPLE_EXTENSION_FILES])


def staged_base_models_file() -> dict[str, Any]:
    """Return the organization file with a maximum length on the description and a new attribute on the manufacturer.

    The maximum length runs a validation on the nodes of each kind of organization, and the new attribute, which has
    a default value, a migration on the manufacturers.
    """
    file = yaml.safe_load((get_models_dir() / "base" / BASE_MODELS_FILE).read_text(encoding="utf-8"))
    [generic] = [generic for generic in file["generics"] if f"{generic['namespace']}{generic['name']}" == BASE_GENERIC]
    [description] = [attribute for attribute in generic["attributes"] if attribute["name"] == "description"]
    description["max_length"] = CHANGED_ATTRIBUTE_MAX_LENGTH
    [manufacturer] = [node for node in file["nodes"] if f"{node['namespace']}{node['name']}" == BASE_KIND]
    manufacturer["attributes"] = [
        {"name": ADDED_ATTRIBUTE_NAME, "kind": "Text", "optional": True, "default_value": ADDED_ATTRIBUTE_DEFAULT_VALUE}
    ]
    return file
