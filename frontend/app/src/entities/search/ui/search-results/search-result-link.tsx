import { Link } from "react-router";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import type { ObjectResult } from "@/entities/search/domain/use-cases/search-anywhere";
import {
  SearchResultNodeContent,
  SearchResultNodeSummarySkeleton,
} from "@/entities/search/ui/search-result-node";

// The transparent border carries the focus ring, and the minimum height fits a loaded row so it does not grow.
const rowStyle =
  "flex min-h-16.5 items-center gap-2 rounded-md border border-transparent px-2 py-1.5";

// The row links to the node before its details load and when they fail, so it can always be opened.
export function SearchResultLink({ node }: { node: ObjectResult }) {
  const { schema } = useSchema(node.kind);

  if (!schema) return null;

  return (
    <li>
      <Link
        to={getObjectDetailsUrl(node.kind, node.id)}
        className={classNames(
          rowStyle,
          focusVisibleStyle,
          "hover:bg-highlight hover:text-highlight-foreground focus-visible:bg-highlight"
        )}
      >
        <SearchResultNodeContent node={node} schema={schema} />
      </Link>
    </li>
  );
}

export function SearchResultLinkSkeleton() {
  return (
    <li className={rowStyle}>
      <SearchResultNodeSummarySkeleton />
    </li>
  );
}
