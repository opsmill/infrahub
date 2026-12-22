import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { store } from "@/shared/stores";

import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { AttributeFilterForm } from "@/entities/nodes/object/ui/filters/attribute-filter-form";
import { FILTER_CONDITION } from "@/entities/nodes/object/ui/filters/filter-condition-select";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { genericSchemasAtom, nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../tests/components/render";
import {
  clearUrlSearch,
  getAppliedFilters,
  seedFilters,
  waitForUrlWrite,
} from "../../../../../../tests/components/utils";
import { generateRelationshipNode } from "../../../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const NAME_SCHEMA = generateAttributeSchema({ name: "name", label: "Branch", kind: "Text" });

// A caller that narrows the offered conditions leaves the form unable to show a filter set under one
// of the others; applying the form must not be how that filter disappears.
describe("AttributeFilterForm", () => {
  beforeEach(() => {
    clearUrlSearch();
  });

  it("keeps an 'is any of' filter it can only show as 'contains'", async () => {
    // GIVEN
    seedFilters([{ name: "name__values", value: ["main", "staging"] }]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        filterConditions={[FILTER_CONDITION.CONTAINS]}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([{ name: "name__values", value: ["main", "staging"] }]);
  });

  it("keeps an emptiness filter it cannot show at all", async () => {
    // GIVEN
    seedFilters([{ name: "name__isnull", value: true }]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        filterConditions={[FILTER_CONDITION.CONTAINS]}
      />
    );

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([{ name: "name__isnull", value: true }]);
  });

  it("still clears a filter the user empties themselves", async () => {
    // GIVEN
    seedFilters([{ name: "name__value", value: "release" }]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        filterConditions={[FILTER_CONDITION.CONTAINS]}
      />
    );

    // WHEN
    await component.getByRole("textbox").fill("");
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect.poll(() => getAppliedFilters()).toEqual([]);
  });

  it("changes only its own filter when another field's name starts with its name", async () => {
    // GIVEN
    seedFilters([
      { name: "node_attribute__value", value: "number" },
      { name: "node__value", value: "InfraVLAN" },
    ]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={generateAttributeSchema({ name: "node", label: "Node", kind: "Text" })}
      />
    );

    // WHEN
    await component.getByRole("textbox").fill("InfraInterface");
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([
        { name: "node_attribute__value", value: "number" },
        { name: "node__value", value: "InfraInterface" },
      ]);
  });

  it("names the value condition 'is' when the request matches the whole value", async () => {
    // WHEN
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        filterConditions={[FILTER_CONDITION.CONTAINS]}
        isExactMatch
      />
    );

    // THEN
    await expect.element(component.getByText("is", { exact: true }).first()).toBeVisible();
    await expect.element(component.getByText("contains", { exact: true })).not.toBeInTheDocument();
  });
});

const NETOPS = generateRelationshipNode({
  id: "group-netops",
  display_label: "NetOps",
  __typename: "CoreAccountGroup",
});
const SECURITY = generateRelationshipNode({
  id: "group-security",
  display_label: "Security",
  __typename: "CoreAccountGroup",
});
const NETBOX = generateRelationshipNode({
  id: "repo-netbox",
  display_label: "netbox-sync",
  __typename: "CoreRepository",
});

const NETOPS_VALUE = { id: "group-netops", display_label: "NetOps" };
const SECURITY_VALUE = { id: "group-security", display_label: "Security" };
const NETBOX_VALUE = { id: "repo-netbox", display_label: "netbox-sync" };

const VALUE_FILTER = { name: "name__value", value: "atl" };
const OWNER_FILTER = { name: "name__owner__id", value: SECURITY_VALUE };
const SOURCE_FILTER = { name: "name__source__id", value: NETBOX_VALUE };
const OTHER_FILTER = { name: "status__value", value: "active" };

type Component = Awaited<ReturnType<typeof render>>;

const conditionSelect = (component: Component) =>
  component.getByRole("button", { name: "select a condition" });

async function chooseCondition(component: Component, condition: string) {
  await conditionSelect(component).click();
  await component.getByRole("option", { name: condition, exact: true }).click();
}

describe("AttributeFilterForm with owner and source filters", () => {
  beforeEach(() => {
    clearUrlSearch();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccountGroup", namespace: "Core", name: "AccountGroup" }),
      generateNodeSchema({ kind: "CoreRepository", namespace: "Core", name: "Repository" }),
    ]);
    store.set(genericSchemasAtom, []);
    vi.mocked(getObjectsCount).mockResolvedValue(2);
    vi.mocked(getRelationships).mockImplementation(async ({ peer }) =>
      peer === "LineageSource" ? [NETBOX] : [NETOPS, SECURITY]
    );
  });

  afterEach(() => {
    store.set(nodeSchemasAtom, []);
    vi.resetAllMocks();
  });

  it("offers 'owner is' and 'source is' after the value conditions", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // WHEN
    await conditionSelect(component).click();

    // THEN
    const options = component.getByRole("option").elements();
    expect(options.map((option) => option.textContent)).toEqual([
      "contains",
      "is empty",
      "is not empty",
      "owner is",
      "source is",
    ]);
  });

  it("offers 'owner is' and 'source is' for a date and time attribute", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm
        attributeSchema={generateAttributeSchema({ name: "name", kind: "DateTime" })}
        hasLineageMetadataFilters
      />
    );

    // WHEN
    await conditionSelect(component).click();

    // THEN
    const options = component.getByRole("option").elements();
    expect(options.map((option) => option.textContent)).toEqual([
      "is empty",
      "is not empty",
      "owner is",
      "source is",
    ]);
  });

  it("offers only the value conditions when the request cannot filter on owners and sources", async () => {
    // GIVEN
    const component = await render(<AttributeFilterForm attributeSchema={NAME_SCHEMA} />);

    // WHEN
    await conditionSelect(component).click();

    // THEN
    const options = component.getByRole("option").elements();
    expect(options.map((option) => option.textContent)).toEqual([
      "contains",
      "is empty",
      "is not empty",
    ]);
  });

  it("offers no owner and source condition to a caller that supports 'contains' only", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        filterConditions={[FILTER_CONDITION.CONTAINS]}
        hasLineageMetadataFilters
      />
    );

    // WHEN
    await conditionSelect(component).click();

    // THEN
    const options = component.getByRole("option").elements();
    expect(options.map((option) => option.textContent)).toEqual(["contains"]);
  });

  it("lists the owners when 'owner is' is chosen, in place of the value input", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // WHEN
    await chooseCondition(component, "owner is");

    // THEN
    await expect.element(component.getByRole("listbox", { name: "Owners" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();
    await expect.element(component.getByRole("textbox")).not.toBeInTheDocument();
    expect(vi.mocked(getRelationships).mock.calls.map(([params]) => params.peer)).toEqual([
      "LineageOwner",
    ]);
  });

  it("lists the sources when 'source is' is chosen", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // WHEN
    await chooseCondition(component, "source is");

    // THEN
    await expect.element(component.getByRole("listbox", { name: "Sources" })).toBeVisible();
    await expect.element(component.getByRole("option", { name: "netbox-sync" })).toBeVisible();
  });

  it("filters on the owner of the attribute, and keeps its value filter and the other filters", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OTHER_FILTER]);
    const onSuccess = vi.fn();
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        hasLineageMetadataFilters
        onSuccess={onSuccess}
      />
    );
    await chooseCondition(component, "owner is");
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([VALUE_FILTER, OTHER_FILTER, { name: "name__owner__id", value: NETOPS_VALUE }]);
    expect(onSuccess).toHaveBeenCalledOnce();
  });

  it("filters on the source of the attribute, and keeps its owner filter", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "source is");
    await component.getByRole("option", { name: "netbox-sync" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect.poll(() => getAppliedFilters()).toEqual([OWNER_FILTER, SOURCE_FILTER]);
  });

  it("does not filter before Apply is clicked", async () => {
    // GIVEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "owner is");

    // WHEN
    await component.getByRole("option", { name: "NetOps" }).click();

    // THEN
    await expect
      .element(component.getByRole("option", { name: "NetOps" }))
      .toHaveAttribute("aria-selected", "true");
    await waitForUrlWrite();
    expect(getAppliedFilters()).toEqual([]);
  });

  it("opens on 'owner is', with the owner selected, when the attribute has an owner filter", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER]);

    // WHEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // THEN
    await expect.element(conditionSelect(component)).toHaveTextContent("owner is");
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "true");
  });

  it("opens on 'source is' when the attribute has a source filter and no owner filter", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, SOURCE_FILTER]);

    // WHEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // THEN
    await expect.element(conditionSelect(component)).toHaveTextContent("source is");
    await expect
      .element(component.getByRole("option", { name: "netbox-sync" }))
      .toHaveAttribute("aria-selected", "true");
  });

  it.each([
    { initialCondition: FILTER_CONDITION.CONTAINS, shown: "contains" },
    { initialCondition: FILTER_CONDITION.OWNER_IS, shown: "owner is" },
    { initialCondition: FILTER_CONDITION.SOURCE_IS, shown: "source is" },
  ])(
    "opens on '$shown' for a caller that edits that filter of the attribute",
    async ({ initialCondition, shown }) => {
      // GIVEN
      seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);

      // WHEN
      const component = await render(
        <AttributeFilterForm
          attributeSchema={NAME_SCHEMA}
          hasLineageMetadataFilters
          initialCondition={initialCondition}
        />
      );

      // THEN
      await expect.element(conditionSelect(component)).toHaveTextContent(shown);
    }
  );

  it("opens on the value condition, with the value, when the attribute has no owner or source filter", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER]);

    // WHEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // THEN
    await expect.element(conditionSelect(component)).toHaveTextContent("contains");
    await expect.element(component.getByRole("textbox")).toHaveValue("atl");
  });

  it("shows the source of the attribute, not its owner, after a change from 'owner is' to 'source is'", async () => {
    // GIVEN
    vi.mocked(getRelationships).mockResolvedValue([NETOPS, SECURITY, NETBOX]);
    seedFilters([OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // WHEN
    await chooseCondition(component, "source is");

    // THEN
    await expect
      .element(component.getByRole("option", { name: "netbox-sync" }))
      .toHaveAttribute("aria-selected", "true");
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "false");
  });

  it("replaces the owner where its filter was", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER, VALUE_FILTER, SOURCE_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([{ name: "name__owner__id", value: NETOPS_VALUE }, VALUE_FILTER, SOURCE_FILTER]);
  });

  it("adds no filter on Apply when no owner is picked", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, SOURCE_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "owner is");
    await expect.element(component.getByRole("option", { name: "NetOps" })).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([VALUE_FILTER, SOURCE_FILTER]);
  });

  it("changes the value filter and keeps the owner and source filters", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        hasLineageMetadataFilters
        initialCondition={FILTER_CONDITION.CONTAINS}
      />
    );
    await component.getByRole("textbox").fill("den");

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([{ name: "name__value", value: "den" }, OWNER_FILTER, SOURCE_FILTER]);
  });

  it("adds a value filter next to the owner filter of the attribute", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "contains");
    await component.getByRole("textbox").fill("den");

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([OWNER_FILTER, { name: "name__value", value: "den" }]);
  });

  it("clears the value filter and keeps the owner and source filters", async () => {
    // GIVEN
    seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={NAME_SCHEMA}
        hasLineageMetadataFilters
        initialCondition={FILTER_CONDITION.CONTAINS}
      />
    );
    await component.getByRole("textbox").fill("");

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect.poll(() => getAppliedFilters()).toEqual([OWNER_FILTER, SOURCE_FILTER]);
  });

  it.each([
    { condition: "is empty", value: true },
    { condition: "is not empty", value: false },
  ])(
    "replaces the value filter with '$condition' and keeps the owner and source filters",
    async ({ condition, value }) => {
      // GIVEN
      seedFilters([VALUE_FILTER, OWNER_FILTER, SOURCE_FILTER]);
      const component = await render(
        <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
      );
      await chooseCondition(component, condition);

      // WHEN
      await component.getByRole("button", { name: "Apply" }).click();

      // THEN
      await expect
        .poll(() => getAppliedFilters())
        .toEqual([OWNER_FILTER, SOURCE_FILTER, { name: "name__isnull", value }]);
    }
  );

  it("replaces the value filter, not the owner filter that comes before it, with 'is empty'", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER, VALUE_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "is empty");

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([OWNER_FILTER, { name: "name__isnull", value: true }]);
  });

  it("shows the value of the value filter, not the owner that comes before it, under 'contains'", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER, VALUE_FILTER]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // WHEN
    await chooseCondition(component, "contains");

    // THEN
    await expect.element(component.getByRole("textbox")).toHaveValue("atl");
  });

  it("keeps an owner filter it cannot show, and opens on the value condition", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER]);
    const component = await render(<AttributeFilterForm attributeSchema={NAME_SCHEMA} />);
    await expect.element(conditionSelect(component)).toHaveTextContent("contains");
    await component.getByRole("textbox").fill("den");

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([OWNER_FILTER, { name: "name__value", value: "den" }]);
  });

  it("keeps an owner filter it cannot show when the empty value input is applied", async () => {
    // GIVEN
    seedFilters([OWNER_FILTER]);
    const component = await render(<AttributeFilterForm attributeSchema={NAME_SCHEMA} />);
    await expect.element(component.getByRole("textbox")).toBeVisible();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    await waitForUrlWrite();

    // THEN
    expect(getAppliedFilters()).toEqual([OWNER_FILTER]);
  });

  it("selects no owner when the value of the owner filter is not a node", async () => {
    // GIVEN
    seedFilters([{ name: "name__owner__id", value: "group-security" }]);

    // WHEN
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );

    // THEN
    await expect.element(conditionSelect(component)).toHaveTextContent("owner is");
    await expect
      .element(component.getByRole("option", { name: "Security" }))
      .toHaveAttribute("aria-selected", "false");
  });

  it("keeps the owner filter of another attribute whose name starts with its name", async () => {
    // GIVEN
    const otherOwnerFilter = { name: "name_servers__owner__id", value: SECURITY_VALUE };
    seedFilters([otherOwnerFilter]);
    const component = await render(
      <AttributeFilterForm attributeSchema={NAME_SCHEMA} hasLineageMetadataFilters />
    );
    await chooseCondition(component, "owner is");
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([otherOwnerFilter, { name: "name__owner__id", value: NETOPS_VALUE }]);
  });

  it("filters on the owner of an attribute that is itself named owner", async () => {
    // GIVEN
    seedFilters([{ name: "owner__value", value: "network" }]);
    const component = await render(
      <AttributeFilterForm
        attributeSchema={generateAttributeSchema({ name: "owner", label: "Owner", kind: "Text" })}
        hasLineageMetadataFilters
      />
    );
    await chooseCondition(component, "owner is");
    await component.getByRole("option", { name: "NetOps" }).click();

    // WHEN
    await component.getByRole("button", { name: "Apply" }).click();

    // THEN
    await expect
      .poll(() => getAppliedFilters())
      .toEqual([
        { name: "owner__value", value: "network" },
        { name: "owner__owner__id", value: NETOPS_VALUE },
      ]);
  });
});
