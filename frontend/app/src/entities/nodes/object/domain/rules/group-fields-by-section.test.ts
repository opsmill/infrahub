import { describe, expect, it } from "vitest";

import { groupFieldsBySection } from "@/entities/nodes/object/domain/rules/group-fields-by-section";

import {
  generateDetailsSectionSchema,
  generateSectionSchema,
} from "../../../../../../tests/fake/schema";

type Item = { name: string; section?: string | null; display?: string };

const getSectionName = (item: Item) => item.section;

const groupNames = (groups: { section: { name: string } }[]) =>
  groups.map((group) => group.section.name);

const details = generateDetailsSectionSchema();

describe("groupFieldsBySection", () => {
  it("takes the label and the order weight of Details from the sections it is given", () => {
    // GIVEN
    const renamedDetails = {
      ...generateDetailsSectionSchema(),
      label: "General",
      order_weight: 5000,
    };
    const lacp = generateSectionSchema({ name: "lacp", order_weight: 1000 });
    const items: Item[] = [
      { name: "name", section: "details" },
      { name: "lag_mode", section: "lacp" },
    ];

    // WHEN
    const groups = groupFieldsBySection([renamedDetails, lacp], items, getSectionName);

    // THEN
    expect(groups).toEqual([
      { section: lacp, items: [items[1]] },
      { section: renamedDetails, items: [items[0]] },
    ]);
  });

  it("orders the sections by order weight, lowest first, with a negative weight before Details", () => {
    // GIVEN
    const sections = [
      details,
      generateSectionSchema({ name: "heavy", order_weight: 2000 }),
      generateSectionSchema({ name: "profile", order_weight: -100 }),
      generateSectionSchema({ name: "light", order_weight: 1000 }),
    ];
    const items: Item[] = [
      { name: "a", section: "heavy" },
      { name: "b", section: "profile" },
      { name: "c", section: "light" },
      { name: "d", section: "details" },
    ];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groupNames(groups)).toEqual(["profile", "details", "light", "heavy"]);
  });

  it("places a section with the order weight of Details after Details", () => {
    // GIVEN
    const sections = [generateSectionSchema({ name: "same_weight", order_weight: 1 }), details];
    const items: Item[] = [
      { name: "a", section: "same_weight" },
      { name: "b", section: "details" },
    ];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groupNames(groups)).toEqual(["details", "same_weight"]);
  });

  it("places the sections without order weight last, in declaration order", () => {
    // GIVEN
    const sections = [
      details,
      generateSectionSchema({ name: "first_unweighted", order_weight: null }),
      generateSectionSchema({ name: "weighted", order_weight: 9000 }),
      generateSectionSchema({ name: "second_unweighted" }),
    ];
    const items: Item[] = [
      { name: "a", section: "first_unweighted" },
      { name: "b", section: "weighted" },
      { name: "c", section: "second_unweighted" },
      { name: "d", section: "details" },
    ];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groupNames(groups)).toEqual([
      "details",
      "weighted",
      "first_unweighted",
      "second_unweighted",
    ]);
  });

  it("keeps the declaration order of sections with the same order weight", () => {
    // GIVEN
    const sections = [
      details,
      generateSectionSchema({ name: "second", order_weight: 500 }),
      generateSectionSchema({ name: "first", order_weight: 500 }),
    ];
    const items: Item[] = [
      { name: "a", section: "first" },
      { name: "b", section: "second" },
    ];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groupNames(groups)).toEqual(["second", "first"]);
  });

  it("places an item without a section, or with a section the kind does not have, in Details", () => {
    // GIVEN
    const sections = [details, generateSectionSchema({ name: "lacp" })];
    const items: Item[] = [
      { name: "no_section" },
      { name: "null_section", section: null },
      { name: "unknown_section", section: "missing" },
      { name: "lag_mode", section: "lacp" },
    ];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groups[0]).toEqual({ section: details, items: items.slice(0, 3) });
  });

  it("drops a section without an item, Details included", () => {
    // GIVEN
    const sections = [
      details,
      generateSectionSchema({ name: "lacp" }),
      generateSectionSchema({ name: "empty" }),
    ];
    const items: Item[] = [{ name: "lag_mode", section: "lacp" }];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groupNames(groups)).toEqual(["lacp"]);
  });

  it("keeps the extra items in their section", () => {
    // GIVEN
    const lacp = generateSectionSchema({ name: "lacp" });
    const items: Item[] = [
      { name: "lag_mode", section: "lacp" },
      { name: "lacp_rate", section: "lacp", display: "extra" },
    ];

    // WHEN
    const groups = groupFieldsBySection([details, lacp], items, getSectionName);

    // THEN
    expect(groups).toEqual([{ section: lacp, items }]);
  });

  it.each([
    ["no sections", undefined],
    ["sections without Details", [generateSectionSchema({ name: "lacp" })]],
  ])("returns no group for %s", (_, sections) => {
    // GIVEN
    const items: Item[] = [{ name: "lag_mode", section: "lacp" }];

    // WHEN
    const groups = groupFieldsBySection(sections, items, getSectionName);

    // THEN
    expect(groups).toEqual([]);
  });
});
