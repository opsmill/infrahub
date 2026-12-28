import { Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Link } from "@/shared/components/ui/link";
import { pluralize } from "@/shared/utils/string";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import type { LineageMetadataNodes } from "@/entities/nodes/object/domain/model/node-metadata";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { MetadataCardLine } from "@/entities/nodes/object/ui/metadata/metadata-list";
import {
  ProfileBadge,
  TemplateBadge,
} from "@/entities/nodes/object/ui/metadata/profile-template-badges";
import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { getSchemaIcon } from "@/entities/schema/domain/rules/get-schema-icon";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

interface MetadataNodeProps {
  node: NodeCore;
}

export function MetadataNodeLink({ node }: MetadataNodeProps) {
  const objectUrls = useObjectUrls();

  const { isProfile, isTemplate } = useSchema(node.__typename);

  if (isProfile) return <ProfileBadge node={node} />;

  if (isTemplate) return <TemplateBadge node={node} />;

  const label = getNodeLabel(node);

  return (
    <Row className="min-w-0 gap-1.5">
      <NodeKindIcon node={node} />
      <Link
        to={objectUrls.details(node.__typename, node.id)}
        title={label}
        className="min-w-0 truncate"
      >
        {label}
      </Link>
    </Row>
  );
}

/** For use inside a button, where a link cannot go. */
export function MetadataNodeName({ node }: MetadataNodeProps) {
  const label = getNodeLabel(node);

  return (
    <span className="flex min-w-0 items-center gap-1.5">
      <NodeKindIcon node={node} />
      <span title={label} className="min-w-0 truncate">
        {label}
      </span>
    </span>
  );
}

export function NodeKindIcon({ node }: MetadataNodeProps) {
  const { schema } = useSchema(node.__typename);

  return <Icon icon={getSchemaIcon(schema)} className="shrink-0 text-foreground-muted" />;
}

interface MetadataNodeLinksProps {
  nodes: LineageMetadataNodes;
  /** Singular, such as "deleted owner". */
  deletedLabel: string;
}

export function MetadataNodeLinks({ nodes, deletedLabel }: MetadataNodeLinksProps) {
  const deletedCount = nodes.deletedIds.length;

  return (
    <>
      {nodes.nodes.length > 0 && (
        <div className="max-h-52 divide-y divide-border overflow-y-auto overscroll-contain">
          {nodes.nodes.map((node) => (
            <MetadataCardLine key={node.id}>
              <MetadataNodeLink node={node} />
            </MetadataCardLine>
          ))}
        </div>
      )}
      {deletedCount > 0 && (
        <MetadataCardLine>
          <span className="text-foreground-muted">{pluralize(deletedCount, deletedLabel)}</span>
        </MetadataCardLine>
      )}
    </>
  );
}
