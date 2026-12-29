import { Button, Popover, PopoverTrigger } from "@infrahub/ui";
import { CheckIcon, ChevronDownIcon, LockIcon, XIcon } from "lucide-react";
import type React from "react";
import { use } from "react";
import {
  Button as AriaButton,
  Disclosure as AriaDisclosure,
  DisclosurePanel as AriaDisclosurePanel,
} from "react-aria-components";

import { BranchStatus } from "@/shared/api/graphql/generated/types";
import { Col, Row } from "@/shared/components/container";
import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import type {
  NodeAttributeWithMetadata,
  NodeRelationshipWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { FieldWriteRestriction } from "@/entities/nodes/object/ui/metadata/field-write-restriction";
import type { PermissionDecisionData } from "@/entities/permission/domain/model/permission";
import { allowsEditInDefaultBranch } from "@/entities/permission/domain/rules/allows-edit-in-default-branch";
import { allowsEditInOtherBranches } from "@/entities/permission/domain/rules/allows-edit-in-other-branches";
import { canEditField } from "@/entities/permission/domain/rules/can-edit-field";
import { getMergeRestriction } from "@/entities/permission/domain/rules/get-merge-restriction";
import type { AttributeSchema, RelationshipSchema } from "@/entities/schema/domain/model/schema";
import { useFieldLabel } from "@/entities/schema/ui/hooks/use-field-label";

interface FieldEditLockProps {
  fieldSchema: AttributeSchema | RelationshipSchema;
  fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata;
}

export function FieldEditLock({ fieldSchema, fieldData }: FieldEditLockProps) {
  const { currentBranch, mergeProtection } = useCurrentBranch();
  const fieldLabel = useFieldLabel(fieldSchema);
  const { permissions } = fieldData;
  const writeRestriction = use(FieldWriteRestriction);

  if (fieldSchema.read_only || !permissions) return null;

  const canEdit = canEditField({
    fieldSchema,
    fieldData,
    isDefaultBranch: !!currentBranch.is_default,
    branchStatus: mergeProtection ?? currentBranch.status,
  });

  const restriction = canEdit
    ? writeRestriction
    : getMergeRestriction(mergeProtection ?? currentBranch.status);

  if (canEdit && !restriction) return null;

  return (
    <PopoverTrigger>
      <Button
        size="xs"
        shape="circle"
        variant="ghost"
        className="text-foreground-muted"
        aria-label={`Why can't I edit ${fieldLabel}?`}
      >
        <LockIcon aria-hidden="true" className="size-3.5" />
      </Button>

      <Popover className="w-72 text-xs">
        {restriction ? (
          <LockSummary>{restriction}</LockSummary>
        ) : (
          <LockDetails
            fieldLabel={fieldLabel}
            decision={permissions.edit}
            branchStatus={currentBranch.status}
          />
        )}
      </Popover>
    </PopoverTrigger>
  );
}

interface LockDetailsProps {
  fieldLabel: string;
  decision: PermissionDecisionData;
  branchStatus: BranchStatus;
}

// Infrahub refuses every edit on these branches whatever the role, so the permission rows would be wrong.
function LockDetails({ fieldLabel, decision, branchStatus }: LockDetailsProps) {
  switch (branchStatus) {
    case BranchStatus.MERGED:
      return (
        <LockSummary>
          This branch is merged, so you can no longer edit {fieldLabel} in it.
        </LockSummary>
      );
    case BranchStatus.NEED_REBASE:
      return <LockSummary>This branch needs a rebase. Rebase it to edit {fieldLabel}.</LockSummary>;
    default:
      return (
        <>
          <LockSummary>
            <LockReason fieldLabel={fieldLabel} decision={decision} />
          </LockSummary>
          <AllPermissions decision={decision} />
        </>
      );
  }
}

function LockSummary({ children }: { children: React.ReactNode }) {
  return (
    <Col className="gap-1 p-3">
      <div className="font-semibold">Read only</div>
      <p className="text-foreground-muted">{children}</p>
    </Col>
  );
}

interface LockReasonProps {
  fieldLabel: string;
  decision: PermissionDecisionData;
}

// Only reached when the decision refuses the current branch, so a branch it allows is the other kind.
function LockReason({ fieldLabel, decision }: LockReasonProps) {
  if (allowsEditInOtherBranches(decision)) {
    return (
      <>
        You can edit {fieldLabel} in any branch except the default branch. Switch to a branch from
        the branch selector to edit it.
      </>
    );
  }

  if (allowsEditInDefaultBranch(decision)) {
    return (
      <>
        You can edit {fieldLabel} only in the default branch. Switch to it from the branch selector
        to edit it.
      </>
    );
  }

  return <>You don't have permission to edit {fieldLabel}.</>;
}

interface AllPermissionsProps {
  decision: PermissionDecisionData;
}

function AllPermissions({ decision }: AllPermissionsProps) {
  return (
    <AriaDisclosure className="group border-border-strong border-t">
      <div className="p-1">
        <AriaButton
          slot="trigger"
          className={classNames(
            "flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5 text-foreground-muted transition-colors data-hovered:bg-border",
            focusVisibleStyle
          )}
        >
          All permissions
          <ChevronDownIcon
            aria-hidden="true"
            className="size-3.5 shrink-0 transition-transform group-data-expanded:rotate-180 motion-reduce:transition-none"
          />
        </AriaButton>
      </div>

      <AriaDisclosurePanel className="border-border-strong border-t">
        <dl className="flex flex-col gap-2 p-3">
          <PermissionRow label="Read" isAllowed />
          <PermissionRow
            label="Edit in the default branch"
            isAllowed={allowsEditInDefaultBranch(decision)}
          />
          <PermissionRow
            label="Edit in other branches"
            isAllowed={allowsEditInOtherBranches(decision)}
          />
        </dl>
      </AriaDisclosurePanel>
    </AriaDisclosure>
  );
}

interface PermissionRowProps {
  label: string;
  isAllowed: boolean;
}

function PermissionRow({ label, isAllowed }: PermissionRowProps) {
  return (
    <Row className="justify-between gap-4">
      <dt className="text-foreground-muted">{label}</dt>
      <dd>
        <AllowedValue isAllowed={isAllowed} />
      </dd>
    </Row>
  );
}

function AllowedValue({ isAllowed }: { isAllowed: boolean }) {
  if (isAllowed) {
    return (
      <span className="flex items-center gap-1">
        <CheckIcon aria-hidden="true" className="size-3.5" />
        Yes
      </span>
    );
  }

  return (
    <span className="flex items-center gap-1 text-foreground-muted">
      <XIcon aria-hidden="true" className="size-3.5" />
      No
    </span>
  );
}
