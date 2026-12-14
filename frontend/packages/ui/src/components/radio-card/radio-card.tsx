import {
  RadioButton as AriaRadioButton,
  RadioField as AriaRadioField,
  type RadioFieldProps as AriaRadioFieldProps,
  RadioGroup as AriaRadioGroup,
  type RadioGroupProps as AriaRadioGroupProps,
  composeRenderProps,
} from "react-aria-components";
import { tv } from "tailwind-variants";

import { focusVisibleStyle } from "../../styles/focus-visible";
import { composeAriaClassName } from "../../utils/compose-aria-class-name";

export const radioCardVariants = tv({
  base: [
    focusVisibleStyle,
    "relative flex cursor-pointer items-start gap-3 rounded-xl border border-border-strong bg-input px-3 py-2 text-foreground-muted text-sm transition-all",
    "data-disabled:cursor-not-allowed data-disabled:opacity-60",
    "data-pressed:scale-98 data-pressed:shadow-none data-pressed:duration-75",
  ],
  variants: {
    isSelected: {
      true: [
        "inset-shadow-[0_1px_0_rgba(255,255,255,0.9)] bg-gradient-to-b from-stone-100 to-white text-foreground shadow-xs",
        "dark:inset-shadow-[0_1px_0_rgba(255,255,255,0.08)] dark:from-white/10 dark:to-white/5 dark:shadow-none",
      ],
    },
  },
});

export const radioCardIndicatorVariants = tv({
  base: "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border border-border-strong bg-input text-white transition-all",
  variants: {
    isSelected: {
      true: "inset-shadow-[0_1px_0_rgba(255,255,255,0.4)] border-cyan-800 bg-linear-to-b from-cyan-800 to-cyan-600",
    },
  },
});

/** Stacked vertically only, so the horizontal orientation of the radio group is not offered. */
export interface RadioCardGroupProps extends Omit<AriaRadioGroupProps, "orientation"> {}

export function RadioCardGroup({ className, ...props }: RadioCardGroupProps) {
  return (
    <AriaRadioGroup className={composeAriaClassName(className, "flex flex-col gap-1")} {...props} />
  );
}

export interface RadioCardProps extends AriaRadioFieldProps {}

export function RadioCard({ className, children, ...props }: RadioCardProps) {
  return (
    <AriaRadioField {...props}>
      <AriaRadioButton
        className={composeAriaClassName(className, ({ isSelected }) =>
          radioCardVariants({ isSelected })
        )}
      >
        {composeRenderProps(children, (resolvedChildren, { isSelected }) => (
          <>
            <span className={radioCardIndicatorVariants({ isSelected })} aria-hidden="true">
              {isSelected && <span className="size-1.5 rounded-full bg-white" />}
            </span>
            <span>{resolvedChildren}</span>
          </>
        ))}
      </AriaRadioButton>
    </AriaRadioField>
  );
}
