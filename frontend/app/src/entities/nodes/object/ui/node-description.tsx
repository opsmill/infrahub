import type { InputHTMLAttributes } from "react";
import { Link } from "react-router";

import { Icon } from "@/shared/components/display/icon";
import { classNames } from "@/shared/utils/common";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

export interface ObjectInlineDisplayProps extends InputHTMLAttributes<HTMLDivElement> {
  node: NodeCore;
}

export function NodeDescription({ node, className, ...props }: ObjectInlineDisplayProps) {
  const objectUrls = useObjectUrls();

  const { schema } = useSchema(node.__typename);
  const schemaLabel = schema?.label ?? schema?.name ?? node.__typename;

  return (
    <div className={classNames("flex flex-col text-sm", className)} {...props}>
      <div className="flex items-center gap-1">
        <Icon icon={getSchemaIcon(schema)} className="text-xs text-subtle-muted" />
        {schemaLabel}
      </div>

      <Link
        to={objectUrls.details(node.__typename, node.id)}
        className="text-custom-blue-800 font-medium hover:underline"
      >
        {getNodeLabel(node)}
      </Link>
    </div>
  );
}
