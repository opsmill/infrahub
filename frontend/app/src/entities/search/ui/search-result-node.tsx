import type React from "react";

import { Col, Row } from "@/shared/components/container";
import { Icon } from "@/shared/components/display/icon";
import { Skeleton } from "@/shared/components/loading/skeleton";
import { Badge } from "@/shared/components/ui/badge";
import { useFormatDate } from "@/shared/context/date-preferences-context";

import { IP_ADDRESS_GENERIC } from "@/entities/ipam/ip-addresses/domain/model/ip-address";
import { IP_PREFIX_GENERIC } from "@/entities/ipam/ip-prefixes/domain/model/ip-prefix";
import type {
  NodeAttributeWithMetadata,
  NodeObjectWithMetadata,
} from "@/entities/nodes/object/domain/model/node";
import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import { getSchemaObjectColumns } from "@/entities/nodes/object/ui/object-table/get-schema-object-columns";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { ATTRIBUTE_KIND } from "@/entities/schema/domain/model/attribute-kind";
import type { ModelSchema } from "@/entities/schema/domain/model/schema";
import { isOfKind } from "@/entities/schema/domain/rules/is-of-kind";
import type { ObjectResult } from "@/entities/search/domain/model/search-result";

interface SearchResultNodeContentProps {
  node: ObjectResult;
  schema: ModelSchema;
}

export function SearchResultNodeContent({ node, schema }: SearchResultNodeContentProps) {
  const {
    data: object,
    isPending,
    error,
  } = useGetObject(
    {
      objectSchema: schema,
      objectId: node.id,
      getRelationshipsVisible: (relationships) =>
        relationships.filter((rel) => rel.cardinality === "one"),
    },
    { refetchOnWindowFocus: false } // Otherwise every loaded row refetches at once.
  );

  if (isPending) return <SearchResultNodeSummarySkeleton />;

  if (error || !object) return <SearchResultNodeError schema={schema} error={error} />;

  return <SearchResultNodeSummary schema={schema} object={object} />;
}

// Every row splits its attributes into this many equal columns, so each column lines up across rows of different kinds.
const MAX_ATTRIBUTES = 7;

interface SearchResultNodeSummaryProps {
  schema: ModelSchema;
  object: NodeObjectWithMetadata;
}

function SearchResultNodeSummary({ schema, object }: SearchResultNodeSummaryProps) {
  const displayIpNamespace =
    isOfKind(IP_PREFIX_GENERIC, schema) || isOfKind(IP_ADDRESS_GENERIC, schema);

  const columns = getSchemaObjectColumns({
    schema,
    forListView: true,
    limit: displayIpNamespace ? MAX_ATTRIBUTES - 1 : MAX_ATTRIBUTES,
    forSearchAnywhere: true,
  });

  const label = getNodeLabel(object);

  return (
    <>
      <SearchResultNodeIcon schema={schema} />

      <div className="min-w-0 grow text-sm">
        <Row className="justify-between">
          <span title={label} className="min-w-24 truncate font-semibold text-accent">
            {label}
          </span>

          <SearchResultNodeKind schema={schema} />
        </Row>

        {/* A fixed height keeps loaded rows as high as the loading rows. */}
        <div
          className="mt-1 grid h-7 gap-x-5 overflow-hidden text-foreground-muted"
          style={{ gridTemplateColumns: `repeat(${MAX_ATTRIBUTES}, minmax(0, 1fr))` }}
        >
          {displayIpNamespace && (
            <NodeAttribute title={"IP Namespace"} value={object.ip_namespace} />
          )}

          {columns
            .filter(({ name }) => !["name", "label"].includes(name))
            .map((column) => (
              <NodeAttribute
                key={column.name}
                title={column.label ?? column.name}
                kind={"kind" in column ? column.kind : undefined}
                value={object[column.name]}
              />
            ))}
        </div>
      </div>
    </>
  );
}

interface SearchResultNodeErrorProps {
  schema: ModelSchema;
  error: Error | null;
}

function SearchResultNodeError({ schema, error }: SearchResultNodeErrorProps) {
  return (
    <>
      <SearchResultNodeIcon schema={schema} />

      <Row className="min-w-0 grow items-start justify-between text-sm">
        <span className="wrap-anywhere min-w-0 text-foreground-muted">
          Could not load this {schema.label ?? schema.kind}:{" "}
          {(error?.message ?? "no data returned").replace(/\.$/, "")}. Select the row to open it.
        </span>

        <SearchResultNodeKind schema={schema} />
      </Row>
    </>
  );
}

const SearchResultNodeIcon = ({ schema }: { schema: ModelSchema }) => (
  <Icon
    icon={schema.icon || "mdi:code-braces-box"}
    className="shrink-0 px-2 py-0.5 text-accent text-lg"
  />
);

// The kind keeps its width up to half of the row, so a long node name is cut short before the kind disappears.
const SearchResultNodeKind = ({ schema }: { schema: ModelSchema }) => (
  <Row className="min-w-0 max-w-1/2 shrink-0 gap-1">
    <Badge variant="blue" className="shrink-0 py-0 text-xxs">
      {schema.namespace}
    </Badge>
    <span title={schema.label ?? undefined} className="mr-2 truncate font-medium text-xxs">
      {schema.label}
    </span>
  </Row>
);

export function SearchResultNodeSummarySkeleton() {
  return (
    <>
      <Skeleton className="mx-1 mr-2 h-6 w-6 rounded-sm" />

      {/* As high as a loaded summary: a 20 px name line and a 28 px attribute line. */}
      <div className="grow">
        <Row className="h-5">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-3 w-20" />
        </Row>
        <div className="mt-1 h-7 space-y-1">
          <Skeleton className="h-3 max-w-xl" />
          <Skeleton className="h-3 max-w-xl" />
        </div>
      </div>
    </>
  );
}

type NodeAttributeProps = {
  title: string;
  kind?: string;
  value: NodeObjectWithMetadata[string];
};

interface DropdownAttribute extends NodeAttributeWithMetadata {
  label: string;
  color: string;
}

const isDropdownAttribute = (value: NodeAttributeWithMetadata): value is DropdownAttribute =>
  "label" in value &&
  typeof value.label === "string" &&
  "color" in value &&
  typeof value.color === "string";

const NodeAttribute = ({ title, kind, value }: NodeAttributeProps) => {
  const { formatDate } = useFormatDate();

  const formatValue = (): React.ReactNode => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;

    if ("node" in value) {
      return value.node ? getNodeLabel(value.node) : null;
    }

    if ("edges" in value) {
      if (value.edges.length === 0) return null;
      return value.edges.map(({ node }) => (node ? getNodeLabel(node) : "")).join(", ");
    }

    // False and 0 are values, so only a missing value shows as a dash.
    if (value.value === null || value.value === undefined || value.value === "") return null;

    switch (kind) {
      case ATTRIBUTE_KIND.BOOLEAN:
        return <Icon icon={value.value ? "mdi:check" : "mdi:remove"} className="text-sm" />;
      case ATTRIBUTE_KIND.COLOR:
        return (
          <div className="mt-0.5 size-3.5 rounded-sm" style={{ background: String(value.value) }} />
        );
      case ATTRIBUTE_KIND.DATETIME: {
        const date = typeof value.value === "string" ? new Date(value.value) : new Date();
        return formatDate(date, "datetime");
      }
      case ATTRIBUTE_KIND.DROPDOWN: {
        if (!isDropdownAttribute(value)) break;

        const color = value.color === "" ? "#f1f1f1" : value.color;
        return (
          <div
            className="truncate rounded-sm border border-transparent px-1.5 text-center font-medium text-foreground"
            style={{ background: `${color}40` }}
            title={value.label}
          >
            {value.label}
          </div>
        );
      }
    }

    return Array.isArray(value.value) ? value.value.join(", ") : value.value;
  };

  const formattedValue = formatValue();
  const valueText =
    typeof formattedValue === "string" || typeof formattedValue === "number"
      ? String(formattedValue)
      : undefined;

  return (
    <Col className="min-w-0 gap-0 overflow-hidden whitespace-nowrap text-xxs leading-3">
      <span title={title} className="truncate">
        {title}
      </span>
      <span
        title={valueText}
        className="max-w-full self-start truncate font-medium text-foreground"
      >
        {formattedValue ?? "-"}
      </span>
    </Col>
  );
};
