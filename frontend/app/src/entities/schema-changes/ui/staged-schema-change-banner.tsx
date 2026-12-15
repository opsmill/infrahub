import { LinkButton } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { getSchemaChangeUrl } from "@/entities/schema-changes/ui/routing/schema-migrations-urls";
import {
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

const STAGED_ICON = "mdi:file-clock-outline";

function Banner({ branchName }: { branchName: string }) {
  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: canManage });
  const branchParam = useBranchQueryParam(branchName);

  if (!canManage || !staged) return null;

  return (
    <div
      role="status"
      className={classNames(
        "flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3 py-1.5 text-sm",
        STATUS_TONE_SURFACE.info
      )}
    >
      <Icon
        icon={STAGED_ICON}
        aria-hidden="true"
        className={classNames("size-4 shrink-0", STATUS_TONE_TEXT.info)}
      />
      <span className="min-w-0 grow">
        The branch <span className="break-all font-semibold">{branchName}</span> has a staged
        schema.
      </span>
      <LinkButton
        variant="outline"
        size="xs"
        className="shrink-0"
        href={getSchemaChangeUrl(staged.id, branchParam)}
      >
        Review the staged schema
      </LinkButton>
    </div>
  );
}

/** Tells a user who can manage the schema, on every page, only that the current branch has a staged schema; its state is on the Schema migrations page. */
export function StagedSchemaChangeBanner() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();

  if (!isAuthenticated) return null;
  return <Banner branchName={currentBranch.name} />;
}
