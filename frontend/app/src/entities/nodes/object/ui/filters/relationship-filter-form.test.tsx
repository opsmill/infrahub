import { beforeEach, describe, expect, it } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { RelationshipFilterForm } from "@/entities/nodes/object/ui/filters/relationship-filter-form";

import { render } from "../../../../../../tests/components/render";
import { generateRelationshipSchema } from "../../../../../../tests/fake/schema";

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

describe("RelationshipFilterForm", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  it("changes only its own filter when another field's name starts with its name", async () => {
    // GIVEN
    const siteFilter = { name: "site__ids", value: [{ id: "site-1", display_label: "Atlanta" }] };
    const siteCodeFilter = { name: "site_code__value", value: "ATL" };
    seedFilters([siteFilter, siteCodeFilter]);
    const component = await render(
      <RelationshipFilterForm
        relationshipSchema={generateRelationshipSchema({ name: "site", label: "Site" })}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    expect(getAppliedFilters()).toEqual([siteFilter, siteCodeFilter]);
  });
});
