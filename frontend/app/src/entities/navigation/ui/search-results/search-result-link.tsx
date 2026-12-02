import { Link } from "react-router";

import { focusVisibleStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { SearchResultNodeContent } from "@/entities/navigation/ui/search-anywhere/search-result-node";
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

// The row links to the node before its details load and when they fail, so it can always be opened.
export function SearchResultLink({ node }: { node: ObjectResult }) {
  const { schema } = useSchema(node.kind);

  if (!schema) return null;

  return (
    <li>
      <Link
        to={getObjectDetailsUrl(node.kind, node.id)}
        className={classNames(
          // The transparent border carries the focus ring, and the minimum height fits a loaded row so it does not grow.
          "flex min-h-16 items-center gap-2 rounded-md border border-transparent px-2 py-1.5",
          focusVisibleStyle,
          "hover:bg-highlight hover:text-highlight-foreground focus-visible:bg-highlight"
        )}
      >
        <SearchResultNodeContent node={node} schema={schema} />
      </Link>
    </li>
  );
}
