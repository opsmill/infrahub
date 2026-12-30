import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";
import type { Namespace } from "@/entities/schema/domain/model/schema";

import { PERMISSION_DECISION } from "../../src/entities/permission/domain/model/permission";
import { generateNodeAttributeWithMetadata, generateRelationshipNode } from "./node";
import { generateAttributeSchema, generateNodeSchema, generateRelationshipSchema } from "./schema";

export function generateObjectPermissionSchema() {
  return generateNodeSchema({
    kind: "CoreObjectPermission",
    name: "ObjectPermission",
    namespace: "Core",
    label: "Object permission",
    attributes: [
      generateAttributeSchema({ name: "namespace", label: "Namespace", kind: "Text" }),
      generateAttributeSchema({ name: "name", label: "Name", kind: "Text" }),
      generateAttributeSchema({
        name: "action",
        label: "Action",
        kind: "Text",
        default_value: "any",
        enum: ["any", "create", "update", "delete", "view"],
      }),
      generateAttributeSchema({
        name: "decision",
        label: "Decision",
        kind: "Number",
        default_value: PERMISSION_DECISION.ALLOW_ALL,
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
}

export function generateEnterpriseObjectPermissionSchema() {
  const schema = generateObjectPermissionSchema();

  return {
    ...schema,
    attributes: [
      ...(schema.attributes ?? []).map((attribute) =>
        attribute.name === "action"
          ? { ...attribute, enum: [...(attribute.enum ?? []), "hand_over"] }
          : attribute
      ),
      generateAttributeSchema({
        name: "applies_to",
        label: "Applies to",
        kind: "Text",
        enum: ["all_objects", "owned_objects", "objects_without_owners"],
        default_value: "all_objects",
      }),
    ],
  };
}

export const INFRA_NAMESPACE: Namespace = { name: "Infra", user_editable: true };

export function generateObjectPermissionObject(
  overrides?: Partial<Record<string, unknown>>
): NodeFieldsWithMetadata {
  return {
    id: "permission-id",
    __typename: "CoreObjectPermission",
    display_label: "object:Infra:Device:update:deny",
    namespace: generateNodeAttributeWithMetadata({ value: "Infra" }),
    name: generateNodeAttributeWithMetadata({ value: "Device" }),
    action: generateNodeAttributeWithMetadata({ value: "update" }),
    decision: generateNodeAttributeWithMetadata({ value: PERMISSION_DECISION.DENY }),
    roles: {
      edges: [
        {
          node: generateRelationshipNode({
            id: "role-administrator",
            display_label: "Administrator",
            __typename: "CoreAccountRole",
          }),
        },
      ],
    },
    ...overrides,
  } as unknown as NodeFieldsWithMetadata;
}
