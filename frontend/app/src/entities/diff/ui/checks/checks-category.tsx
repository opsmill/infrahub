import React from "react";
import { sumBy } from "remeda";

import { Col, Row } from "@/shared/components/container";
import { classNames } from "@/shared/utils/common";
import { formatNumberDisplay } from "@/shared/utils/number";

import type { Category } from "@/entities/diff/domain/model/check";
import { failedCountOf } from "@/entities/diff/domain/rules/check";
import type { ValidatorItem } from "@/entities/diff/domain/use-cases/get-validators";

import { ActionsMenu, type ScopeAction, TEXT_LINK } from "./checks-actions";
import { plural } from "./checks-text";
import type { SchemaCheck } from "./pre-merge-summary";

/** Rows a category shows before "Show all"; failed and running rows come first, so they stay in view. */
const CATEGORY_ROWS = 5;

type PipelineItem = ValidatorItem | SchemaCheck;
export const failureCount = (item: PipelineItem) =>
  "tone" in item ? Number(item.tone === "failed") : failedCountOf(item);

interface ChecksCategoryProps {
  category: Category;
  validators: PipelineItem[];
  selectedId?: string;
  actions: ScopeAction[];
  renderItem: (validator: PipelineItem) => React.ReactNode;
}

/** `validators` comes sorted with the failed and running validators first. */
export function ChecksCategory({
  category,
  validators,
  selectedId,
  actions,
  renderItem,
}: ChecksCategoryProps) {
  const [showAll, setShowAll] = React.useState(false);
  const headingId = `checks-category-${category.id}`;
  const listId = `checks-category-${category.id}-list`;
  const hidden = validators.length - CATEGORY_ROWS;
  const visible =
    showAll || hidden <= 0
      ? validators
      : validators.filter((v, i) => i < CATEGORY_ROWS || v.id === selectedId);
  const hiddenFailed = sumBy(
    validators.filter((v) => !visible.includes(v)),
    failureCount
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
        {validators.length === 0 && (
          <p className="px-2 pb-2 text-foreground-muted text-xs">Not run yet.</p>
        )}
        {validators.length > 0 && (
          <ul id={listId} className="flex flex-col">
            {visible.map(renderItem)}
          </ul>
        )}
        {hidden > 0 && (
          <button
            type="button"
            aria-expanded={showAll}
            aria-controls={listId}
            className={classNames("mx-2 self-start text-xs tabular-nums", TEXT_LINK)}
            onClick={() => setShowAll(!showAll)}
          >
            {showAll ? "Show fewer" : `Show all ${formatNumberDisplay(validators.length)}`}
            <span className="sr-only"> {category.label.toLowerCase()}</span>
            {!showAll &&
              hiddenFailed > 0 &&
              ` · ${plural(hiddenFailed, "failed check", "failed checks")} hidden`}
          </button>
        )}
      </Col>
    </section>
  );
}
