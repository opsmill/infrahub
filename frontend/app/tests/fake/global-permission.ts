import type { NodeFieldsWithMetadata } from "@/entities/nodes/object/domain/model/node";

import { PERMISSION_DECISION } from "../../src/entities/permission/domain/model/permission";
import {
  generateNodeAttributeWithMetadata,
  generateRelationshipNode,
  generateRelationshipNodeWithMetadata,
} from "./node";
import { generateAttributeSchema, generateNodeSchema, generateRelationshipSchema } from "./schema";

export function generateGlobalPermissionSchema() {
  return generateNodeSchema({
    kind: "CoreGlobalPermission",
    name: "GlobalPermission",
    namespace: "Core",
    label: "Global permission",
    attributes: [
      generateAttributeSchema({
        name: "action",
        label: "Action",
        kind: "Dropdown",
        choices: [
          { name: "merge_branch", label: "Merge Branch" },
          { name: "manage_accounts", label: "Manage Accounts" },
        ],
      }),
      generateAttributeSchema({
        name: "decision",
        label: "Decision",
        kind: "Number",
        default_value: PERMISSION_DECISION.ALLOW_ALL,
        description: "Decide to deny or allow the action at a global level",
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

export function generateGlobalPermissionObject(
  overrides?: Partial<Record<string, unknown>>
): NodeFieldsWithMetadata {
  return {
    id: "global-permission-id",
    __typename: "CoreGlobalPermission",
    display_label: "global:merge_branch:deny",
    action: generateNodeAttributeWithMetadata({ value: "merge_branch" }),
    decision: generateNodeAttributeWithMetadata({ value: PERMISSION_DECISION.DENY }),
    roles: {
      edges: [
        generateRelationshipNodeWithMetadata({
          node: generateRelationshipNode({
            id: "role-administrator",
            display_label: "Administrator",
            __typename: "CoreAccountRole",
          }),
        }),
      ],
    },
    ...overrides,
  } as NodeFieldsWithMetadata;
}
