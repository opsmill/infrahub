import { Card, CardContent } from "@infrahub/ui";
import React from "react";
import { Link, useLocation, useParams } from "react-router";

import Accordion from "@/shared/components/display/accordion";
import { Icon } from "@/shared/components/display/icon";
import { Badge } from "@/shared/components/ui/badge";
import { QSP } from "@/shared/config/qsp";
import { classNames } from "@/shared/utils/common";

import type { DiffTreeNode } from "@/entities/diff/domain/model/diff-lineage-metadata";
import type { DiffStatus } from "@/entities/diff/domain/model/diff-node";
import { DiffBadge } from "@/entities/diff/ui/node-diff/utils";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { buildDiffCardRows, type DiffCardRow } from "./build-diff-card-rows";
import { DiffFieldRow } from "./diff-field-row";
import { DiffLineageMetadataGroupRow } from "./diff-lineage-metadata-rows";
import { DiffNodeRelationship } from "./node-relationship";
import { DiffThread } from "./thread";

interface DiffNodeProps {
  node: DiffTreeNode;
  sourceBranch: string;
  destinationBranch: string;
}

export function DiffNode({ sourceBranch, destinationBranch, node }: DiffNodeProps) {
  const { "*": branchName } = useParams();
  const { schema } = useSchema(node.kind);
  const { hash } = useLocation();
  const diffNodeRef = React.useRef<HTMLDivElement>(null);

  const isSelectedOnNavigation = hash === `#${node.uuid}`;
  const rows = buildDiffCardRows({ node, relationshipSchemas: schema?.relationships ?? [] });

  React.useEffect(() => {
    if (isSelectedOnNavigation && diffNodeRef?.current) {
      diffNodeRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [hash]);

  return (
    <Card
      ref={diffNodeRef}
      id={node.uuid}
      // content-visibility skips layout/paint for offscreen cards; the intrinsic
      // size (collapsed card height) keeps scrollbar and anchor positions stable
      className={classNames(
        // biome-ignore lint/nursery/noTailwindArbitraryValue: no-utility: content-visibility and contain-intrinsic-size have no Tailwind utility or theme namespace
        "[contain-intrinsic-size:auto_68px] [content-visibility:auto]",
        isSelectedOnNavigation && "ring-2 ring-custom-blue-500"
      )}
    >
      {rows.length > 0 && (
        <CardContent>
          <Accordion
            defaultOpen={isSelectedOnNavigation}
            title={
              <div className="group flex items-center gap-2 py-2 pr-2 text-xs">
                <DiffBadge status={node.status} hasConflicts={node.contains_conflict} />
                <Badge variant="white">
                  {schema?.namespace && (
                    <span className="text-foreground-muted">
                      {schema.namespace} <span className="mx-2">›</span>
                    </span>
                  )}
                  {schema?.label || schema?.name || node.kind}
                </Badge>
                <Link
                  to={getObjectDetailsUrl(node.kind, node.uuid, [
                    { name: QSP.BRANCH, value: destinationBranch },
                  ])}
                  className="px-2 py-1 font-medium text-foreground hover:text-accent hover:underline"
                  onClick={(e) => e.stopPropagation()}
                >
                  {node.label}
                </Link>

                {!branchName && node.path_identifier && <DiffThread path={node.path_identifier} />}
              </div>
            }
            className="rounded-md border bg-content-strong dark:bg-white/5"
          >
            <div className="divide-y border-t bg-content">
              <div className="grid grid-cols-3 pl-8">
                <Badge variant="green" className="col-start-2 col-end-3 bg-transparent">
                  <Icon icon="mdi:layers-triple" className="mr-1" /> {sourceBranch}
                </Badge>

                <Badge variant="blue" className="bg-transparent">
                  <Icon icon="mdi:layers-triple" className="mr-1" /> {destinationBranch}
                </Badge>
              </div>

              {rows.map((row) => (
                <CardRow key={row.kind + "-" + row.name} row={row} status={node.status} />
              ))}
            </div>
          </Accordion>
        </CardContent>
      )}
    </Card>
  );
}

function CardRow({ row, status }: { row: DiffCardRow; status: DiffStatus }) {
  switch (row.kind) {
    case "metadata":
      return (
        <DiffLineageMetadataGroupRow title={row.title} metadata={row.metadata} status={status} />
      );
    case "field":
      return <DiffFieldRow field={row} status={status} />;
    case "relationship":
      return (
        <DiffNodeRelationship
          relationship={row.relationship}
          metadata={row.metadata}
          status={status}
        />
      );
  }
}
