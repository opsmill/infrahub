"""Constants shared across the pytest-playwright e2e suite.

Ported from frontend/app/tests/constants.ts so the Python suite uses the exact
same credentials, tokens and dataset definition as the legacy TypeScript suite.
"""

from __future__ import annotations

from pathlib import Path

# Seeded accounts (admin is the bootstrap admin; the others are created by
# models/infrastructure_edge.py and therefore require the `infrastructure_data`
# fixture before they can be used to authenticate).
ADMIN_CREDENTIALS = {"username": "admin", "password": "infrahub"}
READ_WRITE_CREDENTIALS = {"username": "cobrian", "password": "Password123"}
READ_ONLY_CREDENTIALS = {"username": "jbauer", "password": "Password123"}
ENG_TEAM_ONLY_CREDENTIALS = {"username": "shernandez", "password": "Password123"}

# The initial admin API token seeded by infrahub-testcontainers via the
# INFRAHUB_TESTING_INITIAL_ADMIN_TOKEN project variable. This is the same token
# the legacy graphql.ts helper used as the X-INFRAHUB-KEY header.
ADMIN_API_TOKEN = "06438eb2-8019-4776-878c-0941b1f1d1ec"

# The selector that proves a UI session is authenticated (the user menu).
AUTHENTICATED_MENU_TRIGGER = "authenticated-menu-trigger"

# The base schema files loaded as one set. Cross-domain references (e.g. dcim
# references LocationSite / IpamIPAddress) mean the whole directory must be
# applied together, exactly like `infrahubctl schema load models/base` — which
# loads the whole directory, so glob it rather than hardcoding a listing that
# silently drifts when a file is added to models/base/.
_MODELS_BASE_DIR = Path(__file__).resolve().parents[2] / "models" / "base"
BASE_SCHEMA_FILES = tuple(sorted(path.name for path in _MODELS_BASE_DIR.glob("*.yml")))

CHECK_DEVICE_DEFINITION = "check_device"
CHECK_DEVICE_TARGET_GROUP = "core_router"
BACKBONE_LINK_REDUNDANCY_DEFINITION = "backbone_link_redundancy"

UPSTREAM_INTERFACES_GENERATOR = "update_upstream_interfaces_description"
UPSTREAM_INTERFACES_GROUP = "upstream_interfaces"
