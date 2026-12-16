import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { store } from "@/shared/stores";

import { addEnum } from "@/entities/schema/domain/use-cases/add-enum";
import { removeEnum } from "@/entities/schema/domain/use-cases/remove-enum";
import { namespacesAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { generateAttributeSchema, generateNodeSchema } from "../../../../tests/fake/schema";
import { Enum } from "./enum";

vi.mock("@/entities/schema/domain/use-cases/add-enum");
vi.mock("@/entities/schema/domain/use-cases/remove-enum");

const deviceRole = {
  items: ["leaf", "spine"],
  value: "leaf",
  schema: generateNodeSchema({ kind: "InfraDevice", namespace: "Infra", label: "Device" }),
  fieldSchema: generateAttributeSchema({ name: "role", label: "Role", enum: ["leaf", "spine"] }),
  defaultOpen: true,
};

describe("Enum", () => {
  test("picking an option gives its value and closes the list", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(
      <Enum items={[1, 10]} value={1} onChange={onChange} defaultOpen />
    );

    // WHEN
    await component.getByRole("option", { name: "10", exact: true }).click();

    // THEN
    expect(onChange).toHaveBeenCalledWith(10);
    await expect.element(component.getByRole("option")).not.toBeInTheDocument();
  });

  test("a stored value that is no longer an option still shows", async () => {
    // GIVEN
    const value = "legacy";

    // WHEN
    const component = await render(
      <Enum items={["leaf", "spine"]} value={value} onChange={() => {}} />
    );

    // THEN
    await expect.element(component.getByRole("combobox")).toHaveTextContent("legacy");
  });

  test("an optional enum is emptied by picking its value again", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(
      <Enum items={["any", "view"]} value="any" onChange={onChange} defaultOpen />
    );

    // WHEN
    await component.getByRole("option", { name: "any" }).click();

    // THEN
    expect(onChange).toHaveBeenCalledWith(null);
  });

  test("a required enum keeps its value when the user picks it again", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(
      <Enum items={["any", "view"]} value="any" isRequired onChange={onChange} defaultOpen />
    );

    // WHEN
    await component.getByRole("option", { name: "any" }).click();

    // THEN
    expect(onChange).toHaveBeenCalledWith("any");
  });
});

describe("Enum options of a schema", () => {
  beforeEach(() => {
    store.set(namespacesAtom, [{ name: "Infra", user_editable: true }]);
    vi.mocked(addEnum).mockResolvedValue();
    vi.mocked(removeEnum).mockResolvedValue();
  });

  afterEach(async () => {
    await cleanup();
    store.set(namespacesAtom, []);
    vi.resetAllMocks();
  });

  test("a schema the user can't edit has no way to add or delete options", async () => {
    // GIVEN
    store.set(namespacesAtom, [{ name: "Infra", user_editable: false }]);

    // WHEN
    const component = await render(<Enum {...deviceRole} onChange={() => {}} />);

    // THEN
    await expect.element(component.getByRole("option", { name: "spine" })).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Delete option" }))
      .not.toBeInTheDocument();
    await expect
      .element(component.getByRole("button", { name: "Add option" }))
      .not.toBeInTheDocument();
  });

  test("deleting the selected option removes it from the schema and empties the field", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(<Enum {...deviceRole} onChange={onChange} />);
    const leafOption = component.getByRole("option", { name: "leaf" });
    await leafOption.getByRole("button", { name: "Delete option" }).click();

    // WHEN
    await component.getByRole("button", { name: "Delete", exact: true }).click();

    // THEN
    await expect.element(leafOption).not.toBeInTheDocument();
    expect(removeEnum).toHaveBeenCalledWith(
      { kind: "InfraDevice", attribute: "role", enum: "leaf" },
      expect.anything()
    );
    expect(onChange).toHaveBeenCalledWith(null);
  });

  test("deleting another option keeps the selected value", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(<Enum {...deviceRole} onChange={onChange} />);
    const spineOption = component.getByRole("option", { name: "spine" });
    await spineOption.getByRole("button", { name: "Delete option" }).click();

    // WHEN
    await component.getByRole("button", { name: "Delete", exact: true }).click();

    // THEN
    await expect.element(spineOption).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  test("an option is kept when the user cancels its deletion", async () => {
    // GIVEN
    const component = await render(<Enum {...deviceRole} onChange={() => {}} />);
    const spineOption = component.getByRole("option", { name: "spine" });
    await spineOption.getByRole("button", { name: "Delete option" }).click();

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    await expect
      .element(component.getByText("Are you sure you want to delete the enum"))
      .not.toBeInTheDocument();
    await expect.element(spineOption).toBeVisible();
    expect(removeEnum).not.toHaveBeenCalled();
  });

  test("an option the backend refuses to delete stays in the list", async () => {
    // GIVEN
    vi.mocked(removeEnum).mockRejectedValue(new Error("There are still objects using this enum"));
    const onChange = vi.fn();
    const component = await render(<Enum {...deviceRole} onChange={onChange} />);
    const leafOption = component.getByRole("option", { name: "leaf" });
    await leafOption.getByRole("button", { name: "Delete option" }).click();

    // WHEN
    await component.getByRole("button", { name: "Delete", exact: true }).click();

    // THEN
    await expect.poll(() => removeEnum).toHaveBeenCalledOnce();
    await expect.element(leafOption).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  test("a new option is saved to the schema and selected", async () => {
    // GIVEN
    const onChange = vi.fn();
    const component = await render(<Enum {...deviceRole} onChange={onChange} />);
    await component.getByRole("button", { name: "Add option" }).click();
    await component.getByLabelText("Enum name").fill("border");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.element(component.getByRole("option", { name: "border" })).toBeVisible();
    expect(addEnum).toHaveBeenCalledWith(
      { kind: "InfraDevice", attribute: "role", enum: "border" },
      expect.anything()
    );
    expect(onChange).toHaveBeenCalledWith("border");
  });

  test("a new option needs a name", async () => {
    // GIVEN
    const component = await render(<Enum {...deviceRole} onChange={() => {}} />);
    await component.getByRole("button", { name: "Add option" }).click();

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.element(component.getByText("Required")).toBeVisible();
    expect(addEnum).not.toHaveBeenCalled();
  });

  test("an option the backend refuses to add is not selected", async () => {
    // GIVEN
    vi.mocked(addEnum).mockRejectedValue(new Error("The enum value already exists"));
    const onChange = vi.fn();
    const component = await render(<Enum {...deviceRole} onChange={onChange} />);
    await component.getByRole("button", { name: "Add option" }).click();
    await component.getByLabelText("Enum name").fill("border");

    // WHEN
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect.poll(() => addEnum).toHaveBeenCalledOnce();
    await expect.element(component.getByLabelText("Enum name")).toHaveValue("border");
    expect(onChange).not.toHaveBeenCalled();
  });

  test("cancelling a new option adds nothing", async () => {
    // GIVEN
    const component = await render(<Enum {...deviceRole} onChange={() => {}} />);
    await component.getByRole("button", { name: "Add option" }).click();
    await component.getByLabelText("Enum name").fill("border");

    // WHEN
    await component.getByRole("button", { name: "Cancel" }).click();

    // THEN
    await expect.element(component.getByLabelText("Enum name")).not.toBeInTheDocument();
    await expect.element(component.getByRole("option", { name: "border" })).not.toBeInTheDocument();
    expect(addEnum).not.toHaveBeenCalled();
  });
});
