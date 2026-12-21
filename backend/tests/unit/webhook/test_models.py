import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from git import Actor, Repo
from infrahub_sdk import InfrahubClient

from infrahub.core.constants import GLOBAL_BRANCH_NAME, InfrahubKind
from infrahub.core.timestamp import Timestamp
from infrahub.events.models import EventBranchContext
from infrahub.events.models import EventContext as SourceEventContext
from infrahub.git.repository import InfrahubReadOnlyRepository
from infrahub.webhook.models import (
    MASKED_HEADER_VALUE,
    CustomWebhook,
    EventContext,
    HeaderKind,
    StandardWebhook,
    TransformWebhook,
    WebhookHeader,
    WebhookHeaderResolutionError,
)


def test_standard_webhook() -> None:
    webhook = StandardWebhook(
        name="test", url="http://test.com", event_type="test", validate_certificates=True, shared_key="test"
    )
    assert webhook.webhook_type == "StandardWebhook"

    cache_dict = {
        "name": "test",
        "url": "http://test.com",
        "event_type": "test",
        "validate_certificates": True,
        "custom_headers": [],
        "shared_key": "test",
        "webhook_type": "StandardWebhook",
    }
    assert webhook.to_cache() == cache_dict

    assert StandardWebhook.from_cache(cache_dict) == webhook


def test_standard_webhook_header() -> None:
    webhook = StandardWebhook(
        name="test", url="http://test.com", event_type="test", validate_certificates=True, shared_key="test"
    )
    test_id = UUID("217b4ebc-b84f-4736-b1ee-222182aed371")
    time1 = Timestamp("2025-02-27T11:43:49.064807Z")
    headers = webhook.build_headers(payload=None, uuid=test_id, at=time1)

    assert headers == {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "webhook-id": "msg_217b4ebcb84f4736b1ee222182aed371",
        "webhook-signature": "v1,BQN9AgPA4evuGDChi9VKxNKRwediIXsAQz8hVHMfKNg=",
        "webhook-timestamp": "1740656629",
    }


def test_build_headers_with_static_custom_header() -> None:
    """Static custom header is added alongside the default headers."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[WebhookHeader(key="Authorization", value="Bearer token", kind=HeaderKind.STATIC)],
    )
    headers = webhook.build_headers(payload=None)

    assert headers["Authorization"] == "Bearer token"
    assert headers["Accept"] == "application/json"
    assert headers["Content-Type"] == "application/json"


def test_custom_header_overrides_default() -> None:
    """Custom header overrides default header."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[WebhookHeader(key="Content-Type", value="text/plain", kind=HeaderKind.STATIC)],
    )
    headers = webhook.build_headers(payload=None)

    assert headers["Content-Type"] == "text/plain"


def test_cache_roundtrip_preserves_custom_headers() -> None:
    """to_cache()/from_cache() roundtrip preserves custom_headers."""
    headers = [
        WebhookHeader(key="X-Source", value="infrahub", kind=HeaderKind.STATIC),
        WebhookHeader(key="Y-Source", value="opsmill", kind=HeaderKind.STATIC),
    ]
    webhook = StandardWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        shared_key="key123",
        custom_headers=headers,
    )

    cache_data = webhook.to_cache()
    restored = StandardWebhook.from_cache(cache_data)

    assert restored.custom_headers == headers
    assert len(restored.custom_headers) == 2
    assert restored.custom_headers[0].key == "X-Source"
    assert restored.custom_headers[0].kind == "static"


def test_build_headers_resolves_environment_variable() -> None:
    """Environment variable header resolves from os.environ at send time."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[WebhookHeader(key="X-API-Key", value="MY_API_KEY", kind=HeaderKind.ENVIRONMENT)],
    )

    with patch.dict("os.environ", {"MY_API_KEY": "secret123"}):
        headers = webhook.build_headers(payload=None)

    assert headers["X-API-Key"] == "secret123"
    assert headers["Accept"] == "application/json"


def test_build_headers_fails_on_missing_environment_variable(cleared_environment: None) -> None:
    """A missing environment-sourced header fails the delivery instead of being silently skipped."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[
            WebhookHeader(key="X-API-Key", value="MISSING_VAR", kind=HeaderKind.ENVIRONMENT),
            WebhookHeader(key="X-Source", value="infrahub", kind=HeaderKind.STATIC),
        ],
    )

    with pytest.raises(
        WebhookHeaderResolutionError,
        match=r"^Webhook 'test': could not resolve header 'X-API-Key': Environment variable 'MISSING_VAR' not found$",
    ):
        webhook.build_headers(payload=None)


def test_build_headers_warns_on_duplicate_keys(caplog: pytest.LogCaptureFixture) -> None:
    """Duplicate header keys produce a warning and the last value wins."""
    webhook = CustomWebhook(
        name="dup-test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[
            WebhookHeader(key="X-Token", value="first", kind=HeaderKind.STATIC),
            WebhookHeader(key="X-Token", value="second", kind=HeaderKind.STATIC),
        ],
    )

    with caplog.at_level(logging.WARNING, logger="infrahub.webhook.models"):
        headers = webhook.build_headers(payload=None)

    assert headers["X-Token"] == "second"
    assert "duplicate header key 'X-Token'" in caplog.text
    assert "dup-test" in caplog.text


def test_webhook_signature_with_payload() -> None:
    """Signature is computed on compact JSON of the payload, not str(dict) or spaced JSON.

    Hardcoded expected value catches regressions if the serialization format changes.
    """
    webhook = StandardWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        shared_key="my-webhook-secret",
    )
    payload = {
        "data": {"id": "abc123", "kind": "BuiltinTag", "display_label": "my tag"},
        "event_type": "infrahub.node.created",
        "branch": "main",
    }
    test_id = UUID("217b4ebc-b84f-4736-b1ee-222182aed371")
    time1 = Timestamp("2025-02-27T11:43:49.064807Z")
    headers = webhook.build_headers(payload=payload, uuid=test_id, at=time1)

    assert headers == {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "webhook-id": "msg_217b4ebcb84f4736b1ee222182aed371",
        "webhook-timestamp": "1740656629",
        "webhook-signature": "v1,5JQxZW3lMNdaSnofcSV0Y3krxQ7aZI7EyThUqHVDGc4=",
    }


def _event_payload(source_context: SourceEventContext) -> dict:
    """Wrap a serialized event context the way it reaches the webhook processor."""
    return {"data": {}, "context": source_context.to_event()}


def test_event_context_from_event_extracts_account_id() -> None:
    account_id = "d3f1c0a2-7b3f-4ee3-9351-1065a393b80c"
    source_context = SourceEventContext(
        branch=EventBranchContext(name="test4", id="18c0f7a2-7b3f-7ee3-1351-1065a393b80c"),
        account_id=account_id,
    )

    context = EventContext.from_event(
        event_id="673a2d93-a9e0-464a-a635-aba2b42ff2b0",
        event_type="infrahub.branch.created",
        event_occured_at="2026-07-10 15:35:29.674921+00:00",
        event_payload=_event_payload(source_context),
    )

    assert context.account_id == account_id
    assert context.branch == "test4"


def test_event_context_from_event_global_branch_is_none() -> None:
    source_context = SourceEventContext(
        branch=EventBranchContext(name=GLOBAL_BRANCH_NAME),
        account_id="d3f1c0a2-7b3f-4ee3-9351-1065a393b80c",
    )

    context = EventContext.from_event(
        event_id="673a2d93-a9e0-464a-a635-aba2b42ff2b0",
        event_type="infrahub.branch.created",
        event_occured_at="2026-07-10 15:35:29.674921+00:00",
        event_payload=_event_payload(source_context),
    )

    assert context.branch is None


async def test_transform_webhook_runs_at_latest_commit_of_read_only_repository_ref(tmp_path: Path) -> None:
    """The local clone is one commit behind the remote, so its HEAD does not have the transform."""
    author = Actor(name="Test", email="test@test.local")
    origin_dir = tmp_path / "origin"
    origin = Repo.init(origin_dir, initial_branch="main")
    origin.index.commit("Before the transform", author=author, committer=author)
    clone = Repo.clone_from(url=str(origin_dir), to_path=tmp_path / "clone")
    (origin_dir / "transform.py").write_text("", encoding="utf-8")
    origin.index.add(["transform.py"])
    latest_commit = origin.index.commit("Add the transform", author=author, committer=author)

    webhook = TransformWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        repository_id="2f6d3f0e-5a41-4c71-9a43-0a1b2c3d4e5f",
        repository_name="read-only-repo",
        repository_kind=InfrahubKind.READONLYREPOSITORY,
        transform_name="transform",
        transform_class="Transform",
        transform_file="transform.py",
        transform_timeout=10,
        convert_query_response=False,
    )
    context = EventContext(id="event-1", branch="main", occured_at="2025-02-27T11:43:49Z", event="test")
    client = AsyncMock(spec=InfrahubClient)
    client.get.return_value = SimpleNamespace(ref=SimpleNamespace(value="main"))
    run_transform = AsyncMock()

    with (
        patch.object(InfrahubReadOnlyRepository, "initialize_local", AsyncMock()),
        patch.object(InfrahubReadOnlyRepository, "get_git_repo_main", return_value=clone),
        patch.object(InfrahubReadOnlyRepository, "execute_python_transform") as transform,
    ):
        transform.with_options.return_value = run_transform
        await webhook.compute_payload(data={}, context=context, client=client)

    assert run_transform.await_args.kwargs["commit"] == latest_commit.hexsha


def test_redact_headers_masks_environment_value_and_signature() -> None:
    """Environment-sourced values and the signature are masked; everything else stays verbatim."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[
            WebhookHeader(key="X-Static", value="plain", kind=HeaderKind.STATIC),
            WebhookHeader(key="Authorization", value="SECRET_TOKEN", kind=HeaderKind.ENVIRONMENT),
        ],
    )
    headers = {
        "Accept": "application/json",
        "X-Static": "plain",
        "Authorization": "resolved-secret-value",
        "webhook-id": "msg_1",
        "webhook-timestamp": "1740656629",
        "webhook-signature": "v1,c2lnbmF0dXJl",
    }

    redacted = webhook.redact_headers(headers)

    assert redacted == {
        "Accept": "application/json",
        "X-Static": "plain",
        "Authorization": MASKED_HEADER_VALUE,
        "webhook-id": "msg_1",
        "webhook-timestamp": "1740656629",
        "webhook-signature": MASKED_HEADER_VALUE,
    }
    assert headers["Authorization"] == "resolved-secret-value"  # the source mapping is left untouched


def test_redact_headers_masks_well_known_secret_headers_regardless_of_kind() -> None:
    """Credential-bearing headers are masked even when statically configured, matched case-insensitively."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[
            WebhookHeader(key="Authorization", value="Bearer static-token", kind=HeaderKind.STATIC),
            WebhookHeader(key="x-api-key", value="static-key", kind=HeaderKind.STATIC),
            WebhookHeader(key="X-Safe", value="plain", kind=HeaderKind.STATIC),
        ],
    )
    headers = {
        "Accept": "application/json",
        "Authorization": "Bearer static-token",
        "x-api-key": "static-key",
        "Cookie": "session=abc",
        "X-Safe": "plain",
    }

    redacted = webhook.redact_headers(headers)

    assert redacted == {
        "Accept": "application/json",
        "Authorization": MASKED_HEADER_VALUE,
        "x-api-key": MASKED_HEADER_VALUE,
        "Cookie": MASKED_HEADER_VALUE,
        "X-Safe": "plain",
    }


def test_redact_headers_without_sensitive_headers_returns_equal_copy() -> None:
    """With no environment header and no signature, nothing is masked."""
    webhook = CustomWebhook(
        name="test",
        url="http://test.com",
        event_type="test",
        validate_certificates=True,
        custom_headers=[WebhookHeader(key="X-Static", value="plain", kind=HeaderKind.STATIC)],
    )
    headers = {"Accept": "application/json", "X-Static": "plain"}

    redacted = webhook.redact_headers(headers)

    assert redacted == headers
    assert redacted is not headers
