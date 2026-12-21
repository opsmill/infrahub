import { describe, expect, it } from "vitest";

import { groupFieldsBySection } from "@/entities/nodes/object/domain/rules/group-fields-by-section";

import { generateSectionSchema } from "../../../../../../tests/fake/schema";

type Item = { name: string; section?: string | null; display?: string };

const getSection = (item: Item) => item.section;

const sectionNames = (sections: { section: { name: string } }[]) =>
  sections.map((section) => section.section.name);

describe("groupFieldsBySection", () => {
  it("places the Details section first", () => {
    // GIVEN
    const declared = [generateSectionSchema({ name: "lacp", label: "LACP" })];
    const items: Item[] = [
      { name: "lag_mode", section: "lacp" },
      { name: "name", section: null },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual(["details", "lacp"]);
    expect(sections[0]).toEqual({
      section: { name: "details", label: "Details", collapsible: false, collapsed: false },
      items: [items[1]],
    });
  });

  it("orders weighted sections before unweighted ones and unweighted ones in declaration order", () => {
    // GIVEN
    const declared = [
      generateSectionSchema({ name: "first_unweighted", order_weight: null }),
      generateSectionSchema({ name: "heavy", order_weight: 2000 }),
      generateSectionSchema({ name: "second_unweighted" }),
      generateSectionSchema({ name: "light", order_weight: 1000 }),
    ];
    const items: Item[] = [
      { name: "a", section: "first_unweighted" },
      { name: "b", section: "heavy" },
      { name: "c", section: "second_unweighted" },
      { name: "d", section: "light" },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual([
      "light",
      "heavy",
      "first_unweighted",
      "second_unweighted",
    ]);
  });

  it("places sections with a negative order weight above Details and the others below it", () => {
    // GIVEN
    const declared = [
      generateSectionSchema({ name: "unweighted", order_weight: null }),
      generateSectionSchema({ name: "zero", order_weight: 0 }),
      generateSectionSchema({ name: "near_above", order_weight: -1 }),
      generateSectionSchema({ name: "positive", order_weight: 100 }),
      generateSectionSchema({ name: "far_above", order_weight: -200 }),
    ];
    const items: Item[] = [
      { name: "a", section: "unweighted" },
      { name: "b", section: "zero" },
      { name: "c", section: "near_above" },
      { name: "d", section: "positive" },
      { name: "e", section: "far_above" },
      { name: "name", section: null },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual([
      "far_above",
      "near_above",
      "details",
      "zero",
      "positive",
      "unweighted",
    ]);
  });

  it("groups items under a declared section named advanced like any other section", () => {
    // GIVEN
    const declared = [
      generateSectionSchema({
        name: "advanced",
        label: "Tuning",
        collapsed: false,
        order_weight: 1000,
      }),
      generateSectionSchema({ name: "lacp", label: "LACP", order_weight: 2000 }),
    ];
    const items: Item[] = [
      { name: "max_bundle", section: "advanced" },
      { name: "lag_mode", section: "lacp" },
      { name: "name", section: null },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual(["details", "advanced", "lacp"]);
    expect(sections[1]?.section).toMatchObject({ label: "Tuning", collapsed: false });
    expect(sections[1]?.items).toEqual([items[0]]);
  });

  it("places an item with section advanced in Details when no such section is declared", () => {
    // GIVEN
    const declared = [generateSectionSchema({ name: "lacp" })];
    const items: Item[] = [
      { name: "max_bundle", section: "advanced" },
      { name: "lag_mode", section: "lacp" },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual(["details", "lacp"]);
    expect(sections[0]?.items).toEqual([items[0]]);
  });

  it("drops a section with no item", () => {
    // GIVEN
    const declared = [
      generateSectionSchema({ name: "lacp" }),
      generateSectionSchema({ name: "empty" }),
    ];
    const items: Item[] = [{ name: "lag_mode", section: "lacp" }];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual(["lacp"]);
  });

  it("keeps extra items in their section", () => {
    // GIVEN
    const declared = [generateSectionSchema({ name: "lacp" })];
    const items: Item[] = [
      { name: "lag_mode", section: "lacp" },
      { name: "lacp_rate", section: "lacp", display: "extra" },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sections).toHaveLength(1);
    expect(sections[0]?.items).toEqual(items);
    expect(sections[0]?.items[1]).toBe(items[1]);
  });

  it("yields one Details section for a schema without sections", () => {
    // GIVEN
    const items: Item[] = [{ name: "name" }, { name: "description", section: null }];

    // WHEN
    const sections = groupFieldsBySection(undefined, items, getSection);

    // THEN
    expect(sections).toEqual([
      {
        section: { name: "details", label: "Details", collapsible: false, collapsed: false },
        items,
      },
    ]);
  });

  it("places an item with an undeclared section name in Details", () => {
    // GIVEN
    const declared = [generateSectionSchema({ name: "lacp" })];
    const items: Item[] = [{ name: "orphan", section: "missing" }];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sectionNames(sections)).toEqual(["details"]);
    expect(sections[0]?.items).toEqual(items);
  });

  it("ignores a declared section named details", () => {
    // GIVEN a section named like the Details section, which the schema API refuses
    const declared = [
      generateSectionSchema({ name: "details", label: "General", collapsed: true }),
      generateSectionSchema({ name: "lacp", label: "LACP" }),
    ];
    const items: Item[] = [
      { name: "name", section: null },
      { name: "description", section: "details" },
      { name: "lag_mode", section: "lacp" },
    ];

    // WHEN
    const sections = groupFieldsBySection(declared, items, getSection);

    // THEN
    expect(sections.map((section) => section.section.label)).toEqual(["Details", "LACP"]);
    expect(sections[0]?.items).toEqual([items[0], items[1]]);
    expect(sections[0]?.section.collapsed).toBe(false);
  });
});
