from __future__ import annotations

import hashlib
import io
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from starlette.datastructures import UploadFile
from structlog.testing import capture_logs

from infrahub import config
from infrahub.core import registry
from infrahub.core.account import ObjectPermission
from infrahub.core.constants import InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.node import Node
from infrahub.core.schema import SchemaRoot
from infrahub.graphql.initialization import prepare_graphql_params
from tests.adapters.storage import DummyObjectStorage
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions
from tests.helpers.schema import FILE_CONTRACT
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import Generator

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from tests.helpers.test_client import InfrahubTestClient


class TestFileObjectDownload(TestInfrahubApp):
    """Tests for FileObject REST API download endpoints."""

    @pytest.fixture(scope="class")
    def admin_headers(self, api_admin_token: str) -> dict[str, str]:
        return {"X-INFRAHUB-KEY": api_admin_token}

    @pytest.fixture(scope="class")
    async def no_permission_headers(self, db: InfrahubDatabase, file_contract_schema: None) -> dict[str, str]:
        """Create an account with no group membership (no permissions)."""
        account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
        await account.new(db=db, name="no-permission-user", password="password123")
        await account.save(db=db)

        token = await Node.init(db=db, schema=InfrahubKind.ACCOUNTTOKEN)
        await token.new(db=db, token="no-permission-token", account=account)
        await token.save(db=db)

        return {"X-INFRAHUB-KEY": token.token.value}

    @pytest.fixture(scope="class")
    async def view_permission_headers(self, db: InfrahubDatabase, file_contract_schema: None) -> dict[str, str]:
        """Create an account with VIEW permission only."""
        account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
        await account.new(db=db, name="view-permission-user", password="password123")
        await account.save(db=db)

        await define_permissions(
            account=account,
            db=db,
            object_permissions=[
                ObjectPermission(
                    namespace="*",
                    name="*",
                    action=PermissionAction.VIEW.value,
                    decision=PermissionDecision.ALLOW_ALL.value,
                ),
            ],
        )

        token = await Node.init(db=db, schema=InfrahubKind.ACCOUNTTOKEN)
        await token.new(db=db, token="view-permission-token", account=account)
        await token.save(db=db)

        return {"X-INFRAHUB-KEY": token.token.value}

    @pytest.fixture(scope="class")
    def dummy_storage(self) -> Generator[DummyObjectStorage]:
        storage = DummyObjectStorage()
        original_storage = registry._storage
        registry._storage = storage
        yield storage
        registry._storage = original_storage

    @pytest.fixture(scope="class")
    async def file_contract_schema(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_schema: None, initialize_registry: None
    ) -> None:
        schema_root = SchemaRoot(nodes=[FILE_CONTRACT])
        registry.schema.register_schema(schema=schema_root, branch=default_branch.name)

    @pytest.fixture(scope="class")
    async def file_object_node(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> Node:
        """Create a FileObject node with stored content."""
        file_content = b"test file content for download"
        storage_id = "test-storage-id-123"
        checksum = hashlib.sha1(file_content, usedforsecurity=False).hexdigest()

        dummy_storage.store(identifier=storage_id, content=io.BytesIO(file_content))

        node = await Node.init(db=db, schema="TestingFileContract")
        await node.new(
            db=db,
            file_name="test-document.txt",
            file_size=len(file_content),
            file_type="text/plain",
            checksum=checksum,
            storage_id=storage_id,
            description="Test file for download",
        )
        await node.save(db=db)
        return node

    @pytest.fixture(scope="class")
    async def binary_file_object_node(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> Node:
        """Create a FileObject node with binary content."""
        # PNG header + some binary data
        file_content = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        storage_id = "test-binary-storage-id-456"
        checksum = hashlib.sha1(file_content, usedforsecurity=False).hexdigest()

        dummy_storage.store(identifier=storage_id, content=io.BytesIO(file_content))

        node = await Node.init(db=db, schema="TestingFileContract")
        await node.new(
            db=db,
            file_name="test-image.png",
            file_size=len(file_content),
            file_type="image/png",
            checksum=checksum,
            storage_id=storage_id,
            description="Binary test file",
        )
        await node.save(db=db)
        return node

    async def test_download_returns_correct_content(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that download endpoint returns the exact file content."""
        node_id = file_object_node.id
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=admin_headers)

        assert response.status_code == 200
        assert response.content == dummy_storage._files[storage_id]

    async def test_download_binary_file(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        binary_file_object_node: Node,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that binary files are returned correctly without encoding issues."""
        node_id = binary_file_object_node.id
        storage_id = binary_file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=admin_headers)

        assert response.status_code == 200
        assert response.content == dummy_storage._files[storage_id]
        assert response.content[:8] == b"\x89PNG\r\n\x1a\n"

    async def test_download_returns_correct_content_type(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that response has the correct Content-Type from the FileObject node."""
        node_id = file_object_node.id
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=admin_headers)

        assert response.status_code == 200
        assert response.headers["content-type"] == f"{file_object_node.file_type.value}; charset=utf-8"

    async def test_download_returns_content_disposition_header(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that response has Content-Disposition header with the filename."""
        node_id = file_object_node.id
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=admin_headers)

        assert response.status_code == 200
        assert "content-disposition" in response.headers
        content_disposition = response.headers["content-disposition"]
        assert "test-document.txt" in content_disposition
        assert content_disposition.startswith("attachment;")

    async def test_download_with_preview_returns_inline_disposition(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that preview=true returns Content-Disposition: inline for browser display."""
        node_id = file_object_node.id
        response = await test_client.get(f"/api/storage/files/{node_id}?preview=true", headers=admin_headers)

        assert response.status_code == 200
        assert "content-disposition" in response.headers
        content_disposition = response.headers["content-disposition"]
        assert "test-document.txt" in content_disposition
        assert content_disposition.startswith("inline;")

    async def test_download_nonexistent_node_returns_404(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
    ) -> None:
        """Test that downloading a nonexistent node returns 404."""
        response = await test_client.get("/api/storage/files/nonexistent-node-id", headers=admin_headers)

        assert response.status_code == 404

    async def test_download_without_view_permission_returns_403(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        no_permission_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that users without VIEW permission cannot download files."""
        node_id = file_object_node.id
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=no_permission_headers)

        assert response.status_code == 403

    async def test_download_with_view_permission_succeeds(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        view_permission_headers: dict[str, str],
        file_object_node: Node,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that users with VIEW permission can download files."""
        node_id = file_object_node.id
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/files/{node_id}", headers=view_permission_headers)

        assert response.status_code == 200
        assert response.content == dummy_storage._files[storage_id]

    async def test_download_by_hfid_returns_correct_content(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that download by HFID returns the correct file content."""
        file_name = file_object_node.file_name.value
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(
            f"/api/storage/files/by-hfid/TestingFileContract?hfid={file_name}", headers=admin_headers
        )

        assert response.status_code == 200
        assert response.content == dummy_storage._files[storage_id]

    async def test_download_by_hfid_returns_correct_headers(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that download by HFID returns correct Content-Type and Content-Disposition headers."""
        file_name = file_object_node.file_name.value
        response = await test_client.get(
            f"/api/storage/files/by-hfid/TestingFileContract?hfid={file_name}", headers=admin_headers
        )

        assert response.status_code == 200
        assert response.headers["content-type"] == f"{file_object_node.file_type.value}; charset=utf-8"
        assert "content-disposition" in response.headers
        assert file_name in response.headers["content-disposition"]

    async def test_download_by_hfid_nonexistent_hfid_returns_404(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
    ) -> None:
        """Test that downloading with nonexistent HFID returns 404."""
        response = await test_client.get(
            "/api/storage/files/by-hfid/TestingFileContract?hfid=nonexistent", headers=admin_headers
        )

        assert response.status_code == 404

    async def test_download_by_hfid_invalid_kind_returns_422(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
    ) -> None:
        """Test that downloading with nonexistent kind returns 422."""
        response = await test_client.get(
            "/api/storage/files/by-hfid/NonexistentKind?hfid=value1", headers=admin_headers
        )

        assert response.status_code == 422, response.json()
        assert "NonexistentKind" in response.json()["errors"][0]["message"]

    async def test_download_by_hfid_non_fileobject_kind_returns_400(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
    ) -> None:
        """Test that downloading with a kind that doesn't inherit from CoreFileObject returns 400."""
        response = await test_client.get(
            f"/api/storage/files/by-hfid/{InfrahubKind.ACCOUNT}?hfid=admin", headers=admin_headers
        )

        assert response.status_code == 400
        assert "is not a file object" in response.json()["detail"]

    async def test_download_by_hfid_without_permission_returns_403(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        no_permission_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that users without VIEW permission cannot download by HFID."""
        file_name = file_object_node.file_name.value
        response = await test_client.get(
            f"/api/storage/files/by-hfid/TestingFileContract?hfid={file_name}", headers=no_permission_headers
        )

        assert response.status_code == 403

    async def test_download_by_hfid_with_multi_value_hfid(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that download by HFID works with multi-value human_friendly_id."""
        multi_hfid_schema = deepcopy(FILE_CONTRACT)
        multi_hfid_schema.name = "MultiHfidFileContract"
        multi_hfid_schema.human_friendly_id = ["file_name__value", "file_type__value"]

        schema_root = SchemaRoot(nodes=[multi_hfid_schema])
        registry.schema.register_schema(schema=schema_root, branch=default_branch.name)

        file_content = b"multi-hfid test content"
        storage_id = "multi-hfid-storage-id"
        checksum = hashlib.sha1(file_content, usedforsecurity=False).hexdigest()
        dummy_storage.store(identifier=storage_id, content=io.BytesIO(file_content))

        node = await Node.init(db=db, schema="TestingMultiHfidFileContract")
        await node.new(
            db=db,
            file_name="multi-hfid-doc.pdf",
            file_size=len(file_content),
            file_type="application/pdf",
            checksum=checksum,
            storage_id=storage_id,
        )
        await node.save(db=db)

        response = await test_client.get(
            "/api/storage/files/by-hfid/TestingMultiHfidFileContract?hfid=multi-hfid-doc.pdf&hfid=application/pdf",
            headers=admin_headers,
        )

        assert response.status_code == 200
        assert response.content == file_content

    async def test_download_by_storage_id_returns_correct_content(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        """Test that download by storage ID returns the exact file content."""
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/files/by-storage-id/{storage_id}", headers=admin_headers)

        assert response.status_code == 200
        assert response.content == dummy_storage._files[storage_id]

    async def test_download_by_storage_id_returns_correct_headers(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that download by storage ID returns correct Content-Type and Content-Disposition headers."""
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/files/by-storage-id/{storage_id}", headers=admin_headers)

        assert response.status_code == 200
        assert response.headers["content-type"] == f"{file_object_node.file_type.value}; charset=utf-8"
        assert "content-disposition" in response.headers
        assert "test-document.txt" in response.headers["content-disposition"]

    async def test_download_by_storage_id_nonexistent_returns_404(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
    ) -> None:
        """Test that downloading a nonexistent storage ID returns 404."""
        response = await test_client.get(
            "/api/storage/files/by-storage-id/nonexistent-storage-id", headers=admin_headers
        )

        assert response.status_code == 404

    async def test_download_by_storage_id_without_permission_returns_403(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        no_permission_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that users without VIEW permission cannot download by storage ID."""
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(
            f"/api/storage/files/by-storage-id/{storage_id}", headers=no_permission_headers
        )

        assert response.status_code == 403

    async def test_legacy_storage_endpoint_rejects_file_object_access(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_object_node: Node,
    ) -> None:
        """Test that the legacy storage endpoint rejects access to FileObject files."""
        storage_id = file_object_node.storage_id.value
        response = await test_client.get(f"/api/storage/object/{storage_id}", headers=admin_headers)

        assert response.status_code == 403
        assert response.json()["detail"] == f"Use /api/storage/files/by-storage-id/{storage_id} instead."


CONTRACT = b"%PDF-1.7 maintenance contract"
MODIFIED_CONTRACT = b"%PDF-1.7 maintenance contract with another bank account"


def sha1(content: bytes) -> str:
    return hashlib.sha1(content, usedforsecurity=False).hexdigest()


def mismatch_message(storage_id: str) -> str:
    return (
        f"The stored file of this file object ({storage_id}) does not match the checksum recorded for it, "
        "so it was not served. Upload the file again to restore it."
    )


@dataclass
class DownloadEndpoint:
    name: str
    url: str


DOWNLOAD_ENDPOINTS = [
    DownloadEndpoint(name="by-node-id", url="/api/storage/files/{node_id}"),
    DownloadEndpoint(name="by-storage-id", url="/api/storage/files/by-storage-id/{storage_id}"),
    DownloadEndpoint(name="by-hfid", url="/api/storage/files/by-hfid/TestingFileContract?hfid={file_name}"),
]


class TestFileObjectChecksum(TestInfrahubApp):
    """Tests for the checksum check of the FileObject download endpoints."""

    @pytest.fixture(scope="class")
    def admin_headers(self, api_admin_token: str) -> dict[str, str]:
        return {"X-INFRAHUB-KEY": api_admin_token}

    @pytest.fixture(scope="class")
    def dummy_storage(self) -> Generator[DummyObjectStorage]:
        storage = DummyObjectStorage()
        original_storage = registry._storage
        registry._storage = storage
        yield storage
        registry._storage = original_storage

    @pytest.fixture(scope="class")
    async def file_contract_schema(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_schema: None, initialize_registry: None
    ) -> None:
        registry.schema.register_schema(schema=SchemaRoot(nodes=[FILE_CONTRACT]), branch=default_branch.name)

    @staticmethod
    async def create_contract(
        db: InfrahubDatabase, dummy_storage: DummyObjectStorage, name: str, checksum: str = sha1(CONTRACT)
    ) -> Node:
        storage_id = f"{name}-storage-id"
        dummy_storage.store(identifier=storage_id, content=io.BytesIO(CONTRACT))
        node = await Node.init(db=db, schema="TestingFileContract")
        await node.new(
            db=db,
            file_name=f"{name}.pdf",
            file_size=len(CONTRACT),
            file_type="application/pdf",
            checksum=checksum,
            storage_id=storage_id,
        )
        await node.save(db=db)
        return node

    @staticmethod
    def url_of(endpoint: DownloadEndpoint, node: Node) -> str:
        return endpoint.url.format(node_id=node.id, storage_id=node.storage_id.value, file_name=node.file_name.value)

    @pytest.mark.parametrize("endpoint", DOWNLOAD_ENDPOINTS, ids=lambda endpoint: endpoint.name)
    async def test_file_is_served_only_while_it_matches_its_checksum(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
        endpoint: DownloadEndpoint,
    ) -> None:
        node = await self.create_contract(db=db, dummy_storage=dummy_storage, name=f"served-{endpoint.name}")
        storage_id = node.storage_id.value
        url = self.url_of(endpoint=endpoint, node=node)

        unchanged = await test_client.get(url, headers=admin_headers)
        dummy_storage.store(identifier=storage_id, content=io.BytesIO(MODIFIED_CONTRACT))
        with capture_logs() as logs:
            modified = await test_client.get(url, headers=admin_headers)
        dummy_storage.delete(identifier=storage_id)
        missing = await test_client.get(url, headers=admin_headers)

        assert (unchanged.status_code, unchanged.content) == (200, CONTRACT)
        assert (modified.status_code, modified.json()) == (
            409,
            {"data": None, "errors": [{"message": mismatch_message(storage_id), "extensions": {"code": 409}}]},
        )
        assert [
            log for log in logs if log["event"] == "Refused to serve a file object that does not match its checksum"
        ] == [
            {
                "event": "Refused to serve a file object that does not match its checksum",
                "log_level": "warning",
                "storage_id": storage_id,
            }
        ]
        assert missing.status_code == 404

    async def test_modified_file_is_served_when_the_check_is_turned_off(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        node = await self.create_contract(db=db, dummy_storage=dummy_storage, name="check-off")
        dummy_storage.store(identifier=node.storage_id.value, content=io.BytesIO(MODIFIED_CONTRACT))
        monkeypatch.setattr(config.SETTINGS.storage, "verify_artifact_checksum", False)

        responses = [
            await test_client.get(self.url_of(endpoint=endpoint, node=node), headers=admin_headers)
            for endpoint in DOWNLOAD_ENDPOINTS
        ]

        assert [(response.status_code, response.content) for response in responses] == [(200, MODIFIED_CONTRACT)] * 3

    async def test_file_object_without_checksum_is_refused(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        node = await self.create_contract(db=db, dummy_storage=dummy_storage, name="no-checksum", checksum="")

        response = await test_client.get(f"/api/storage/files/{node.id}", headers=admin_headers)

        assert (response.status_code, response.json()["errors"]) == (
            409,
            [
                {
                    "message": (
                        f"This file object has no recorded checksum to check its stored file ({node.storage_id.value}) "
                        "against, so it was not served. Upload the file again to restore it."
                    ),
                    "extensions": {"code": 409},
                }
            ],
        )

    async def test_file_object_with_a_checksum_that_cannot_be_compared_is_refused(
        self,
        db: InfrahubDatabase,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        node = await self.create_contract(
            db=db, dummy_storage=dummy_storage, name="unknown-format", checksum="not-a-sha1-digest"
        )

        response = await test_client.get(f"/api/storage/files/{node.id}", headers=admin_headers)

        assert (response.status_code, response.json()["errors"]) == (
            409,
            [{"message": mismatch_message(node.storage_id.value), "extensions": {"code": 409}}],
        )

    async def test_refused_file_is_restored_by_uploading_it_again(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        test_client: InfrahubTestClient,
        admin_headers: dict[str, str],
        file_contract_schema: None,
        dummy_storage: DummyObjectStorage,
    ) -> None:
        node = await self.create_contract(db=db, dummy_storage=dummy_storage, name="restored")
        dummy_storage.store(identifier=node.storage_id.value, content=io.BytesIO(MODIFIED_CONTRACT))
        refused = await test_client.get(f"/api/storage/files/{node.id}", headers=admin_headers)

        default_branch.update_schema_hash()
        gql_params = await prepare_graphql_params(db=db, branch=default_branch)
        upload = await graphql(
            schema=gql_params.schema,
            source="""
            mutation UploadAgain($id: String!, $file: Upload) {
                TestingFileContractUpdate(data: { id: $id }, file: $file) {
                    ok
                }
            }
            """,
            context_value=gql_params.context,
            variable_values={"id": node.id, "file": UploadFile(file=io.BytesIO(CONTRACT), filename="restored.pdf")},
        )
        restored = await test_client.get(f"/api/storage/files/{node.id}", headers=admin_headers)

        assert refused.status_code == 409
        assert (upload.errors, upload.data) == (None, {"TestingFileContractUpdate": {"ok": True}})
        assert (restored.status_code, restored.content) == (200, CONTRACT)
