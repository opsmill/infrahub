import { beforeEach, describe, expect, it } from "vitest";

import { RelationshipFilterForm } from "@/entities/nodes/object/ui/filters/relationship-filter-form";

import { render } from "../../../../../../tests/components/render";
import {
  clearUrlSearch,
  getAppliedFilters,
  seedFilters,
  waitForUrlWrite,
} from "../../../../../../tests/components/utils";
import { generateRelationshipSchema } from "../../../../../../tests/fake/schema";

describe("RelationshipFilterForm", () => {
  beforeEach(() => {
    clearUrlSearch();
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

  it("opens on 'is any of' when the URL has an owner filter under the name of the relationship", async () => {
    // GIVEN
    seedFilters([{ name: "site__owner__id", value: { id: "group-1", display_label: "Network" } }]);

    // WHEN
    const component = await render(
      <RelationshipFilterForm
        relationshipSchema={generateRelationshipSchema({ name: "site", label: "Site" })}
      />
    );

    // THEN
    await expect
      .element(component.getByRole("button", { name: "select a condition" }))
      .toHaveTextContent("is any of");
  });

  it("keeps an owner filter under the name of the relationship, which it cannot show", async () => {
    // GIVEN
    const ownerFilter = {
      name: "site__owner__id",
      value: { id: "group-1", display_label: "Network" },
    };
    seedFilters([ownerFilter]);
    const component = await render(
      <RelationshipFilterForm
        relationshipSchema={generateRelationshipSchema({ name: "site", label: "Site" })}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();
    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([ownerFilter]);
  });
});
