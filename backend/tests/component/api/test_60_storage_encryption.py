from __future__ import annotations

import hashlib
import io
from typing import TYPE_CHECKING

import pytest
from pydantic import SecretStr

from infrahub import config
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.exceptions import StorageEncryptionError
from infrahub.storage import InfrahubObjectStorage
from infrahub.storage_encryption.codec import AesGcmCodec
from infrahub.storage_encryption.crypto import StorageKey, seal
from tests.helpers.artifact import create_stored_artifact
from tests.helpers.schema.file_contract import FILE_CONTRACT

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

ARTIFACT_ID = "0b9f9a8c-0000-4000-8000-0000000000a1"
FILE_ID = "0b9f9a8c-0000-4000-8000-0000000000f1"
LOOSE_ID = "0b9f9a8c-0000-4000-8000-0000000000b1"
ARTIFACT = b'{"hostname": "leaf01"}'
FILE = b"%PDF-1.7 maintenance contract"


@pytest.fixture
def encryption_enabled(monkeypatch: pytest.MonkeyPatch) -> StorageKey:
    """Enable storage encryption for the application started by the test client."""
    monkeypatch.setattr(config.SETTINGS.storage, "encryption_enabled", True)
    return StorageKey.derive(config.SETTINGS.security.secret_key)


def refusal(identifier: str) -> dict:
    return {
        "data": None,
        "errors": [
            {
                "message": f"The stored content {identifier} failed its integrity check and was not served.",
                "extensions": {"code": 409},
            }
        ],
    }


def checksum_refusal(identifier: str) -> dict:
    return {
        "data": None,
        "errors": [
            {
                "message": (
                    f"The stored file of this artifact ({identifier}) does not match its checksum, so it was not "
                    "served. It may have been modified outside of Infrahub. Regenerate the artifact to restore it."
                ),
                "extensions": {"code": 409},
            }
        ],
    }


def file_object_checksum_refusal(identifier: str) -> dict:
    return {
        "data": None,
        "errors": [
            {
                "message": (
                    f"The stored file of this file object ({identifier}) does not match the checksum recorded for it, "
                    "so it was not served. Upload the file again to restore it."
                ),
                "extensions": {"code": 409},
            }
        ],
    }


async def test_uploaded_content_is_encrypted_at_rest_and_served_decrypted(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
) -> None:
    with client:
        upload = client.post(
            url="/api/storage/upload/content", json={"content": ARTIFACT.decode()}, headers=admin_headers
        )
        identifier = upload.json()["identifier"]
        response = client.get(url=f"/api/storage/object/{identifier}", headers=admin_headers)

    stored = (local_storage_dir / identifier).read_bytes()
    assert stored[:13] == b"IHSE\x01" + bytes.fromhex(encryption_enabled.fingerprint)
    assert b"leaf01" not in stored
    assert (response.status_code, response.content) == (200, ARTIFACT)


async def test_artifact_is_served_only_while_it_is_unchanged(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    register_core_models_schema: SchemaBranch,
    register_builtin_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
    encryption_enabled: StorageKey,
) -> None:
    artifact = await create_stored_artifact(
        db=db,
        car_person_data_generic=car_person_data_generic,
        storage_id=ARTIFACT_ID,
        checksum=hashlib.md5(ARTIFACT, usedforsecurity=False).hexdigest(),
    )
    urls = [f"/api/artifact/{artifact.id}", f"/api/storage/object/{ARTIFACT_ID}"]
    encrypted = InfrahubObjectStorage(settings=config.SETTINGS.storage, codec=AesGcmCodec(encryption_enabled))

    with client:
        (local_storage_dir / ARTIFACT_ID).write_bytes(ARTIFACT)
        stored_before_encryption = [client.get(url=url, headers=admin_headers) for url in urls]
        (local_storage_dir / ARTIFACT_ID).write_bytes(b'{"hostname": "leaf01", "backdoor": true}')
        modified_before_encryption = [client.get(url=url, headers=admin_headers) for url in urls]
        encrypted.store(identifier=ARTIFACT_ID, content=io.BytesIO(ARTIFACT))
        stored_encrypted = [client.get(url=url, headers=admin_headers) for url in urls]
        tampered = bytearray((local_storage_dir / ARTIFACT_ID).read_bytes())
        tampered[-1] ^= 0x01
        (local_storage_dir / ARTIFACT_ID).write_bytes(bytes(tampered))
        modified_encrypted = [client.get(url=url, headers=admin_headers) for url in urls]

    assert [(response.status_code, response.content) for response in stored_before_encryption + stored_encrypted] == [
        (200, ARTIFACT)
    ] * 4
    assert [(response.status_code, response.json()) for response in modified_before_encryption] == [
        (409, checksum_refusal(ARTIFACT_ID))
    ] * 2
    assert [(response.status_code, response.json()) for response in modified_encrypted] == [
        (409, refusal(ARTIFACT_ID))
    ] * 2


async def create_file_contract(db: InfrahubDatabase, default_branch: Branch) -> Node:
    registry.schema.register_schema(schema=SchemaRoot(nodes=[FILE_CONTRACT]), branch=default_branch.name)
    contract = await Node.init(db=db, schema="TestingFileContract")
    await contract.new(
        db=db,
        file_name="contract.pdf",
        checksum=hashlib.sha1(FILE, usedforsecurity=False).hexdigest(),
        file_size=len(FILE),
        file_type="application/pdf",
        storage_id=FILE_ID,
    )
    await contract.save(db=db)
    return contract


async def test_file_object_stored_before_encryption_is_checked_against_its_checksum(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
) -> None:
    contract = await create_file_contract(db=db, default_branch=default_branch)
    (local_storage_dir / FILE_ID).write_bytes(FILE)

    with client:
        served = client.get(url=f"/api/storage/files/{contract.id}", headers=admin_headers)
        (local_storage_dir / FILE_ID).write_bytes(b"%PDF-1.7 replaced contract")
        refused = client.get(url=f"/api/storage/files/{contract.id}", headers=admin_headers)

    assert (served.status_code, served.content) == (200, FILE)
    assert (refused.status_code, refused.json()) == (409, file_object_checksum_refusal(FILE_ID))


async def test_file_object_stored_before_encryption_is_checked_even_when_the_checksum_check_is_turned_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.storage, "verify_artifact_checksum", False)
    contract = await create_file_contract(db=db, default_branch=default_branch)
    (local_storage_dir / FILE_ID).write_bytes(b"%PDF-1.7 replaced contract")

    with client:
        response = client.get(url=f"/api/storage/files/{contract.id}", headers=admin_headers)

    assert (response.status_code, response.json()) == (409, file_object_checksum_refusal(FILE_ID))


async def test_decrypted_file_object_is_still_checked_against_its_checksum_while_encryption_is_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
) -> None:
    contract = await create_file_contract(db=db, default_branch=default_branch)
    key = StorageKey.derive(config.SETTINGS.security.secret_key)
    InfrahubObjectStorage(settings=config.SETTINGS.storage, codec=AesGcmCodec(key)).store(
        identifier=FILE_ID, content=io.BytesIO(FILE)
    )

    with client:
        served = client.get(url=f"/api/storage/files/{contract.id}", headers=admin_headers)
        (local_storage_dir / FILE_ID).write_bytes(seal(identifier=FILE_ID, content=b"%PDF-1.7 forged", key=key))
        refused = client.get(url=f"/api/storage/files/{contract.id}", headers=admin_headers)

    assert (served.status_code, served.content) == (200, FILE)
    assert (refused.status_code, refused.json()) == (409, file_object_checksum_refusal(FILE_ID))


async def test_encrypted_file_object_is_served_by_every_download_endpoint_only_while_it_is_unchanged(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
) -> None:
    contract = await create_file_contract(db=db, default_branch=default_branch)
    urls = [
        f"/api/storage/files/{contract.id}",
        f"/api/storage/files/by-storage-id/{FILE_ID}",
        "/api/storage/files/by-hfid/TestingFileContract?hfid=contract.pdf",
    ]
    InfrahubObjectStorage(settings=config.SETTINGS.storage, codec=AesGcmCodec(encryption_enabled)).store(
        identifier=FILE_ID, content=io.BytesIO(FILE)
    )
    stored = (local_storage_dir / FILE_ID).read_bytes()

    with client:
        served = [client.get(url=url, headers=admin_headers) for url in urls]
        tampered = bytearray(stored)
        tampered[-1] ^= 0x01
        (local_storage_dir / FILE_ID).write_bytes(bytes(tampered))
        refused = [client.get(url=url, headers=admin_headers) for url in urls]

    assert stored[:13] == b"IHSE\x01" + bytes.fromhex(encryption_enabled.fingerprint)
    assert FILE not in stored
    assert [(response.status_code, response.content) for response in served] == [(200, FILE)] * 3
    assert [(response.status_code, response.json()) for response in refused] == [(409, refusal(FILE_ID))] * 3


async def test_file_stored_before_encryption_is_checked_even_when_the_checksum_check_is_turned_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    register_core_models_schema: SchemaBranch,
    register_builtin_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
    encryption_enabled: StorageKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.storage, "verify_artifact_checksum", False)
    artifact = await create_stored_artifact(
        db=db,
        car_person_data_generic=car_person_data_generic,
        storage_id=ARTIFACT_ID,
        checksum=hashlib.md5(ARTIFACT, usedforsecurity=False).hexdigest(),
    )
    (local_storage_dir / ARTIFACT_ID).write_bytes(b'{"hostname": "leaf01", "backdoor": true}')

    with client:
        response = client.get(url=f"/api/artifact/{artifact.id}", headers=admin_headers)

    assert (response.status_code, response.json()) == (409, checksum_refusal(ARTIFACT_ID))


async def test_files_encrypted_earlier_are_still_served_after_encryption_is_turned_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    register_core_models_schema: SchemaBranch,
    register_builtin_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
) -> None:
    artifact = await create_stored_artifact(
        db=db,
        car_person_data_generic=car_person_data_generic,
        storage_id=ARTIFACT_ID,
        checksum=hashlib.md5(ARTIFACT, usedforsecurity=False).hexdigest(),
    )
    InfrahubObjectStorage(
        settings=config.SETTINGS.storage, codec=AesGcmCodec(StorageKey.derive(config.SETTINGS.security.secret_key))
    ).store(identifier=ARTIFACT_ID, content=io.BytesIO(ARTIFACT))
    encrypted = (local_storage_dir / ARTIFACT_ID).read_bytes()
    urls = [f"/api/artifact/{artifact.id}", f"/api/storage/object/{ARTIFACT_ID}"]

    with client:
        served = [client.get(url=url, headers=admin_headers) for url in urls]
        uploaded = client.post(
            url="/api/storage/upload/content", json={"content": ARTIFACT.decode()}, headers=admin_headers
        )
        tampered = bytearray(encrypted)
        tampered[-1] ^= 0x01
        (local_storage_dir / ARTIFACT_ID).write_bytes(bytes(tampered))
        refused = [client.get(url=url, headers=admin_headers) for url in urls]

    assert encrypted[:4] == b"IHSE"
    assert [(response.status_code, response.content) for response in served] == [(200, ARTIFACT)] * 2
    assert (local_storage_dir / uploaded.json()["identifier"]).read_bytes() == ARTIFACT
    assert [(response.status_code, response.json()) for response in refused] == [(409, refusal(ARTIFACT_ID))] * 2


async def test_object_nothing_records_a_checksum_for_is_served_as_it_is(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
) -> None:
    (local_storage_dir / LOOSE_ID).write_bytes(b"content nobody references")

    with client:
        response = client.get(url=f"/api/storage/object/{LOOSE_ID}", headers=admin_headers)

    assert (response.status_code, response.content) == (200, b"content nobody references")


async def test_decrypted_artifact_is_still_checked_against_its_checksum_while_encryption_is_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    register_core_models_schema: SchemaBranch,
    register_builtin_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
) -> None:
    artifact = await create_stored_artifact(
        db=db,
        car_person_data_generic=car_person_data_generic,
        storage_id=ARTIFACT_ID,
        checksum=hashlib.md5(ARTIFACT, usedforsecurity=False).hexdigest(),
    )
    key = StorageKey.derive(config.SETTINGS.security.secret_key)
    InfrahubObjectStorage(settings=config.SETTINGS.storage, codec=AesGcmCodec(key)).store(
        identifier=ARTIFACT_ID, content=io.BytesIO(ARTIFACT)
    )
    urls = [f"/api/artifact/{artifact.id}", f"/api/storage/object/{ARTIFACT_ID}"]

    with client:
        served = [client.get(url=url, headers=admin_headers) for url in urls]
        forged = seal(identifier=ARTIFACT_ID, content=b'{"hostname": "evil"}', key=key)
        (local_storage_dir / ARTIFACT_ID).write_bytes(forged)
        refused = [client.get(url=url, headers=admin_headers) for url in urls]

    assert [(response.status_code, response.content) for response in served] == [(200, ARTIFACT)] * 2
    assert [(response.status_code, response.json()) for response in refused] == [
        (409, checksum_refusal(ARTIFACT_ID))
    ] * 2


async def test_secret_published_in_the_example_files_does_not_decrypt_while_encryption_is_off(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    register_core_models_schema: SchemaBranch,
    register_builtin_models_schema: SchemaBranch,
    car_person_data_generic: dict[str, Node],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    published = "327f747f-efac-42be-9e73-999f08f86b92"
    monkeypatch.setattr(config.SETTINGS.security, "secret_key", published)
    artifact = await create_stored_artifact(
        db=db,
        car_person_data_generic=car_person_data_generic,
        storage_id=ARTIFACT_ID,
        checksum=hashlib.md5(ARTIFACT, usedforsecurity=False).hexdigest(),
    )
    forged = seal(identifier=ARTIFACT_ID, content=b'{"hostname": "evil"}', key=StorageKey.derive(published))
    (local_storage_dir / ARTIFACT_ID).write_bytes(forged)

    with client:
        response = client.get(url=f"/api/artifact/{artifact.id}", headers=admin_headers)

    assert (response.status_code, response.json()) == (
        500,
        {
            "data": None,
            "errors": [
                {
                    "message": (
                        f"The stored object {ARTIFACT_ID} is encrypted but this process has no key to decrypt it; "
                        "set INFRAHUB_STORAGE_ENCRYPTION_KEY, or INFRAHUB_SECURITY_SECRET_KEY when no dedicated key "
                        "was used, to the value that was in use when encryption was enabled"
                    ),
                    "extensions": {"code": 500},
                }
            ],
        },
    )


async def test_binary_content_is_served_byte_for_byte_whether_it_is_encrypted_or_not(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
) -> None:
    content = b"\xff\xfe\x00\x80 not valid UTF-8 \xc3\x28"
    InfrahubObjectStorage(settings=config.SETTINGS.storage, codec=AesGcmCodec(encryption_enabled)).store(
        identifier=LOOSE_ID, content=io.BytesIO(content)
    )
    (local_storage_dir / FILE_ID).write_bytes(content)

    with client:
        encrypted = client.get(url=f"/api/storage/object/{LOOSE_ID}", headers=admin_headers)
        plain = client.get(url=f"/api/storage/object/{FILE_ID}", headers=admin_headers)

    assert (local_storage_dir / LOOSE_ID).read_bytes()[:4] == b"IHSE"
    assert [(response.status_code, response.content) for response in (encrypted, plain)] == [(200, content)] * 2


async def test_server_does_not_start_with_the_published_secret(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.security, "secret_key", "327f747f-efac-42be-9e73-999f08f86b92")

    with (
        pytest.raises(
            StorageEncryptionError,
            match=(
                r"^INFRAHUB_SECURITY_SECRET_KEY still has the value published in Infrahub's example deployment "
                r"files; set a unique random secret, or set INFRAHUB_STORAGE_ENCRYPTION_KEY, before using storage "
                r"encryption$"
            ),
        ),
        client,
    ):
        pass


DEDICATED_KEY = "dedicated-storage-key-0123456789abcdef!"
PUBLISHED_SECRET = "327f747f-efac-42be-9e73-999f08f86b92"


async def test_dedicated_key_encrypts_at_rest_and_the_published_secret_plays_no_part(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.storage, "encryption_enabled", True)
    monkeypatch.setattr(config.SETTINGS.storage, "encryption_key", SecretStr(DEDICATED_KEY))
    monkeypatch.setattr(config.SETTINGS.security, "secret_key", PUBLISHED_SECRET)

    with client:
        upload = client.post(
            url="/api/storage/upload/content", json={"content": ARTIFACT.decode()}, headers=admin_headers
        )
        identifier = upload.json()["identifier"]
        response = client.get(url=f"/api/storage/object/{identifier}", headers=admin_headers)

    stored = (local_storage_dir / identifier).read_bytes()
    assert stored[:13] == b"IHSE\x01" + bytes.fromhex(StorageKey.derive(DEDICATED_KEY).fingerprint)
    assert b"leaf01" not in stored
    assert (response.status_code, response.content) == (200, ARTIFACT)


async def test_file_encrypted_with_the_secret_is_refused_once_a_dedicated_key_is_set(
    db: InfrahubDatabase,
    client: TestClient,
    local_storage_dir: Path,
    admin_headers: dict[str, str],
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with client:
        upload = client.post(
            url="/api/storage/upload/content", json={"content": ARTIFACT.decode()}, headers=admin_headers
        )
        identifier = upload.json()["identifier"]
        before = client.get(url=f"/api/storage/object/{identifier}", headers=admin_headers)

    monkeypatch.setattr(config.SETTINGS.storage, "encryption_key", SecretStr(DEDICATED_KEY))
    with client:
        after = client.get(url=f"/api/storage/object/{identifier}", headers=admin_headers)

    assert (before.status_code, before.content) == (200, ARTIFACT)
    assert (after.status_code, after.json()) == (409, refusal(identifier))


async def test_server_does_not_start_with_a_dedicated_key_that_is_too_short(
    db: InfrahubDatabase,
    client: TestClient,
    default_branch: Branch,
    authentication_base: Node,
    encryption_enabled: StorageKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.SETTINGS.storage, "encryption_key", SecretStr("too-short"))

    with (
        pytest.raises(
            StorageEncryptionError,
            match=r"^INFRAHUB_STORAGE_ENCRYPTION_KEY must be at least 32 characters long$",
        ),
        client,
    ):
        pass
