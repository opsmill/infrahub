import { Card, LinkButton } from "@infrahub/ui";
import { useMatch } from "react-router";

import { SchemaChangeStatus } from "@/shared/api/graphql/generated/types";
import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import {
  getStagedSchemaUrl,
  SCHEMA_MIGRATIONS_PATH,
  STAGED_SCHEMA_PATH,
} from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import {
  getStatusLook,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

// The icon of the Staged status, so the banner and the schema change it leads to look the same.
const STAGED_ICON = getStatusLook(SchemaChangeStatus.STAGED).icon;

function Banner({ branchName }: { branchName: string }) {
  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: canManage });
  const branchParam = useBranchQueryParam(branchName);

  if (!canManage || !staged) return null;

  return (
    <Card
      role="status"
      className={classNames(
        "shrink-0 flex-row flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-sm shadow-none",
        STATUS_TONE_SURFACE.info
      )}
    >
      <Icon
        icon={STAGED_ICON}
        aria-hidden="true"
        className={classNames("size-4 shrink-0", STATUS_TONE_TEXT.info)}
      />
      <span className="min-w-0 grow">
        The branch <span className="wrap-anywhere font-semibold">{branchName}</span> has a staged
        schema.
      </span>
      <LinkButton
        variant="outline"
        size="xs"
        className="shrink-0"
        href={getStagedSchemaUrl(branchParam)}
      >
        Review the staged schema
      </LinkButton>
    </Card>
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
