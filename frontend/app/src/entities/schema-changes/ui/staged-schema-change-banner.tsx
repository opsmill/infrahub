import { LinkButton, Spinner } from "@infrahub/ui";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import {
  getStagedState,
  isStagedStateRunning,
} from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { useBranchQueryParam } from "@/entities/schema-changes/ui/hooks/use-branch-query-param";
import { useCanManageStagedSchema } from "@/entities/schema-changes/ui/hooks/use-can-manage-staged-schema";
import { useGetStagedSchemaChange } from "@/entities/schema-changes/ui/queries/get-staged-schema-change.query";
import { getSchemaChangeUrl } from "@/entities/schema-changes/ui/routing/schema-changes-urls";
import {
  STAGED_STATE_HEADLINE,
  STAGED_STATE_LOOK,
  STATUS_TONE_SURFACE,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

const STAGED_ICON = "mdi:file-clock-outline";

function Banner({ branchName }: { branchName: string }) {
  const { canManage } = useCanManageStagedSchema(branchName);
  const { data: staged } = useGetStagedSchemaChange({ branchName }, { enabled: canManage });
  const branchParam = useBranchQueryParam(branchName);

  if (!canManage || !staged) return null;

  const state = getStagedState(staged);
  const { tone } = STAGED_STATE_LOOK[state];

  return (
    <div
      role="status"
      className={classNames(
        "flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3 py-1.5 text-sm",
        STATUS_TONE_SURFACE[tone]
      )}
    >
      {isStagedStateRunning(state) ? (
        <Spinner />
      ) : (
        <Icon
          icon={STAGED_ICON}
          aria-hidden="true"
          className={classNames("size-4 shrink-0", STATUS_TONE_TEXT[tone])}
        />
      )}
      <span className="min-w-0 grow">
        <span className="font-semibold">
          The branch <span className="break-all">{branchName}</span> has a staged schema.
        </span>{" "}
        {STAGED_STATE_HEADLINE[state]}.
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

/** Tells a user who can manage the schema, on every page, that the current branch has a staged schema. */
export function StagedSchemaChangeBanner() {
  const { isAuthenticated } = useAuth();
  const { currentBranch } = useCurrentBranch();

  if (!isAuthenticated) return null;
  return <Banner branchName={currentBranch.name} />;
}
