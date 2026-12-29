from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from infrahub.config import LICENSE_AGREEMENT_ENV_VAR, ConfiguredSettings, LicenseSettings, load

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class LicenseAgreementSourceCase:
    name: str
    file_value: str
    env_value: str | None
    expected: str | None


AGREEMENT_SOURCE_CASES: list[LicenseAgreementSourceCase] = [
    LicenseAgreementSourceCase(name="empty_file_value", file_value="", env_value="eval", expected="eval"),
    LicenseAgreementSourceCase(name="whitespace_file_value", file_value="   ", env_value="eval", expected="eval"),
    LicenseAgreementSourceCase(name="blank_without_variable", file_value=" ", env_value=None, expected=None),
    LicenseAgreementSourceCase(name="file_wins", file_value="file-value", env_value="eval", expected="file-value"),
    LicenseAgreementSourceCase(name="no_trimming", file_value=" eval ", env_value="eval", expected=" eval "),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in AGREEMENT_SOURCE_CASES])
def test_license_agreement_file_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, test_case: LicenseAgreementSourceCase
) -> None:
    if test_case.env_value is None:
        monkeypatch.delenv(LICENSE_AGREEMENT_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(LICENSE_AGREEMENT_ENV_VAR, test_case.env_value)
    config_file = tmp_path / "infrahub.toml"
    config_file.write_text(f'[license]\nagreement = "{test_case.file_value}"\n', encoding="utf-8")

    assert load(config_file_name=config_file).license.agreement == test_case.expected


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
