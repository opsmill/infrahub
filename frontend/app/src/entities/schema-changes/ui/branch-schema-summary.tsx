import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getStagedState } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetBranchSchemaVersion } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { SCHEMA_CHANGE_URL_KEY } from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import {
  STAGED_STATE_LOOK,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { getStagedStateTitle } from "@/entities/schema-changes/ui/staged-schema-change-summary";

function SchemaVersionLine({ branchName }: { branchName: string }) {
  const { data: version, error, isPending } = useGetBranchSchemaVersion(branchName);

  if (isPending) return <span className="text-foreground-muted">Loading...</span>;
  if (error) {
    return <span className="text-danger">Could not load the schema version: {error.message}</span>;
  }
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {version === null ? (
        <span className="text-foreground-muted">No schema change on this branch yet</span>
      ) : (
        <span>
          Schema version <span className="font-mono">{formatSchemaChangeVersion(version)}</span>
        </span>
      )}
      <Link to={getBranchDetailsUrl(branchName, "schema-migrations")}>
        View the schema migrations
      </Link>
    </span>
  );
}

/** The staged schema of the branch and where it stands, for a user who can manage it, as the banner shows it. */
function StagedSchemaLine({ branchName }: { branchName: string }) {
  const { isAuthenticated } = useAuth();
  const { canManage } = useCanManageStagedSchema(branchName);
  const isShown = isAuthenticated && canManage;
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: isShown });

  if (!isShown || !staged) return null;

  const state = getStagedState(staged);
  const { tone } = STAGED_STATE_LOOK[state];

  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="min-w-0">
        Staged schema: <span className="wrap-anywhere font-mono text-xs">{staged.name}</span> ·{" "}
        <span className={classNames("font-medium", STATUS_TONE_TEXT[tone])}>
          {getStagedStateTitle(state, branchName, staged.applies.at(-1)?.status ?? null)}
        </span>
      </span>
      <Link
        to={getBranchDetailsUrl(branchName, "schema-migrations", [
          { name: SCHEMA_CHANGE_URL_KEY, value: staged.id },
        ])}
      >
        Review the staged schema
      </Link>
    </span>
  );
}

/** The schema of a branch in the details of the branch: its version and its staged schema, each linked to the Schema migrations tab. */
export function BranchSchemaSummary({ branchName }: { branchName: string }) {
  return (
    <span className="flex flex-col gap-1.5">
      <SchemaVersionLine branchName={branchName} />
      <StagedSchemaLine branchName={branchName} />
    </span>
  );
}
