"""Create one branch per staged schema change state, from main."""

from lib import create_branch

for name in [
    "sc-staged-ready",
    "sc-staged-would-fail",
    "sc-staged-deletes",
    "sc-staged-out-of-date",
    "sc-staged-schema-changed",
    "sc-staged-invalid",
    "sc-staged-many",
    "sc-staged-applied",
    "sc-staged-apply-failed",
    "sc-staged-apply-refused",
]:
    create_branch(name)
