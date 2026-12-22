import { beforeEach, describe, expect, test, vi } from "vitest";

import type { DynamicRelationshipFieldProps } from "@/shared/components/form/type";
import { store } from "@/shared/stores";

import type { RelationshipNode } from "@/entities/nodes/relationships/domain/model/relationships";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { TestForm } from "../../../../../tests/components/form.story";
import { render } from "../../../../../tests/components/render";
import { generateNodeSchema, generateRelationshipSchema } from "../../../../../tests/fake/schema";
import RelationshipHierarchicalField from "./relationships/relationship-hierarchical.field";
import RelationshipManyField from "./relationships/relationship-many.field";

vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

describe("RelationshipMany - Field", () => {
  const relationshipSchema = generateRelationshipSchema();
  const objectSchema = generateNodeSchema({
    relationships: [relationshipSchema],
  });

  beforeEach(() => {
    store.set(nodeSchemasAtom, [objectSchema]);

    const mockNodes: RelationshipNode[] = [
      { id: "1", display_label: "Node 1", __typename: "TestNode" },
      { id: "2", display_label: "Node 2", __typename: "TestNode" },
      { id: "3", display_label: "Node 3", __typename: "TestNode" },
    ];
    vi.mocked(getRelationships).mockResolvedValue(mockNodes);
  });

  const defaultProps: DynamicRelationshipFieldProps = {
    type: "relationship",
    name: "testField",
    label: "Test Field",
    peer: "TestNode",
    relationship: relationshipSchema,
  };

  test.each([
    { kind: "regular", Field: RelationshipManyField },
    { kind: "hierarchical", Field: RelationshipHierarchicalField },
  ])("a denied $kind relationship cannot be opened, cleared or reset", async ({ Field }) => {
    const component = await render(
      <TestForm>
        <Field
          {...defaultProps}
          relationship={{ ...relationshipSchema, cardinality: "many" }}
          disabled
          defaultValue={{
            source: { type: "user" },
            value: [{ id: "1", display_label: "Node 1", __typename: "TestNode" }],
          }}
        />
      </TestForm>
    );
    await expect.element(component.getByText("1", { exact: true })).toBeVisible();
    expect(component.getByTestId("remove-option").query()).toBeNull();
    await expect.element(component.getByLabelText("Test Field")).toBeDisabled();
    expect(component.getByRole("listbox").query()).toBeNull();
  });

  test("renders with default props", async () => {
    // GIVEN
    const component = await render(
      <TestForm>
        <RelationshipManyField {...defaultProps} />
      </TestForm>
    );

    // THEN
    await expect.element(component.getByLabelText("Test Field")).toBeVisible();
    await expect.poll(() => component.getByText("*").query()).toBeNull();
    await expect.poll(() => component.getByRole("button", { name: "?" }).query()).toBeNull();
  });

  test("renders with description", async () => {
    // GIVEN
    const component = await render(
      <TestForm>
        <RelationshipManyField {...defaultProps} description="Test description" />
      </TestForm>
    );

    // THEN
    await expect.element(component.getByRole("button", { name: "?" })).toBeVisible();
  });

  test("renders with unique indicator when unique is true", async () => {
    // GIVEN
    const component = await render(
      <TestForm>
        <RelationshipManyField {...defaultProps} unique />
      </TestForm>
    );

    // THEN
    await expect.element(component.getByText("must be unique")).toBeVisible();
  });

  test("renders with required indicator and required the value", async () => {
    // GIVEN
    const component = await render(
      <TestForm>
        <RelationshipManyField {...defaultProps} rules={{ required: true }} />
      </TestForm>
    );

    // THEN
    await expect.element(component.getByText("Test Field *")).toBeVisible();
  });
});
