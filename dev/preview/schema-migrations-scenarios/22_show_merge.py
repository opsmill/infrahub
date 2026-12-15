"""Print the latest merge application of each branch given, with its steps and left-out operations."""

import sys

from lib import gql

QUERY = """query($name: String!) { InfrahubSchemaChangeMergeApplication(source_branch: $name) {
  status error at final_validations { count edges { node { constraint_name schema_kind result failing_nodes { total } } } }
  steps(limit: 50) { count edges { node { position direction status summary migrations { count }
    schema_change { id name branch }
    left_out_operations { reason operation { operation_type kind element_name property_name } } } } } } }"""

for name in sys.argv[1:]:
    application = gql(QUERY, {"name": name})["data"]["InfrahubSchemaChangeMergeApplication"]
    print(f"== {name}: {application['status']} at {application['at']}")
    if application["error"]:
        print("   error:", application["error"][:300])
    for edge in application["final_validations"]["edges"]:
        v = edge["node"]
        print(
            f"   final validation {v['constraint_name']} {v['schema_kind']} {v['result']} failing={v['failing_nodes']['total']}"
        )
    for edge in application["steps"]["edges"]:
        s = edge["node"]
        sc = s["schema_change"]
        print(
            f"   step {s['position']} {s['direction']} {s['status']} {s['summary']} migrations={s['migrations']['count']} -> {sc and (sc['branch'], sc['name'])}"
        )
        for left_out in s["left_out_operations"]:
            o = left_out["operation"]
            print(
                f"      left out {left_out['reason']}: {o['operation_type']} {o['kind']} {o['element_name']} {o['property_name']}"
            )
