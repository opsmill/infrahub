from __future__ import annotations

import pytest

from infrahub.config import LICENSE_AGREEMENT_ENV_VAR, ConfiguredSettings, LicenseSettings, load


def test_license_agreement_is_unset_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAHUB_LICENSE_AGREEMENT", raising=False)

    assert LicenseSettings().agreement is None


def test_license_agreement_is_read_from_its_prefixed_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_LICENSE_AGREEMENT", "eval")

    assert LICENSE_AGREEMENT_ENV_VAR == "INFRAHUB_LICENSE_AGREEMENT"
    assert load(config_data={"main": {}}).license.agreement == "eval"


@pytest.mark.parametrize("blank", ["", "   ", "\n"], ids=["empty", "spaces", "newline"])
def test_blank_license_agreement_counts_as_unset(monkeypatch: pytest.MonkeyPatch, blank: str) -> None:
    """Deployment templates render an unset variable as an empty string, which must not count as a value."""
    monkeypatch.setenv("INFRAHUB_LICENSE_AGREEMENT", blank)

    assert LicenseSettings().agreement is None


def test_license_section_of_the_configuration_reaches_the_settings() -> None:
    configured = ConfiguredSettings(settings=load(config_data={"license": {"agreement": "license-value"}}))

    assert configured.license.agreement == "license-value"


@pytest.mark.parametrize("name", ["LICENSE", "license"])
def test_a_variable_named_after_the_license_section_does_not_stop_the_settings_from_loading(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "MIT")
    monkeypatch.setenv("INFRAHUB_LICENSE_AGREEMENT", "license-value")

    settings = load(config_data={"main": {}})

    assert settings.license.agreement == "license-value"
