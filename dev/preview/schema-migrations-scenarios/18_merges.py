"""Merge the merge-scenario branches one at a time and print the merge application of each.

Usage: python 18_merges.py <branch> [<branch> ...]
"""

import json
import sys

from lib import gql

MERGE = "mutation($name: String!) { BranchMerge(data: {name: $name}, wait_until_completion: true) { ok } }"
APPLICATION = """query($name: String!) { InfrahubSchemaChangeMergeApplication(source_branch: $name) {
  status error type at final_validations { count edges { node { constraint_name schema_kind field_name result error failing_nodes { total count hidden_count edges { node { id kind display_label detail } } } } } }
  steps(limit: 50) { count edges { node { position direction status summary left_out_operations { reason operation { operation_type kind element_name property_name } } } } } } }"""

for name in sys.argv[1:]:
    print(f"== merge {name}")
    result = gql(MERGE, {"name": name}, check=False)
    print(json.dumps(result)[:1500])
    application = gql(APPLICATION, {"name": name}, check=False)
    print(json.dumps(application, indent=1)[:6000])
