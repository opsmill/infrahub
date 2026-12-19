import { Checkbox, Tooltip } from "@infrahub/ui";
import { FileBoxIcon } from "lucide-react";
import { Focusable } from "react-aria-components";
import type { ControllerRenderProps } from "react-hook-form";
import { Link } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { QuestionMark } from "@/shared/components/display/question-mark";
import type {
  FormAttributeValue,
  FormFieldValue,
  FormRelationshipValue,
  PoolSource,
  ProfileSource,
  TemplateSource,
} from "@/shared/components/form/type";
import { updateFormFieldValue } from "@/shared/components/form/utils/updateFormFieldValue";
import { Badge } from "@/shared/components/ui/badge";
import { FormLabel } from "@/shared/components/ui/form";
import type { LabelProps } from "@/shared/components/ui/label";
import { classNames } from "@/shared/utils/common";

import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

export const InputUniqueTips = ({ className }: { className?: string }) => (
  <span className={classNames("text-foreground-muted text-xs italic leading-3", className)}>
    must be unique
  </span>
);

interface LabelFormFieldProps extends LabelProps {
  className?: string;
  label?: string;
  required?: boolean;
  unique?: boolean;
  description?: string | null;
  fieldData?: FormFieldValue;
}

export const LabelFormField = ({
  className,
  label,
  required,
  unique,
  description,
  fieldData,
  ...props
}: LabelFormFieldProps) => {
  return (
    <div className={classNames("flex flex-col gap-0.5", className)}>
      {/* Badges are capped to the default label's line box so gaining or losing a source cannot shift this row's height. */}
      <div className="flex min-h-4 flex-wrap items-center gap-1">
        <FormLabel {...props}>
          {label} {required && "*"}
        </FormLabel>
        {description && <QuestionMark message={description} className="ml-1" />}

        {fieldData?.source?.type === "profile" && <ProfileSourceBadge source={fieldData.source} />}
        {fieldData?.source?.type === "pool" && <PoolSourceBadge source={fieldData.source} />}
        {fieldData?.source?.type === "template" && (
          <TemplateSourceBadge source={fieldData.source} />
        )}
      </div>
      {unique && <InputUniqueTips />}
    </div>
  );
};

const ProfileSourceBadge = ({ source }: { source: ProfileSource }) => {
  return (
    <Tooltip
      message={
        <div className="max-w-60" data-testid="source-profile-tooltip">
          <p>This value is set by a profile:</p>
          <Link
            to={getObjectDetailsUrl(source.kind!, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by typing another value in the input.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="green" className="ml-auto h-5 py-0" data-testid="source-profile-badge">
          <Icon icon="mdi:shape-plus-outline" className="mr-1" /> {source?.label}
        </Badge>
      </Focusable>
    </Tooltip>
  );
};

const PoolSourceBadge = ({ source }: { source: PoolSource }) => {
  return (
    <Tooltip
      message={
        <div className="max-w-60">
          <p>
            {source.kind === NUMBER_POOL_KIND
              ? "This number is recorded in the pool:"
              : "This value is allocated from the pool:"}
          </p>
          <Link
            to={getObjectDetailsUrl(source.kind, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by entering another value manually.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="purple" className="ml-auto h-5 py-0" data-testid="source-pool-badge">
          <Icon icon="mdi:view-grid-outline" className="mr-1" /> {source?.label}
        </Badge>
      </Focusable>
    </Tooltip>
  );
};

const TemplateSourceBadge = ({ source }: { source: TemplateSource }) => {
  return (
    <Tooltip
      message={
        <div className="max-w-60">
          <p>This value is from the following template:</p>
          <Link
            to={getObjectDetailsUrl(source.kind!, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by entering another value manually.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="blue" className="ml-auto h-5 py-0" data-testid="source-template-badge">
          <FileBoxIcon className="mr-1 size-3" /> {source?.label}
        </Badge>
      </Focusable>
    </Tooltip>
  );
};

interface ResetActionProps {
  field: ControllerRenderProps;
  defaultValue: FormAttributeValue | FormRelationshipValue;
}

export const ResetAction = ({ field, defaultValue }: ResetActionProps) => {
  return (
    <div className="flex justify-end">
      <Checkbox
        isSelected={field.value?.source?.type === "user" && field.value?.value === null}
        onChange={(isSelected) => {
          if (isSelected) {
            return field.onChange(updateFormFieldValue({ value: null, currentValue: field.value }));
          }
          return field.onChange(
            updateFormFieldValue({
              value: defaultValue.value,
              currentValue: field.value,
              defaultValue,
            })
          );
        }}
        className="font-normal text-foreground-muted text-xs"
      >
        Set empty
      </Checkbox>
    </div>
  );
};
