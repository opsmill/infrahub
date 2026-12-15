"""Load models/base on main (schema change 00001)."""

from lib import base_schema, load

load("main", base_schema())
