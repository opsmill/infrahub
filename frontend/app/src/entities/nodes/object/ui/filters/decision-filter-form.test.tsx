import { beforeEach, describe, expect, it } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { DecisionFilterForm } from "@/entities/nodes/object/ui/filters/decision-filter-form";

import { render } from "../../../../../../tests/components/render";
import { generateAttributeSchema } from "../../../../../../tests/fake/schema";

function seedFilters(filters: { name: string; value: unknown }[]) {
  window.history.replaceState(
    null,
    "",
    `/?${QSP.FILTER}=${encodeURIComponent(JSON.stringify(filters))}`
  );
}

function getAppliedFilters(): { name: string; value: unknown }[] {
  const raw = new URLSearchParams(window.location.search).get(QSP.FILTER);

  return raw ? JSON.parse(raw) : [];
}

describe("DecisionFilterForm", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  it("keeps the filter of another field whose name starts with its name", async () => {
    // GIVEN
    seedFilters([{ name: "decision_note__value", value: "reviewed" }]);
    const component = await render(
      <DecisionFilterForm
        attributeSchema={generateAttributeSchema({
          name: "decision",
          label: "Decision",
          kind: "Number",
        })}
        options={[{ value: 1, label: "Deny" }]}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    expect(getAppliedFilters()).toEqual([{ name: "decision_note__value", value: "reviewed" }]);
  });
});
