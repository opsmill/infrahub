import type {
  NodeAttributeWithMetadata,
  NodeCore,
  NodeFieldsWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import type { Namespace } from "@/entities/schema/domain/model/schema";

import { generateAttributeSchema, generateNodeSchema, generateRelationshipSchema } from "./schema";

export const ALLOW_ALL_DECISION = 6;

export const generateObjectPermissionSchema = () =>
  generateNodeSchema({
    kind: "CoreObjectPermission",
    name: "ObjectPermission",
    namespace: "Core",
    label: "Object permission",
    attributes: [
      generateAttributeSchema({ name: "namespace", label: "Namespace", kind: "Text" }),
      generateAttributeSchema({ name: "name", label: "Name", kind: "Text" }),
      generateAttributeSchema({ name: "action", label: "Action", kind: "Text" }),
      generateAttributeSchema({
        name: "decision",
        label: "Decision",
        kind: "Number",
        default_value: ALLOW_ALL_DECISION,
        description: "Decide to deny or allow the action.",
      }),
    ],
    relationships: [
      generateRelationshipSchema({
        name: "roles",
        label: "Roles",
        peer: "CoreAccountRole",
        cardinality: "many",
      }),
    ],
  });

/** A kind the permission can target, so the Namespace and Name dropdowns have a value to show. */
export const generateDeviceSchema = () =>
  generateNodeSchema({ kind: "InfraDevice", name: "Device", namespace: "Infra", label: "Device" });

export const INFRA_NAMESPACE: Namespace = { name: "Infra", user_editable: true };

export const generateAccountRole = (overrides?: Partial<NodeCore>): NodeCore => ({
  id: "role-administrator",
  display_label: "Administrator",
  __typename: "CoreAccountRole",
  ...overrides,
});

export const generateStoredAttribute = (
  value: string | number,
  overrides?: Partial<NodeAttributeWithMetadata>
) =>
  ({
    value,
    is_default: false,
    is_from_profile: false,
    source: null,
    ...overrides,
  }) as NodeAttributeWithMetadata;

export const generateObjectPermissionObject = (
  overrides?: Partial<Record<string, unknown>>
): NodeFieldsWithMetadata =>
  ({
    id: "permission-id",
    __typename: "CoreObjectPermission",
    display_label: "object:Infra:Device:update:deny",
    namespace: generateStoredAttribute("Infra"),
    name: generateStoredAttribute("Device"),
    action: generateStoredAttribute("update"),
    decision: generateStoredAttribute(1),
    roles: { edges: [{ node: generateAccountRole() }] },
    ...overrides,
  }) as unknown as NodeFieldsWithMetadata;
