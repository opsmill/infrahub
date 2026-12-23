from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.computed_attribute.tasks import computed_attribute_setup_jinja2
from infrahub.context import InfrahubContext
from infrahub.core.constants import ComputedAttributeKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.schema import AttributeSchema, SchemaRoot
from infrahub.core.schema.computed_attribute import ComputedAttribute
from infrahub.core.schema.dropdown import DropdownChoice
from infrahub.events.schema_action import ChangedElementsPayload, SchemaUpdatedEvent
from tests.helpers.schema import WIDGET, save_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase


def _widget_schema(
    choice_label: str = "Core", code_template: str = "{{ name__value }}", description: str | None = None
) -> SchemaRoot:
    widget = deepcopy(WIDGET)
    widget.description = description
    widget.attributes.extend(
        [
            AttributeSchema(name="role", kind="Dropdown", choices=[DropdownChoice(name="core", label=choice_label)]),
            AttributeSchema(
                name="role_label",
                kind="Text",
                optional=True,
                read_only=True,
                computed_attribute=ComputedAttribute(
                    kind=ComputedAttributeKind.JINJA2, jinja2_template="{{ role__label }}"
                ),
            ),
            AttributeSchema(
                name="code",
                kind="Text",
                optional=True,
                read_only=True,
                computed_attribute=ComputedAttribute(kind=ComputedAttributeKind.JINJA2, jinja2_template=code_template),
            ),
        ]
    )
    return SchemaRoot(nodes=[widget])


class TestBranchSchemaChange(TestInfrahubApp):
    """A schema change on a branch updates the stored values it affects, even with the default branch template."""

    @pytest.fixture(scope="class")
    async def widget_id(
        self, db: InfrahubDatabase, initialize_registry: None, default_branch: Branch, client: InfrahubClient
    ) -> str:
        await save_schema(db=db, schema=_widget_schema())
        widget = await Node.init(db=db, schema=WIDGET.kind)
        await widget.new(db=db, name="alpha", role="core")
        await widget.save(db=db)
        return widget.id

    async def _update_schema(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        account: CoreAccount,
        schema: SchemaRoot,
        changed_fields: list[str],
    ) -> None:
        await save_schema(db=db, schema=schema, branch_name=branch.name)
        session = AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=account.id)
        await computed_attribute_setup_jinja2(
            context=InfrahubContext.init(branch=branch, account=session).to_event_context(),
            branch_name=branch.name,
            event_name=SchemaUpdatedEvent.event_name,
            changed_elements=ChangedElementsPayload(changed_fields={WIDGET.kind: changed_fields}),
        )

    @staticmethod
    async def _stored_value(db: InfrahubDatabase, widget_id: str, name: str, branch: Branch) -> str:
        widget = await NodeManager.get_one(db=db, id=widget_id, branch=branch, raise_on_error=True)
        return str(widget.get_attribute(name=name).value)

    async def test_renaming_a_dropdown_choice_updates_the_values_that_read_its_label(
        self, db: InfrahubDatabase, default_branch: Branch, widget_id: str, admin_account: CoreAccount
    ) -> None:
        branch = await create_branch(branch_name="rename-choice", db=db)

        await self._update_schema(
            db=db,
            branch=branch,
            account=admin_account,
            schema=_widget_schema(choice_label="Backbone"),
            changed_fields=["role"],
        )

        assert await self._stored_value(db=db, widget_id=widget_id, name="role_label", branch=branch) == "Backbone"
        assert await self._stored_value(db=db, widget_id=widget_id, name="role_label", branch=default_branch) == "Core"

    async def test_restoring_the_default_branch_template_updates_the_values(
        self, db: InfrahubDatabase, widget_id: str, admin_account: CoreAccount
    ) -> None:
        branch = await create_branch(branch_name="restore-template", db=db)
        await self._update_schema(
            db=db,
            branch=branch,
            account=admin_account,
            schema=_widget_schema(code_template="{{ name__value }}-branch"),
            changed_fields=["code"],
        )
        assert await self._stored_value(db=db, widget_id=widget_id, name="code", branch=branch) == "alpha-branch"

        # The description keeps the branch schema different from the default branch schema.
        await self._update_schema(
            db=db,
            branch=branch,
            account=admin_account,
            schema=_widget_schema(description="Only on the branch"),
            changed_fields=["code", "description"],
        )

        assert await self._stored_value(db=db, widget_id=widget_id, name="code", branch=branch) == "alpha"
