import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { RevisionOnMain } from "@/entities/schema-changes/domain/rules/before-merge-result";
import {
  getRevisionOnMainText,
  REVISION_ON_MAIN_LOOK,
} from "@/entities/schema-changes/ui/result-on-main.view";
import { STATUS_TONE_TEXT } from "@/entities/schema-changes/ui/schema-change.view";

interface RevisionOnMainTextProps {
  onMain: RevisionOnMain;
  mainBranchName: string;
  className?: string;
}

/** What the merge into the default branch would do with a revision, as an icon and a few words in one colour. */
export function RevisionOnMainText({ onMain, mainBranchName, className }: RevisionOnMainTextProps) {
  const { icon, tone } = REVISION_ON_MAIN_LOOK[onMain.state];
  return (
    <span
      className={classNames(
        "inline-flex items-center gap-1 leading-none",
        STATUS_TONE_TEXT[tone],
        className
      )}
    >
      <Icon icon={icon} aria-hidden="true" className="block size-[1.15em] shrink-0" />
      {getRevisionOnMainText(onMain, mainBranchName)}
    </span>
  );
}
