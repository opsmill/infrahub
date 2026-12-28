import { LinkButton } from "@infrahub/ui";
import { useMatch } from "react-router";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { Notice } from "@/shared/components/ui/notice";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  SCHEMA_MIGRATIONS_PATH,
  STAGED_SCHEMA_PATH,
  useSchemaMigrationUrls,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import { getStatusLook } from "@/entities/schema-changes/ui/schema-change.view";

// The icon of the Staged status, so the banner and the schema change it leads to look the same.
const STAGED_ICON = getStatusLook(SchemaChangeStatus.STAGED).icon;

function Banner({ branchName }: { branchName: string }) {
  const schemaMigrationUrls = useSchemaMigrationUrls();

  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged, isSuccess } = useGetStagedSchemaChange(
    { branchName },
    { enabled: canManage }
  );
  const branchParam = useBranchQueryParam(branchName);

  if (!canManage || !isSuccess || !staged) return null;

  return (
    <Notice
      variant="info"
      role="status"
      icon={null}
      className="min-h-12.5 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl border"
    >
      <Icon icon={STAGED_ICON} aria-hidden="true" className="size-4 shrink-0 text-info" />
      <span className="min-w-0 grow basis-48">
        The branch <span className="font-semibold wrap-anywhere">{branchName}</span> has a staged
        schema.
      </span>
      <LinkButton
        variant="outline"
        size="sm"
        className="shrink-0"
        href={schemaMigrationUrls.staged(branchParam)}
      >
        Review the staged schema
      </LinkButton>
    </Notice>
  );
}

export function StagedSchemaChangeBanner() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();

  const onStagedPage = useMatch(STAGED_SCHEMA_PATH);

  const onMigrationsPage = useMatch(SCHEMA_MIGRATIONS_PATH);
  const branchTab = useMatch("/branches/:branchName/schema-migrations");
  const showsMergeNotice =
    !currentBranch.is_default &&
    (onMigrationsPage || branchTab?.params.branchName === currentBranch.name);

  if (!isAuthenticated || onStagedPage || showsMergeNotice) return null;
  return <Banner branchName={currentBranch.name} />;
}
