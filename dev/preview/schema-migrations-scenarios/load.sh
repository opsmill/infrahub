#!/usr/bin/env bash
# Load the schema migrations scenarios into an Infrahub instance, one script at a time.
# Stops at the first script that fails. FROM=<script> resumes at that script.
# WITH_LONG_HISTORY=1 also loads sc-long-history (55 schema loads, slow).
set -euo pipefail

SCENARIOS_DIR="$(cd "$(dirname "$0")" && pwd)"
REPOSITORY_ROOT="$(cd "$SCENARIOS_DIR/../../.." && pwd)"
export INFRAHUB_ADDRESS="${INFRAHUB_ADDRESS:-http://localhost:8000}"

if [ -z "${INFRAHUB_API_TOKEN:-}" ]; then
  echo "INFRAHUB_API_TOKEN is not set." >&2
  echo "Create an API token in Infrahub (account menu > Account settings > Tokens), then run:" >&2
  echo "  INFRAHUB_ADDRESS=$INFRAHUB_ADDRESS INFRAHUB_API_TOKEN=<token> $0" >&2
  exit 1
fi
export INFRAHUB_API_TOKEN

if ! curl --silent --fail --max-time 15 "$INFRAHUB_ADDRESS/api/config" >/dev/null; then
  echo "No answer from $INFRAHUB_ADDRESS/api/config. Check INFRAHUB_ADDRESS and that the instance is running." >&2
  exit 1
fi

cd "$REPOSITORY_ROOT"

SKIPPING="${FROM:+1}"
FROM="${FROM:-}"
run() {
  if [ -n "$SKIPPING" ] && [ "$1" != "$FROM" ]; then
    echo "### skip $*"
    return
  fi
  SKIPPING=""
  local script="$1"
  shift
  echo "### $script $*"
  uv run --no-project --with httpx --with pyyaml python "$SCENARIOS_DIR/$script" "$@"
}

# Schema migrations history, failed loads and merges.
run 00_load_base.py
run 04_schema_edits.py
run 01_seed_main.py
run 02_main_prebranch.py
run 03_create_branches.py
run 11_many_operations.py
run 12_many_operations_rename_kind.py
run 13_derived_migrations.py
run 14_failed.py
run 15_failed_number_pool.py
run 16_branch_loads_for_merges.py
run 19_merge_refused_branch.py
run 17_main_changes.py
run 21_main_fill_inventory_ref.py
run 18_merges.py sc-merge-refused
run 24_rolled_back_again.py
run 20_left_out_proposed_change.py BASE_BRANCH
run 26_merge_left_out_and_merged.py
run 25_open_proposed_change.py
run 22_show_merge.py sc-merge-refused sc-merge-rolled-back sc-left-out sc-merged

# Staged schema changes.
run 30_create_staged_branches.py
run 31_staged_ready.py
run 32_staged_would_fail.py
run 33_staged_deletes.py
run 34_staged_out_of_date.py
run 35_staged_schema_changed.py
run 36_staged_invalid.py
run 37_staged_many.py
run 38_staged_applied.py
run 39_staged_apply_failed.py
run 40_staged_apply_refused.py

if [ "${WITH_LONG_HISTORY:-}" = "1" ]; then
  run 10_long_history.py
fi

if [ -n "$SKIPPING" ]; then
  echo "FROM=$FROM does not name a script of this run." >&2
  exit 1
fi
echo "### scenarios loaded"
