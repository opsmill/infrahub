from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.exceptions import GraphQLError
from infrahub_sdk.protocols import CoreProposedChange

from infrahub.core.registry import registry
from infrahub.database.validation import verify_graph
from infrahub.proposed_change.constants import ProposedChangeState
from tests.helpers.schema_load import store_default_branch_schema
from tests.helpers.test_app import TestInfrahubApp

from .shared import create_node, kind_with, load_kinds, with_attribute_property

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase


DEVICE = kind_with(
    "Device",
    {"name": "name", "kind": "Text", "unique": True},
    {"name": "serial", "kind": "Text", "optional": True},
    namespace="Dcim",
)
RESULT_QUERY = """
query {
  CoreSchemaValidator { count }
  CoreSchemaCheck { count }
  InfrahubSchemaChangeBeforeMergeResult {
    status refusals
    steps {
      edges {
        node {
          status summary
          validations {
            edges {
              node {
                constraint_name path result
                failing_nodes { total hidden_count edges { node { id kind } } }
              }
            }
          }
        }
      }
    }
    data_validations { count }
  }
}
"""


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
class TestBeforeMergeResult(TestInfrahubApp):
    async def test_proposed_change_checks_and_merge_report_the_missing_serial(
        self, db: InfrahubDatabase, client: InfrahubClient
    ) -> None:
        await store_default_branch_schema(db=db)
        await load_kinds(client, DEVICE, branch_name=registry.default_branch)
        branch = await client.branch.create(branch_name="serial-mandatory")
        await load_kinds(client, with_attribute_property(DEVICE, "serial", optional=False), branch_name=branch.name)
        device_id = await create_node(client, "DcimDevice", name="core-01")

        change = await client.create(
            kind=CoreProposedChange,
            data={"name": branch.name, "source_branch": branch.name, "destination_branch": registry.default_branch},
        )
        await change.save()
        response = await client.execute_graphql(query=RESULT_QUERY, branch_name=branch.name)
        assert response["CoreSchemaValidator"] == {"count": 0}
        assert response["CoreSchemaCheck"] == {"count": 0}
        result = response["InfrahubSchemaChangeBeforeMergeResult"]
        assert result["status"] == "DONE"
        assert result["refusals"] == []
        assert result["data_validations"]["count"] == 0
        (step,) = [edge["node"] for edge in result["steps"]["edges"]]
        assert step["status"] == "WOULD_FAIL"
        (validation,) = [edge["node"] for edge in step["validations"]["edges"]]
        assert validation == {
            "constraint_name": "attribute.optional.update",
            "path": "schema/DcimDevice/serial/optional",
            "result": "FAILED",
            "failing_nodes": {
                "total": 1,
                "hidden_count": 0,
                "edges": [{"node": {"id": device_id, "kind": "DcimDevice"}}],
            },
        }

        change.state.value = ProposedChangeState.MERGED.value
        with pytest.raises(GraphQLError, match=r"attribute\.optional\.update") as refusal:
            await change.save()
        (error,) = refusal.value.errors
        assert error["message"] == (
            f"Schema change '{step['summary']}' (version 2): The validation {validation['constraint_name']} "
            "of the attribute 'serial' of 'DcimDevice' failed for 1 object. "
            "Cause: the change of 'optional' on the attribute 'serial' of 'DcimDevice'.\n"
            "Fix the objects that fail these validations, and merge again."
        )
        after_merge = await client.execute_graphql(
            query="{ CoreSchemaValidator { count } CoreSchemaCheck { count } }", branch_name=branch.name
        )
        assert after_merge == {"CoreSchemaValidator": {"count": 0}, "CoreSchemaCheck": {"count": 0}}
        await verify_graph(db=db, kinds=["DcimDevice"])
