import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import {
  formatEnumValue,
  getStatusLook,
  STATUS_TONE_TEXT,
} from "@/entities/schema-changes/ui/schema-change.view";

/** A status as an icon and a word, in one colour. */
export function SchemaChangeStatusText({ status }: { status: string }) {
  const { icon, tone } = getStatusLook(status);
  return (
    <span
      className={classNames(
        "inline-flex shrink-0 items-center gap-1 text-sm",
        STATUS_TONE_TEXT[tone]
      )}
    >
      <Icon icon={icon} aria-hidden="true" />
      {formatEnumValue(status)}
    </span>
  );
}
