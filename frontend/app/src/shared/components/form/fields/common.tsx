import { Checkbox, Tooltip } from "@infrahub/ui";
import { FileBoxIcon } from "lucide-react";
import { Focusable } from "react-aria-components";
import type { ControllerRenderProps } from "react-hook-form";
import { Link } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { FormFieldLabelLine } from "@/shared/components/form/form-field-label-line";
import type {
  FormAttributeValue,
  FormFieldValue,
  FormRelationshipValue,
  PoolSource,
  ProfileSource,
  TemplateSource,
} from "@/shared/components/form/type";
import { formFieldValueFactory } from "@/shared/components/form/utils/form-field-value-factory";
import { Badge } from "@/shared/components/ui/badge";
import { FormLabel } from "@/shared/components/ui/form";
import type { LabelProps } from "@/shared/components/ui/label";
import { classNames } from "@/shared/utils/common";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { NUMBER_POOL_KIND } from "@/entities/resource-manager/domain/model/pool";

export const InputUniqueTips = ({ className }: { className?: string }) => (
  <span className={classNames("text-xs leading-3 text-foreground-muted italic", className)}>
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
      <FormFieldLabelLine
        title={
          <FormLabel className="min-w-0 text-pretty" {...props}>
            {label}
            {required && "\u00a0*"}
          </FormLabel>
        }
        description={description}
      >
        {fieldData?.source?.type === "profile" && <ProfileSourceBadge source={fieldData.source} />}
        {fieldData?.source?.type === "pool" && <PoolSourceBadge source={fieldData.source} />}
        {fieldData?.source?.type === "template" && (
          <TemplateSourceBadge source={fieldData.source} />
        )}
      </FormFieldLabelLine>
      {unique && <InputUniqueTips />}
    </div>
  );
};

const SOURCE_BADGE_STYLE = "ml-auto h-5 max-w-40 shrink-0 whitespace-nowrap py-0";

const ProfileSourceBadge = ({ source }: { source: ProfileSource }) => {
  const objectUrls = useObjectUrls();

  return (
    <Tooltip
      message={
        <div className="max-w-60" data-testid="source-profile-tooltip">
          <p>This value is set by a profile:</p>
          <Link
            to={objectUrls.details(source.kind!, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by typing another value in the input.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="green" className={SOURCE_BADGE_STYLE} data-testid="source-profile-badge">
          <Icon icon="mdi:shape-plus-outline" className="mr-1 shrink-0" />
          <span className="min-w-0 truncate">{source?.label}</span>
        </Badge>
      </Focusable>
    </Tooltip>
  );
};

const PoolSourceBadge = ({ source }: { source: PoolSource }) => {
  const objectUrls = useObjectUrls();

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
            to={objectUrls.details(source.kind, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by entering another value manually.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="purple" className={SOURCE_BADGE_STYLE} data-testid="source-pool-badge">
          <Icon icon="mdi:view-grid-outline" className="mr-1 shrink-0" />
          <span className="min-w-0 truncate">{source?.label}</span>
        </Badge>
      </Focusable>
    </Tooltip>
  );
};

const TemplateSourceBadge = ({ source }: { source: TemplateSource }) => {
  const objectUrls = useObjectUrls();

  return (
    <Tooltip
      message={
        <div className="max-w-60">
          <p>This value is from the following template:</p>
          <Link
            to={objectUrls.details(source.kind!, source.id)}
            className="inline-flex items-center gap-1 underline"
          >
            {source?.label} <Icon icon="mdi:open-in-new" />
          </Link>
          <p className="mt-2 text-xs">You can override it by entering another value manually.</p>
        </div>
      }
    >
      <Focusable>
        <Badge variant="blue" className={SOURCE_BADGE_STYLE} data-testid="source-template-badge">
          <FileBoxIcon className="mr-1 size-3 shrink-0" />
          <span className="min-w-0 truncate">{source?.label}</span>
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
  const fieldValue = formFieldValueFactory({ currentValue: field.value, defaultValue });
  const emptiedByUser = formFieldValueFactory({ currentValue: field.value });

  return (
    <div className="flex justify-end">
      <Checkbox
        isSelected={field.value?.source?.type === "user" && field.value?.value === null}
        onChange={(isSelected) => {
          if (isSelected) {
            return field.onChange(emptiedByUser.fromUser(null));
          }
          return field.onChange(fieldValue.fromDefault());
        }}
        className="text-xs font-normal text-foreground-muted"
      >
        Set empty
      </Checkbox>
    </div>
  );
};
