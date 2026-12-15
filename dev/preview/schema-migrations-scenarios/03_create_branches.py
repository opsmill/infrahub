"""Create every scenario branch from main, after the seed data and the pre-branch schema change."""

from lib import create_branch

for name in [
    "sc-many-operations",
    "sc-derived-migrations",
    "sc-failed",
    "sc-long-history",
    "sc-left-out",
    "sc-merged",
    "sc-merge-refused",
    "sc-merge-rolled-back",
    "sc-empty",
]:
    create_branch(name)
