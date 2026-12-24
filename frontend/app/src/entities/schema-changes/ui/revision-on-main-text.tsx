import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { SchemaChangeSummary } from "@/entities/schema-changes/domain/model/schema-change";
import { useRevisionOnMain } from "@/entities/schema-changes/ui/result-on-main";
import { getRevisionOnMainView } from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";

export function RevisionOnMainText({ change }: { change: SchemaChangeSummary }) {
  const onMain = useRevisionOnMain(change);
  if (!onMain) return null;
  const { icon, tone, text } = getRevisionOnMainView(onMain, onMain.mainBranchName, onMain.result);
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 text-xs leading-tight",
        STATUS_TONE_TEXT[tone]
      )}
    >
      <Icon icon={icon} aria-hidden="true" className="block size-3.5 shrink-0" />
      {text}
    </span>
  );
}
