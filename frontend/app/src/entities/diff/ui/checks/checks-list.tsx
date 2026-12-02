import { type ReactNode, useState } from "react";

import { Col, Row } from "@/shared/components/container";

import { ActionsMenu, type ScopeAction, TEXT_LINK } from "./checks-actions";
import {
  type Category,
  failedCountOf,
  formatCount,
  needsAttentionFirst,
  plural,
  sumOf,
  type ValidatorItem,
} from "./checks-model";

/** Rows a category shows before "Show all"; failed and running rows come first, so they stay in view. */
const CATEGORY_ROWS = 5;

export function ChecksCategory({
  category,
  validators,
  selectedId,
  actions,
  renderItem,
}: {
  category: Category;
  validators: ValidatorItem[];
  selectedId?: string;
  actions: ScopeAction[];
  renderItem: (validator: ValidatorItem) => ReactNode;
}) {
  const [showAll, setShowAll] = useState(false);
  const headingId = `checks-category-${category.id}`;
  const listId = `checks-category-${category.id}-list`;
  const ordered = needsAttentionFirst(validators);
  const hidden = ordered.length - CATEGORY_ROWS;
  const visible =
    showAll || hidden <= 0
      ? ordered
      : ordered.filter((v, i) => i < CATEGORY_ROWS || v.id === selectedId);
  const hiddenFailed = sumOf(
    ordered.filter((v) => !visible.includes(v)),
    failedCountOf
  );

  return (
    <section aria-labelledby={headingId}>
      <Col className="gap-1">
        <Row className="min-h-8 pr-1 pl-2">
          <h3 id={headingId} className="min-w-0 flex-1 truncate font-semibold text-xs">
            {category.label}
          </h3>
          <ActionsMenu actions={actions} label={`Actions for ${category.label}`} />
        </Row>
        {validators.length > 0 ? (
          <>
            <ul id={listId} className="flex flex-col">
              {visible.map(renderItem)}
            </ul>
            {hidden > 0 && (
              <button
                type="button"
                aria-expanded={showAll}
                aria-controls={listId}
                className={`mx-2 self-start text-xs tabular-nums ${TEXT_LINK}`}
                onClick={() => setShowAll(!showAll)}
              >
                {showAll ? "Show fewer" : `Show all ${formatCount(ordered.length)}`}
                <span className="sr-only"> {category.label.toLowerCase()}</span>
                {!showAll &&
                  hiddenFailed > 0 &&
                  ` · ${plural(hiddenFailed, "failed check", "failed checks")} hidden`}
              </button>
            )}
          </>
        ) : (
          <p className="px-2 pb-2 text-foreground-muted text-xs">Not run yet.</p>
        )}
      </Col>
    </section>
  );
}
