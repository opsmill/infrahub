import { LayersIcon } from "lucide-react";

import { constructPath } from "@/shared/api/rest/fetch";
import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import {
  BranchAttributeLabel,
  BranchAttributeValue,
} from "@/entities/branches/ui/branch-details/branch-attributes";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { getBranchDetailsUrl } from "@/entities/branches/ui/routing/branch-urls";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getStagedState } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetBranchSchemaVersion } from "@/entities/schema-changes/ui/queries/get-schema-changes.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  SCHEMA_CHANGE_URL_KEY,
  SCHEMA_MIGRATIONS_PATH,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import {
  STAGED_STATE_LOOK,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { getStagedStateTitle } from "@/entities/schema-changes/ui/staged-schema-change-summary";

/** The Schema migrations tab of the branch, or the Schema migrations page for the default branch, which has no tabs. */
function useSchemaMigrationsUrl(branchName: string, schemaChangeId?: string): string {
  const defaultBranch = useDefaultBranch();
  const branchParam = useBranchQueryParam(branchName);
  const selection = schemaChangeId ? [{ name: SCHEMA_CHANGE_URL_KEY, value: schemaChangeId }] : [];

  if (branchName === defaultBranch?.name) {
    return constructPath(SCHEMA_MIGRATIONS_PATH, [branchParam, ...selection]);
  }
  return getBranchDetailsUrl(branchName, "schema-migrations", selection);
}

function SchemaVersionLine({ branchName }: { branchName: string }) {
  const url = useSchemaMigrationsUrl(branchName);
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
      <Link to={url}>
        View the schema migrations
      </Link>
    </span>
  );
}

/** The staged schema of the branch and where it stands, for a user who can manage it, as the banner shows it. */
function StagedSchemaLine({ branchName }: { branchName: string }) {
  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: canManage });
  const url = useSchemaMigrationsUrl(branchName, staged?.id);

  if (!canManage || !staged) return null;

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
      <Link to={url}>Review the staged schema
      </Link>
    </span>
  );
}

/**
 * The Schema row of the details of a branch: its version and its staged schema, each linked to its
 * schema migrations. Reading schema changes requires an account, so an anonymous viewer gets no row.
 */
export function BranchSchemaSummary({ branchName }: { branchName: string }) {
  const { isAuthenticated } = useAuth();

  if (!isAuthenticated) return null;

  return (
    <>
      <BranchAttributeLabel>
        <LayersIcon className="size-3.5" /> Schema
      </BranchAttributeLabel>
      <BranchAttributeValue>
        <span className="flex flex-col gap-1.5">
          <SchemaVersionLine branchName={branchName} />
          <StagedSchemaLine branchName={branchName} />
        </span>
      </BranchAttributeValue>
    </>
  );
}
