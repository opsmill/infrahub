import { useIsEnterprise } from "@/entities/config/ui/hooks/use-is-enterprise";
import { ObjectTableProvider } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { ObjectsManagerToolbar } from "@/entities/nodes/object/ui/objects-manager-toolbar";
import { OBJECT_PERMISSION_OBJECT } from "@/entities/permission/domain/model/permission";
import { APPLIES_TO_ATTRIBUTE } from "@/entities/role-manager/domain/model/applies-to";
import {
  OBJECT_PERMISSION_TABLE_ATTRIBUTES,
  OBJECT_PERMISSION_TABLE_RELATIONSHIPS,
} from "@/entities/role-manager/domain/model/role-manager-table-fields";
import { RoleManagerObjectTable } from "@/entities/role-manager/ui/role-manager-object-table";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export function Component() {
  const { schema } = useSchema(OBJECT_PERMISSION_OBJECT, { throwIfNotFound: true });
  const isEnterprise = useIsEnterprise();

  const tableSchema = isEnterprise
    ? schema
    : {
        ...schema,
        attributes: schema.attributes?.filter(({ name }) => name !== APPLIES_TO_ATTRIBUTE),
      };

  return (
    <ObjectTableProvider schema={tableSchema}>
      <ObjectsManagerToolbar />
      <RoleManagerObjectTable
        attributeNames={OBJECT_PERMISSION_TABLE_ATTRIBUTES}
        relationshipNames={OBJECT_PERMISSION_TABLE_RELATIONSHIPS}
      />
    </ObjectTableProvider>
  );
}
