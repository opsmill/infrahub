"""sc-staged-apply-failed: stage a NumberPool attribute scoped by site with 2 numbers per site (each site holds 3 racks), then apply it.

The impact's validations skip a scoped pool, so the impact passes and the migration fails during the apply.
"""

from lib import apply_staged, export_schema, find_kind, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-apply-failed"
schema = only(export_schema(BRANCH), "LocationRack", "LocationSite")
find_kind(schema, "LocationRack")["attributes"].append(
    {
        "name": "slot_number",
        "kind": "NumberPool",
        "read_only": True,
        "description": "Slot from a pool scoped by site, too small for the racks",
        "parameters": {"allocation_scope": ["site"], "ranges": [{"start": 1, "end": 2}]},
    }
)
find_kind(schema, "LocationSite")["attributes"].append({"name": "badge_policy", "kind": "Text", "optional": True})
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)
apply_staged(BRANCH)
summarize_staged(BRANCH)
