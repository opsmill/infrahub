import { describe, expect, it } from "vitest";

import { render } from "../../../../../../tests/components/render";
import {
  generateDataLineage,
  generateNodeCore,
  generateOwnersLineage,
} from "../../../../../../tests/fake/node";
import { TargetObjectLineage, type TargetObjectLineageState } from "./target-object-lineage";

const renderObjectLineage = (state: TargetObjectLineageState) =>
  render(
    <>
      <p>Fields of the profile</p>
      <TargetObjectLineage state={state} />
    </>
  );

describe("TargetObjectLineage", () => {
  it("shows the owners and the sources given to each target object", async () => {
    // GIVEN
    const lineage = generateOwnersLineage(
      [generateNodeCore(), generateNodeCore({ id: "group-security" })],
      { sources: { nodes: [generateNodeCore({ id: "repository-1" })], deletedIds: [] } }
    );

    // WHEN
    const component = await renderObjectLineage({ status: "loaded", lineage });

    // THEN
    await expect
      .element(
        component.getByRole("button", { name: "Target object Owners 2 Source 1", exact: true })
      )
      .toBeVisible();
  });

  it("stays visible when the profile gives neither owners nor sources", async () => {
    // GIVEN
    const lineage = generateDataLineage({ ownership: { status: "not-set" } });

    // WHEN
    const component = await renderObjectLineage({ status: "loaded", lineage });

    // THEN
    await expect
      .element(
        component.getByRole("button", {
          name: "Target object Owner inherited Source 0",
          exact: true,
        })
      )
      .toBeVisible();
  });

  it("says that each target object keeps its own owners when none is given", async () => {
    // GIVEN
    const lineage = generateDataLineage({ ownership: { status: "not-set" } });
    const component = await renderObjectLineage({ status: "loaded", lineage });

    // WHEN
    await component.getByRole("button").click();

    // THEN
    await expect
      .element(component.getByText("Inherited: each target object keeps its own", { exact: true }))
      .toBeVisible();
  });

  it("shows nothing where owners do not apply", async () => {
    // GIVEN
    const lineage = generateDataLineage({ ownership: null });

    // WHEN
    const component = await renderObjectLineage({ status: "loaded", lineage });

    // THEN
    await expect.element(component.getByText("Fields of the profile")).toBeVisible();
    await expect.element(component.getByRole("button")).not.toBeInTheDocument();
  });

  it("shows no count while the lineage loads", async () => {
    // GIVEN
    const state: TargetObjectLineageState = { status: "pending" };

    // WHEN
    const component = await renderObjectLineage(state);

    // THEN
    await expect
      .element(component.getByRole("status", { name: "Loading what target objects are given" }))
      .toBeVisible();
    await expect.element(component.getByRole("button")).not.toBeInTheDocument();
  });

  it("shows why the lineage could not load", async () => {
    // GIVEN
    const state: TargetObjectLineageState = { status: "error", message: "Permission denied" };

    // WHEN
    const component = await renderObjectLineage(state);

    // THEN
    await expect
      .element(component.getByRole("alert"))
      .toHaveTextContent(
        "Cannot load the owners and sources given to target objects: Permission denied"
      );
    await expect.element(component.getByRole("button")).not.toBeInTheDocument();
  });
});
