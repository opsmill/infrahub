import { Link } from "react-router";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import type { ObjectResult } from "@/entities/search/domain/model/search-result";
import {
  SearchResultNodeContent,
  SearchResultNodeSummarySkeleton,
} from "@/entities/search/ui/search-result-node";

// The transparent border carries the focus ring, and the minimum height fits a loaded row so it does not grow.
const rowStyle =
  "flex min-h-16.5 items-center gap-2 rounded-md border border-transparent px-2 py-1.5";

// A slow or failing details request does not keep the user from opening the node, because the row is a link from the start.
export function SearchResultLink({ node }: { node: ObjectResult }) {
  const objectUrls = useObjectUrls();

  const { schema } = useSchema(node.kind);

  if (!schema) return null;

  return (
    <li>
      <Link
        to={objectUrls.details(node.kind, node.id)}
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
