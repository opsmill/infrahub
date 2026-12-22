from __future__ import annotations

import re
from typing import TYPE_CHECKING

from infrahub.cli.upgrade import _upgrade_check, console
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.schema_change.factory import build_schema_candidate_builder
from infrahub.license.models import LicenseStatus, LicenseValidity
from tests.adapters.license import FailingLicenseService, RecordingLicenseService

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.license.service import LicenseService

ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")
LOG_TIMES = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", re.MULTILINE)
BRANCH_REPORT_HEADER = "Branches: "
REFUSED_SECTION = (
    "License agreement: not accepted in the settings of this command "
    "The API servers and task workers do not start until INFRAHUB_LICENSE_AGREEMENT is set to an accepted value."
)
UNKNOWN_SECTION = "License: the status could not be determined. Check the logs."
CLOSING_LINE = "Run 'infrahub upgrade' to apply all changes."


async def _end_of_upgrade_check(db: InfrahubDatabase, service: LicenseService) -> str:
    """Run the upgrade check and return what it prints from the branch report on, without log times or wrapping."""
    with console.capture() as capture:
        await _upgrade_check(
            db=db,
            root_node_graph_version=GRAPH_VERSION,
            candidate_builder=build_schema_candidate_builder(),
            license_service=service,
        )
    printed = " ".join(LOG_TIMES.sub("", ANSI_STYLE.sub("", capture.get())).split())
    return printed.rpartition(BRANCH_REPORT_HEADER)[2]


class TestUpgradeCheckLicenseSection:
    async def test_refused_start_is_reported_after_the_branch_report_without_reading_the_status(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch
    ) -> None:
        service = RecordingLicenseService(status=LicenseStatus(status=LicenseValidity.VALID), allows_start=False)

        end_of_report = await _end_of_upgrade_check(db=db, service=service)

        assert end_of_report == f"No branches need rebase {REFUSED_SECTION} {CLOSING_LINE}"
        assert service.requested_at == []

    async def test_failing_service_is_reported_as_unknown_and_the_check_completes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch
    ) -> None:
        end_of_report = await _end_of_upgrade_check(db=db, service=FailingLicenseService())

        assert end_of_report == f"No branches need rebase {UNKNOWN_SECTION} {CLOSING_LINE}"
