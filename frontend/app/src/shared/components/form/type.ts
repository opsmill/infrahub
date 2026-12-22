import type { ComponentProps } from "react";

import type { DropdownOption } from "@/shared/components/inputs/dropdown";
import type { SelectOption } from "@/shared/components/inputs/select-old";
import type { FormField } from "@/shared/components/ui/form";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type {
  EditableLineageMetadata,
  EditableOwners,
  LineageMetadataNodes,
  Ownership,
} from "@/entities/nodes/object/domain/model/node-metadata";
import type { ObjectMetadataPermissions } from "@/entities/permission/domain/model/permission";
import type { IpPoolKind, NumberPoolKind } from "@/entities/resource-manager/domain/model/pool";
import type {
  AttributeKind,
  AttributeSchema,
  ModelSchema,
  RelationshipSchema,
} from "@/entities/schema/domain/model/schema";

type SourceType = "schema" | "user";

export type EmptyFieldValue = {
  source: null;
  value: null;
};

type PoolSourceBase = {
  type: "pool";
  label: string | null;
  id: string;
  fromTemplate?: boolean;
};

export type IpPoolSource = PoolSourceBase & {
  kind: IpPoolKind;
  /** Pool default, shown as the prefix-length override placeholder; never serialized. */
  defaultPrefixLength?: number | null;
  /** Pool default, shown as the target-kind override placeholder; never serialized. */
  defaultAllocatedKind?: string | null;
};

export type NumberPoolSource = PoolSourceBase & {
  kind: NumberPoolKind;
};

export type PoolSource = IpPoolSource | NumberPoolSource;

/**
 * What a pool picker emits: the pool, the per-allocation overrides, and the pool's own defaults —
 * the defaults go to the field's `source` as placeholders and are never serialized.
 */
export type PoolValue = {
  from_pool: {
    id: string;
    name: string;
    /** The pool's own `__typename` (e.g. `CoreIPAddressPool`), not the kind to allocate. */
    kind: string;
    prefixLength?: number;
    /** Concrete node kind to allocate when the peer is a generic; distinct from `kind` above. */
    allocatedKind?: string;
    /** Pool default prefix length, routed to the field's source metadata (not sent). */
    defaultPrefixLength?: number | null;
    /** Pool default target kind, routed to the field's source metadata (not sent). */
    defaultAllocatedKind?: string | null;
  };
};

export type ProfileSource = {
  type: "profile";
  label: string | null;
  kind: string;
  id: string;
};

export type TemplateSource = {
  type: "template";
  label: string | null;
  kind: string;
  id: string;
};

export type AttributeValueFromProfile = {
  source: ProfileSource;
  value: string | number | boolean | null;
};

export type AttributeValueFromPool = {
  source: PoolSource;
  value: {
    from_pool: {
      id: string;
      prefixLength?: number;
      allocatedKind?: string;
      /** Applies only to a `CoreNumberPool` source. */
      number?: number | null;
    };
  };
};

export type AttributeValueForCheckbox = {
  source: null;
  value: boolean;
};

export type AttributeValueFromUser =
  | {
      source: {
        type: SourceType;
      };
      value: string | string[] | number | boolean | null;
    }
  | AttributeValueForCheckbox;

export type AttributeValueFromTemplate = {
  source: TemplateSource;
  value: string | string[] | number | boolean | null;
};

export type FormOwnersValue = EditableOwners;
export type FormLineageMetadataValue = EditableLineageMetadata;

export type OwnerChoiceId = Exclude<FormOwnersValue["status"], "has-owners">;

export interface OwnerChoices {
  labels: Record<OwnerChoiceId, string>;
  offered: OwnerChoiceId[];
  notSetDescription: string;
  inheritsWhenUnset: boolean;
}

export interface LineageMetadataChoices {
  owners: OwnerChoices;
}

export interface FormLineageMetadataChange {
  initial: FormLineageMetadataValue;
  submitted: FormLineageMetadataValue;
}

export interface FormLineageMetadataSettings {
  metadataPermissions?: ObjectMetadataPermissions;
  labelPrefix?: string;
  ownership: Ownership | null;
  lineageMetadataChoices: LineageMetadataChoices;
}

export type BulkEdit<TValue> =
  | { operation: "leave-unchanged" }
  | { operation: "set"; value: TValue };

export interface FormBulkLineageMetadataValue {
  owners: BulkEdit<FormOwnersValue>;
  sources: BulkEdit<LineageMetadataNodes>;
}

export type LineageMetadataScope = "own" | "target";

export type FormFieldBulkLineageMetadata = Partial<
  Record<LineageMetadataScope, FormBulkLineageMetadataValue>
>;

export interface FormBulkLineageMetadata {
  object: FormBulkLineageMetadataValue;
  target?: FormBulkLineageMetadataValue;
  fields: Record<string, FormFieldBulkLineageMetadata>;
}

export type FormFieldLineageMetadata = Partial<
  Record<LineageMetadataScope, FormLineageMetadataValue>
>;

type FormFieldWithLineageMetadata = {
  metadata?: FormFieldLineageMetadata;
};

export type FormAttributeValue = (
  | AttributeValueFromUser
  | AttributeValueFromProfile
  | AttributeValueFromPool
  | AttributeValueFromTemplate
  | EmptyFieldValue
) &
  FormFieldWithLineageMetadata;

export type RelationshipOneValueFromUser = {
  source: {
    type: SourceType;
  };
  value: NodeCore | null;
};

export type RelationshipManyValueFromUser = {
  source: {
    type: SourceType;
  };
  value: Array<NodeCore> | null;
};

export type RelationshipOneValueFromTemplate = {
  source: TemplateSource;
  value: NodeCore | null;
};

export type RelationshipManyValueFromTemplate = {
  source: TemplateSource;
  value: Array<NodeCore> | null;
};

export type RelationshipValueFromPool = {
  source: PoolSource;
  value: NodeCore | { from_pool: { id: string; prefixLength?: number; allocatedKind?: string } };
};

export type RelationshipOneValueFromProfile = {
  source: ProfileSource;
  value: NodeCore | null;
};

export type RelationshipManyValueFromProfile = {
  source: ProfileSource;
  value: Array<NodeCore> | null;
};

export type RelationshipValueFromUser =
  | RelationshipOneValueFromUser
  | RelationshipManyValueFromUser;

export type RelationshipValueFromTemplate =
  | RelationshipOneValueFromTemplate
  | RelationshipManyValueFromTemplate;

export type RelationshipValueFromProfile =
  | RelationshipOneValueFromProfile
  | RelationshipManyValueFromProfile;

export type FormRelationshipValue = (
  | RelationshipValueFromUser
  | RelationshipValueFromPool
  | RelationshipValueFromTemplate
  | RelationshipValueFromProfile
  | EmptyFieldValue
) &
  FormFieldWithLineageMetadata;

export type FormFieldValue = FormAttributeValue | FormRelationshipValue;

/** Its presence is the single gate on the value-or-pool tabs. */
export type FormFieldPool = {
  /** The pool kind to allocate from, e.g. `CoreIPAddressPool`. */
  kind: string;
  defaultAllocatedObjectKind: string;
  /** `<name>_from_resource_pool`, when the schema has one: a pool value is submitted through it instead of the field. */
  fromPoolRelationshipName?: string;
  /** Pools to offer instead of querying: a number pool is narrowed per node kind and attribute, which only the field builder can resolve. */
  options?: Array<NodeCore>;
};

export type FormFieldProps = {
  attribute?: AttributeSchema;
  defaultValue?: FormAttributeValue;
  description?: string | null;
  disabled?: boolean;
  label?: string;
  name: string;
  placeholder?: string;
  unique?: boolean;
  rules?: ComponentProps<typeof FormField>["rules"];
  onChange?: (value: FormFieldValue) => void;
  // Indicates the form is used for bulk updates, enabling explicit null-setting UI
  isBulkUpdate?: boolean;
  pool?: FormFieldPool;
  shouldUnregister?: boolean;
};

export type DynamicInputFieldProps = FormFieldProps & {
  type: Exclude<AttributeKind, "Dropdown">;
};

export type DynamicNumberFieldProps = FormFieldProps & {
  type: "Number";
};

export type DynamicDropdownFieldProps = FormFieldProps & {
  type: "Dropdown";
  items: Array<DropdownOption>;
  schema?: ModelSchema;
};

export type DynamicEnumFieldProps = FormFieldProps & {
  type: "enum";
  items: Array<unknown>;
  schema?: ModelSchema;
};

export type DynamicSelectFieldProps = FormFieldProps & {
  type: "select";
  items: Array<{ key: string; label: string }>;
};

export type DynamicKindFieldProps = FormFieldProps & {
  type: "kind";
};

export type DynamicAttributeFieldProps =
  | DynamicInputFieldProps
  | DynamicNumberFieldProps
  | DynamicDropdownFieldProps
  | DynamicEnumFieldProps
  | DynamicSelectFieldProps
  | DynamicKindFieldProps;

export type RelationshipFieldType = "relationship" | "relationship-add" | "relationship-remove";

export interface DynamicRelationshipFieldProps
  extends Omit<FormFieldProps, "defaultValue" | "attribute"> {
  type: RelationshipFieldType;
  defaultValue?: FormRelationshipValue;
  relationship: RelationshipSchema;
  peer?: string;
  parent?: string;
  options?: SelectOption[];
  peerField?: string;
  filterQuery?: Record<string, string | number | boolean | string[]>;
}

export type FormFieldLineageMetadataSettings = Partial<
  Record<LineageMetadataScope, FormLineageMetadataSettings>
>;

export interface FormMetadataField {
  name: string;
  label: string;
}

interface FieldLineageMetadataSettingsProps {
  lineageMetadataSettings?: FormFieldLineageMetadataSettings;
  metadataField?: FormMetadataField;
}

export type DynamicFieldProps = (DynamicAttributeFieldProps | DynamicRelationshipFieldProps) &
  FieldLineageMetadataSettingsProps;

export const isFormFieldValueFromPool = (
  fieldData: FormFieldValue
): fieldData is RelationshipValueFromPool => fieldData.source?.type === "pool";

export const isFormFieldValueFromTemplate = (
  fieldData: FormFieldValue
): fieldData is AttributeValueFromTemplate => fieldData.source?.type === "template";
