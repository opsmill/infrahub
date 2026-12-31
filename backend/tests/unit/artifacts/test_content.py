from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from neo4j import AsyncGraphDatabase
from structlog.testing import capture_logs

from infrahub.artifacts.content import ArtifactContentReader, build_artifact_content_reader
from infrahub.config import FileSystemStorageSettings, StorageDriver, StorageSettings
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import FileObjectChecksumMismatchError, FileObjectChecksumMissingError, NodeNotFoundError
from infrahub.storage import InfrahubObjectStorage
from infrahub.storage_encryption.codec import select_codec
from infrahub.storage_encryption.crypto import StorageKey, seal

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from pathlib import Path

KEY = StorageKey.derive("unit-test-secret-key-0123456789abcdef")
STORAGE_ID = "18a3f2e4-5c3d-4b1e-a0f7-3c9d2b6e8f01"
CONTRACT = b"%PDF-1.7 maintenance contract"
MODIFIED = b"%PDF-1.7 maintenance contract with another bank account"
# SHA-1 digest of CONTRACT, computed with coreutils sha1sum.
CONTRACT_SHA1 = "560bb929f94bb383f93622d8be6aa915831071c4"


@pytest.fixture
async def unconnected_db() -> AsyncGenerator[InfrahubDatabase]:
    # Building a driver opens no connection, and reading a file object never queries the database.
    driver = AsyncGraphDatabase.driver("bolt://127.0.0.1:9", auth=("neo4j", "unused"))
    yield InfrahubDatabase(driver=driver)
    await driver.close()


def build_reader(db: InfrahubDatabase, path: Path, *, verify: bool, encryption: bool) -> ArtifactContentReader:
    settings = StorageSettings(
        driver=StorageDriver.FileSystemStorage,
        local=FileSystemStorageSettings.model_validate({"path": path}),
        verify_artifact_checksum=verify,
        encryption_enabled=encryption,
    )
    storage = InfrahubObjectStorage(settings=settings, codec=select_codec(encryption_enabled=encryption, key=KEY))
    return build_artifact_content_reader(db=db, storage=storage, settings=settings)


@dataclass
class ServedCase:
    name: str
    content: bytes
    sealed: bool = False
    checksum: str | None = CONTRACT_SHA1
    verify: bool = True
    encryption: bool = False


SERVED_CASES: list[ServedCase] = [
    ServedCase(name="plain_file_that_matches", content=CONTRACT),
    ServedCase(name="modified_file_with_the_check_off", content=MODIFIED, verify=False),
    ServedCase(name="no_checksum_with_the_check_off", content=CONTRACT, checksum=None, verify=False),
    ServedCase(name="plain_file_that_matches_with_encryption_on", content=CONTRACT, encryption=True),
    ServedCase(name="decrypted_file_needs_no_checksum", content=CONTRACT, sealed=True, checksum=None, encryption=True),
    ServedCase(name="decrypted_file_that_matches_with_encryption_off", content=CONTRACT, sealed=True),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in SERVED_CASES])
async def test_file_object_is_served(case: ServedCase, tmp_path: Path, unconnected_db: InfrahubDatabase) -> None:
    stored = seal(identifier=STORAGE_ID, content=case.content, key=KEY) if case.sealed else case.content
    (tmp_path / STORAGE_ID).write_bytes(stored)
    reader = build_reader(unconnected_db, tmp_path, verify=case.verify, encryption=case.encryption)

    assert await reader.read_file_object(storage_id=STORAGE_ID, checksum=case.checksum) == case.content


@dataclass
class Refusal:
    error: type[FileObjectChecksumMismatchError | FileObjectChecksumMissingError]
    message: str
    log_event: str


MISMATCH = Refusal(
    error=FileObjectChecksumMismatchError,
    message=(
        f"The stored file of this file object ({STORAGE_ID}) does not match the checksum recorded for it, "
        "so it was not served. Upload the file again to restore it."
    ),
    log_event="Refused to serve a file object that does not match its checksum",
)
MISSING = Refusal(
    error=FileObjectChecksumMissingError,
    message=(
        f"This file object has no recorded checksum to check its stored file ({STORAGE_ID}) against, "
        "so it was not served. Upload the file again to restore it."
    ),
    log_event="Refused to serve a file object that has no recorded checksum",
)


@dataclass
class RefusedCase:
    name: str
    content: bytes
    refusal: Refusal
    sealed: bool = False
    checksum: str | None = CONTRACT_SHA1
    verify: bool = True
    encryption: bool = False


REFUSED_CASES: list[RefusedCase] = [
    RefusedCase(name="modified_file", content=MODIFIED, refusal=MISMATCH),
    RefusedCase(name="checksum_in_an_unknown_format", content=CONTRACT, checksum="not-a-sha1-digest", refusal=MISMATCH),
    RefusedCase(name="empty_checksum", content=CONTRACT, checksum="", refusal=MISSING),
    RefusedCase(name="no_checksum", content=CONTRACT, checksum=None, refusal=MISSING),
    RefusedCase(
        name="encryption_checks_a_plain_file_with_the_check_off",
        content=MODIFIED,
        verify=False,
        encryption=True,
        refusal=MISMATCH,
    ),
    RefusedCase(
        name="decrypted_file_that_differs_with_encryption_off", content=MODIFIED, sealed=True, refusal=MISMATCH
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_CASES])
async def test_file_object_is_refused(case: RefusedCase, tmp_path: Path, unconnected_db: InfrahubDatabase) -> None:
    stored = seal(identifier=STORAGE_ID, content=case.content, key=KEY) if case.sealed else case.content
    (tmp_path / STORAGE_ID).write_bytes(stored)
    reader = build_reader(unconnected_db, tmp_path, verify=case.verify, encryption=case.encryption)

    with (
        capture_logs() as logs,
        pytest.raises(case.refusal.error, match=f"^{re.escape(case.refusal.message)}$") as refused,
    ):
        await reader.read_file_object(storage_id=STORAGE_ID, checksum=case.checksum)

    assert refused.value.HTTP_CODE == 409
    assert logs == [{"event": case.refusal.log_event, "log_level": "warning", "storage_id": STORAGE_ID}]


async def test_missing_file_is_reported_as_missing(tmp_path: Path, unconnected_db: InfrahubDatabase) -> None:
    reader = build_reader(unconnected_db, tmp_path, verify=True, encryption=False)

    message = f"Unable to find the node {STORAGE_ID} / StorageObject in the database."
    with pytest.raises(NodeNotFoundError, match=re.escape(message)):
        await reader.read_file_object(storage_id=STORAGE_ID, checksum=CONTRACT_SHA1)
