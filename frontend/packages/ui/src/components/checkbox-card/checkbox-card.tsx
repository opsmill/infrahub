import { CheckIcon } from "lucide-react";
import {
  CheckboxButton as AriaCheckboxButton,
  CheckboxField as AriaCheckboxField,
  type CheckboxFieldProps as AriaCheckboxFieldProps,
  composeRenderProps,
} from "react-aria-components";

import { composeAriaClassName } from "../../utils/compose-aria-class-name";
import { radioCardIndicatorVariants, radioCardVariants } from "../radio-card/radio-card";

export interface CheckboxCardProps extends AriaCheckboxFieldProps {}

export function CheckboxCard({ className, children, ...props }: CheckboxCardProps) {
  return (
    <AriaCheckboxField {...props}>
      <AriaCheckboxButton
        className={composeAriaClassName(className, ({ isSelected }) =>
          radioCardVariants({ isSelected })
        )}
      >
        {composeRenderProps(children, (resolvedChildren, { isSelected }) => (
          <>
            <span className={radioCardIndicatorVariants({ isSelected })} aria-hidden="true">
              {isSelected && <CheckIcon className="size-2.5" />}
            </span>
            <span>{resolvedChildren}</span>
          </>
        ))}
      </AriaCheckboxButton>
    </AriaCheckboxField>
  );
}
