import { LayersIcon } from "lucide-react";

import { Link } from "@/shared/components/ui/link";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import {
  BranchAttributeLabel,
  BranchAttributeValue,
} from "@/entities/branches/ui/branch-details/branch-attributes";
import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";
import { useBranchUrls } from "@/entities/branches/ui/routing/branch-urls";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import { formatSchemaChangeVersion } from "@/entities/schema-changes/domain/rules/schema-change-history";
import { getStagedState } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetBranchSchemaVersion } from "@/entities/schema-changes/ui/queries/get-branch-schema-version.query";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  SCHEMA_MIGRATIONS_PATH,
  useSchemaMigrationUrls,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import {
  STAGED_STATE_LOOK,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";
import { getStagedStateTitle } from "@/entities/schema-changes/ui/staged-schema-change-summary";

/** The Schema Migrations tab of the branch, or the Schema Migrations page for the default branch, which has no tabs. */
function useSchemaMigrationsUrl(branchName: string): string {
  const appHref = useAppHref();
  const branchUrls = useBranchUrls();

  const defaultBranch = useDefaultBranch();
  const branchParam = useBranchQueryParam(branchName);

  if (branchName === defaultBranch?.name) {
    return appHref(SCHEMA_MIGRATIONS_PATH, { branch: branchParam });
  }
  return branchUrls.details(branchName, "schema-migrations");
}

function SchemaVersionLine({ branchName }: { branchName: string }) {
  const url = useSchemaMigrationsUrl(branchName);
  const { data: version, error, isPending } = useGetBranchSchemaVersion({ branchName });

  if (isPending) return <span className="text-foreground-muted">Loading...</span>;
  if (error) {
    return <span className="text-danger">Could not load the schema revision: {error.message}</span>;
  }
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {version === null ? (
        <span className="text-foreground-muted">No schema revision on this branch yet</span>
      ) : (
        <span>
          Schema revision <span className="font-mono">{formatSchemaChangeVersion(version)}</span>
        </span>
      )}
      <Link to={url}>View Schema Migrations</Link>
    </span>
  );
}

/** The staged schema of the branch and where it stands, for a user who can manage it, as the banner shows it. */
function StagedSchemaLine({ branchName }: { branchName: string }) {
  const schemaMigrationUrls = useSchemaMigrationUrls();

  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged, error } = useGetStagedSchemaChange({ branchName }, { enabled: canManage });
  const url = schemaMigrationUrls.staged(useBranchQueryParam(branchName));

  if (!canManage) return null;
  if (error)
    return (
      <span className="text-danger">
        Could not verify the staged schema. <Link to={url}>Review the staged schema</Link>
      </span>
    );
  if (!staged) return null;

  const state = getStagedState(staged);
  const { tone } = STAGED_STATE_LOOK[state];

  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="min-w-0">
        Staged schema: <span className="font-mono text-xs wrap-anywhere">{staged.name}</span> ·{" "}
        <span className={classNames("font-medium", STATUS_TONE_TEXT[tone])}>
          {getStagedStateTitle(state, staged.applies.at(-1)?.status ?? null, staged.impact?.status)}
        </span>
      </span>
      <Link to={url}>Review the staged schema</Link>
    </span>
  );
}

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
