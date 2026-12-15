"""Load models/base on main (schema change 00001), unless main already holds it, as on an instance with the demo data."""

from lib import base_schema, load, schema_diff

schema = base_schema()
diff = schema_diff("main", schema)
if any(diff.get(section) for section in ("added", "changed", "removed")):
    load("main", schema)
else:
    print("  main already holds models/base, no load")
